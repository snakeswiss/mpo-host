#!/usr/bin/env python3
"""mpodoll-manager's decisions off line (MGO1 tests/test_doll_manager.py ported to MPO Host): a scratch server root, the
record-only systemctl stand-in, the lobby proxy's status written by the test (the room, its real players, its dolls, its
seat numbers and leave orders), the manager's passes run on a test clock. Checks:
no doll without a real player (dolls never play a round alone), one start per DOLL_START_GAP_S, one seat kept free for a
real player and the newest doll leaving when a real player takes the last seat (the manager's own rule and the proxy's
orders), the comeback after DOLL_BACK_S, a live rename (leaves and comes back under its new name), a removed slot, a doll
out of soldiers restored after DOLL_RESTORE_S, the host stopped, the limit of members and a room under real time, a ranked room's AUTO floor and its
leave order before the stop, a level order to a running doll, no disc, an ejected doll (its seat empty until the owner
brings it back), a crashed one (a growing pause, the other port), one that runs but is not in the room, a doll whose profile does not fit the room.
    python3 tests/hostops/test_doll_manager.py
"""
import importlib.machinery
import importlib.util
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import FAKE_SYSTEMCTL, HOST, MANAGER, REPO, Root, bot, check, done, stand_in  # noqa: E402

R = Root("dollman_")
os.environ.update(R.env)
sys.path.insert(0, HOST)
from mpohostlib import config as C  # noqa: E402
from mpohostlib import paths as P  # noqa: E402
from mpohostlib import svc  # noqa: E402
from mpohostlib.util import set_env_keys  # noqa: E402
svc.systemctl = stand_in()

loader = importlib.machinery.SourceFileLoader("mpodoll_manager", MANAGER)
spec = importlib.util.spec_from_loader("mpodoll_manager", loader)
MM = importlib.util.module_from_spec(spec)
loader.exec_module(MM)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def active_dolls():
    units = {n: "mpodoll@%d.service" % n for n in range(1, 25)}
    st = svc.states(list(units.values()))
    return [n for n, u in units.items() if st[u] == "active"]


def proxy(h=1, created=True, real=0, dolls=(), max_players=6, rc=False, seats=None, entering=None):
    st = {"created": created, "room_name": "ROOM", "max_players": max_players, "real_combat": rc, "ranked": rc,
          "real_players": {str(100 + i): {"team": 0, "name": "REAL%d" % i} for i in range(real)},
          "dolls": {"0x%08X" % (0x6F000000 + s): {"team": 0} for s in dolls}}
    if seats is not None:
        st["seats"] = seats
    if entering is not None:
        st["entering"] = entering
    R.write_json(st, "var", "lib", "mpohost", "bot%d" % h, "run", "proxy", "status.json")


def reset(count=3, **server):
    R.systemctl("stop", *["mpodoll@%d.service" % n for n in range(1, 25)])
    for n in range(1, 25):
        for f in ("start.json", "out_of_soldiers.json", "ejected.json", "crashed.json"):
            try:
                os.unlink(os.path.join(P.doll_state(n), f))
            except OSError:
                pass
    base = {"DOLL_PLAY_ALONE": "0", "DOLL_KEEP_SEAT": "1", "DOLL_START_GAP_S": "20", "DOLL_BACK_S": "20",
            "DOLL_RESTORE_S": "60", "DOLL_LEAVE_GRACE_S": "30", "DOLL_LEAVE_GRACE_VR_S": "15", "DOLL_ALONE_GRACE_S": "60", "DOLL_WAIT_IN_ROOM": "0", "MEMBERS_MAX": "",
            "MEMBERS_PER_CORE": "100", "MEM_PER_MEMBER_MB": "1", "MEM_RESERVE_MB": "0", "HOST_ONLY": "0",
            "DISC_DIR": R.path("var", "lib", "mpohost", "discs")}
    base.update(server)
    set_env_keys(P.server_env(), base, 0o644)
    R.agent("dolls-set", host=1, stdin={"count": count, "names": [bot(i) for i in range(1, 7)], "level": 5,
                                        "auto": False})
    R.systemctl("start", "mpohost@1.service")
    m = MM.Manager(clock=Clock())
    return m


def doors():
    """The dolls that may enter their host's room now."""
    return [n for n in range(1, 7) if os.path.exists(C.door_path(n))]


def lobby(*slots):
    """The doll gate's word: these dolls stand in its lobby, at JOIN GAME."""
    R.write_json({"weapon_values": "web", "dolls": {str(s): {"in_lobby": s in slots} for s in range(1, 7)}}, "var", "lib", "mpohost", "bot1", "dollgate_status.json")


def passes(m, k=1, dt=1.0):
    out = None
    for _ in range(k):
        out = m.tick()
        m.clock.t += dt
    return out


def main():
    a = R.agent("host-add", stdin={"game": "plus", "disc": "ULUS10290", "account": "BTHOSTA", "password": "BTHOSTA"})
    check("host 1 added", a.get("ok"), a)

    # 1. no real player: no doll (dolls never play a round alone)
    m = reset()
    proxy(real=0)
    s = passes(m, 3, 25)
    check("no real player: no doll started, waiting seats", active_dolls() == [] and s["hosts"]["1"]["waiting_code"] == "seats" and
          "alone" in s["hosts"]["1"]["waiting_why"], s["hosts"]["1"])

    # 1b. DOLL_WAIT_IN_ROOM=1: they join and wait there (the proxy's `play` stays false), one seat kept free, and stay when
    # the last real player leaves
    m = reset(DOLL_WAIT_IN_ROOM="1")
    # (a room of 6: 5 seats besides the host's; the proxy wants 4 with nobody in, 3 with one real player)
    seats = {"seats": 5, "keep": 1, "real_players": 0, "dolls_wanted": 4, "play": False, "orders": {}}
    R.agent("dolls-set", host=1, stdin={"count": 5})
    proxy(real=0, seats=seats)
    passes(m, 8, 25)
    check("DOLL_WAIT_IN_ROOM: every doll's game runs, also those without a seat now", active_dolls() == [1, 2, 3, 4, 5], active_dolls())
    lobby(1, 2, 3, 4, 5)
    proxy(real=0, dolls=[1, 2], seats=seats, entering={})
    passes(m, 1)
    a = doors()
    proxy(real=0, dolls=[1, 2, 3], seats=seats, entering={})
    passes(m, 3, 25)
    check("... as many join an empty room as stay when the first player comes; the others stand ready before a shut door", (a, doors()) == ([3], []), (a, doors()))
    proxy(real=1, dolls=[1, 2, 3], seats=dict(seats, real_players=1, play=True, dolls_wanted=3))
    passes(m, 2, 25)
    proxy(real=0, dolls=[1, 2, 3], seats=seats)
    passes(m, 10, 60)
    check("... and stay when the last real player has left; nobody who stands ready is taken for lost", active_dolls() == [1, 2, 3, 4, 5] and doors() == [], (active_dolls(), doors()))
    # three real players: a doll gives its seat; one of them leaves: two seats are free, and a doll is let in with the same look
    two = dict(seats, real_players=3, play=True, dolls_wanted=1)
    proxy(real=3, dolls=[1], seats=two, entering={})
    passes(m, 2, 25)
    a = doors()
    proxy(real=2, dolls=[1], seats=dict(two, real_players=2, dolls_wanted=2), entering={})
    passes(m, 1)
    check("... a second seat free: the next doll's door opens at once", (a, len(doors())) == ([], 1), (a, doors()))
    lobby()
    os.unlink(R.path("var", "lib", "mpohost", "bot1", "dollgate_status.json"))

    # 2. a real player: dolls start, one per DOLL_START_GAP_S
    m = reset()
    proxy(real=1)
    passes(m, 1, 5)
    first = active_dolls()
    passes(m, 3, 5)              # 15 s later: no second start yet
    second = active_dolls()
    passes(m, 1, 10)
    check("one start, then none for 20 s, then the next", first == [1] and second == [1] and active_dolls() == [1, 2],
          (first, second, active_dolls()))
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("doll 1's start: DOLL_1, id 0x6F000001, its name, UDP 5740, level 5", st["account"] == "DOLL_1" and
          st["user_id"] == "0x6F000001" and st["name"] == bot(1) and st["port"] == 5740 and st["level"] == 5, st)
    passes(m, 3, 25)
    s = m.sums["hosts"]["1"]
    check("room of 6, host plays, 1 real, 1 kept: 3 dolls (count 3)", active_dolls() == [1, 2, 3] and s["want"] == 3, s)

    # 2b. the doll gate has no weapon values: a doll could not log in, so none is started, and it is said; then they come
    m = reset()
    proxy(real=1)
    R.write_json({"weapon_values": "none"}, "var", "lib", "mpohost", "bot1", "dollgate_status.json")
    s = passes(m, 3, 25)
    live = R.agent("dolls-get", host=1)
    check("no weapon values: no doll started, said by the manager and in the row", active_dolls() == [] and s["hosts"]["1"]["waiting_code"] == "weapon_values" and
          live["waiting_code"] == "weapon_values" and [x["why"] for x in live["live"]] == ["weapon_values"] * 3, (active_dolls(), s["hosts"]["1"], live.get("live")))
    for word in ("asking", "kept", "spare", "web"):
        R.write_json({"weapon_values": word}, "var", "lib", "mpohost", "bot1", "dollgate_status.json")
        s = passes(m, 1, 25)
    check("... they are there: the dolls start", active_dolls() == [1, 2, 3] and s["hosts"]["1"]["waiting_code"] == "" and [x["why"] for x in R.agent(
        "dolls-get", host=1)["live"]] == [""] * 3, (active_dolls(), s["hosts"]["1"]))
    a = C.weapon_args(C.server(), C.network(), "ULES01003")
    check("the gate asks the web server that the host uses, SaveMGO's without a setting, for its disc's region", a == [
        "--region", "eu", "--weapon-params-url", "http://mpo.savemgo.com/{region}/mpo/text/weapon_params.bin"], a)
    check("... none for the first MPO, whose game never asks", C.weapon_args(C.server(), C.network(), "ULES00645") == [])
    a = C.weapon_args(dict(C.server(), DOLLGATE_WEAPON_PARAMS="/x"), {"web": "10.0.0.5", "web_port": 8085}, "ULUS10290")
    check("... another server, a file by hand", a == ["--region", "us", "--weapon-params", "/x", "--weapon-params-url", "http://10.0.0.5:8085/{region}/mpo/text/weapon_params.bin"], a)

    # 2c. the dolls enter one after the other, each once the one before has his soldier, and none beside a real player on his way in
    m = reset()
    proxy(real=1, entering={})
    lobby()
    passes(m, 3, 25)
    a = doors()
    lobby(1, 2)
    passes(m, 1)
    check("two dolls at JOIN GAME: the first one's door opens, not the other's; none while they still start", (a, doors()) == ([], [1]), (a, doors()))
    ids = lambda s: "0x%08X" % (0x6F000000 + s)      # noqa: E731
    lobby(1, 2, 3)
    proxy(real=1, dolls=(1,), entering={ids(1): m.clock.t})
    passes(m, 5)
    a = doors()
    proxy(real=1, dolls=(1,), entering={})
    passes(m, 1)
    check("he is in the room without a soldier: nobody else; he has one: the next", (a, doors()) == ([], [2]), (a, doors()))
    proxy(real=1, dolls=(1,), entering={"100": m.clock.t})
    passes(m, 3)
    a = doors()
    proxy(real=1, dolls=(1,), entering={})
    passes(m, 1)
    b = doors()
    check("a real player on his way in: the open door closes; he plays: the dolls again, the one that has waited longest", (a, b) == ([], [3]), (a, b))
    passes(m, 11, 5)
    a = doors()
    passes(m, 2, 5)
    check("a doll that does not get in within a minute gives way", (a, doors()) == ([3], [2]), (a, doors()))
    proxy(real=1, dolls=(1, 2), entering={ids(2): m.clock.t - 61})
    passes(m, 1)
    check("one that never gets a soldier holds the others up for a minute at most", doors() == [3], doors())
    proxy(created=False)
    passes(m, 1)
    check("no room: no door", doors() == [], doors())
    os.unlink(R.path("var", "lib", "mpohost", "bot1", "dollgate_status.json"))
    m = reset()
    proxy(real=1)
    passes(m, 4, 25)
    check("a gate that says nothing of its lobby: every door open, as before", doors() == [1, 2, 3], doors())

    # 3. a real player takes the last seat: the newest doll leaves at once (VR), comes back DOLL_BACK_S later, on its
    # other UDP port (a rejoin on the port of its previous life fails and drops another member: NET s2d, s2e)
    os.makedirs(R.path("var", "lib", "mpohost", "bot1", "run"), exist_ok=True)
    with open(R.path("var", "lib", "mpohost", "bot1", "run", "started"), "w") as f:
        f.write("1800000000")
    m = reset(count=2)
    proxy(real=1, max_players=5)     # seats 4: 1 real + 2 dolls + 1 kept
    passes(m, 3, 25)
    proxy(real=1, max_players=5, dolls=(1, 2))
    passes(m, 1, 1)
    check("2 dolls in a room of 5 with 1 real player", active_dolls() == [1, 2], active_dolls())
    port_first = json.load(open(os.path.join(P.doll_state(2), "start.json")))
    os.makedirs(P.doll_inst(2), exist_ok=True)
    proxy(real=2, max_players=5, dolls=(1, 2))
    passes(m, 1, 1)
    cmd = open(os.path.join(P.doll_inst(2), "command")).read() if os.path.exists(os.path.join(P.doll_inst(2), "command")) else ""
    check("a second real player took the last seat: the newest doll (2) told to leave (END BATTLE first), its game kept "
          "while it is in the room", "leave" in cmd and active_dolls() == [1, 2]
          and os.path.exists(os.path.join(P.doll_state(2), "leave_order.json")), (cmd, active_dolls()))
    proxy(real=2, max_players=5, dolls=(1,))
    passes(m, 1, 1)
    check("doll 2 out of the room (it reached the lobby): its game ended", active_dolls() == [1], active_dolls())
    ev = open(os.path.join(P.bot_events(1), os.listdir(P.bot_events(1))[0])).read()
    check("Game Report: doll_leave seat, seat counts", '"doll_leave","a":"%s","b":"seat"' % bot(2) in ev and '"type":"seat"' in ev)
    proxy(real=1, max_players=5, dolls=(1,))
    passes(m, 1, 10)
    check("a real player left: doll 2 not back before 20 s", active_dolls() == [1], active_dolls())
    passes(m, 2, 10)
    check("doll 2 back after 20 s", active_dolls() == [1, 2], active_dolls())
    st2 = json.load(open(os.path.join(P.doll_state(2), "start.json")))
    check("doll 2 back on its second UDP port (5764 + 1), its own instance number, in the same room",
          st2["port"] == 5765 and st2["port_alt"] == 1 and st2["instance"] == 5765 - 5730 + 1, (st2["port"], st2["instance"]))
    proxy(real=2, max_players=5, dolls=(1, 2))
    passes(m, 1, 1)
    proxy(real=1, max_players=5, dolls=(1,))
    passes(m, 3, 10)
    st3 = json.load(open(os.path.join(P.doll_state(2), "start.json")))
    check("its next start in the same room: the first port again (5741), in turn", st3["port"] == 5741 and st3["port_alt"] == 0,
          st3["port"])
    with open(R.path("var", "lib", "mpohost", "bot1", "run", "started"), "w") as f:
        f.write("1800000600")                 # the host started again: a new room
    proxy(real=2, max_players=5, dolls=(1, 2))
    passes(m, 1, 1)
    proxy(real=1, max_players=5, dolls=(1,))
    passes(m, 3, 10)
    st4 = json.load(open(os.path.join(P.doll_state(2), "start.json")))
    check("after a host restart: the turn starts again with the first port", st4["port"] == 5741 and st4["port_alt"] == 0
          and port_first["port"] == 5741, (port_first["port"], st4["port"]))

    # 4. the proxy's seat orders (hostnet/seats.py): the ordered doll stopped DOLL_LEAVE_GRACE_S after the order
    m = reset(count=2)
    proxy(real=1, seats={"seats": 5, "real_players": 1, "dolls_in_room": 0, "dolls_wanted": 2, "keep": 1, "play": True, "orders": {}})
    passes(m, 3, 25)
    check("proxy seats: 2 wanted, 2 started", active_dolls() == [1, 2], active_dolls())
    t0 = m.clock.t
    proxy(real=3, dolls=(1, 2), seats={"seats": 5, "real_players": 3, "dolls_in_room": 2, "dolls_wanted": 1, "keep": 1,
                                       "play": True, "orders": {"0x6F000002": {"reason": "seat", "since": t0}}})
    passes(m, 1, 3)
    check("ordered doll 2 still given its grace (its brain leaves by itself)", active_dolls() == [1, 2], active_dolls())
    passes(m, 1, 9)
    check("ordered doll 2 still given its grace 12 s after the order", active_dolls() == [1, 2], active_dolls())
    passes(m, 2, 3)
    log = R.read("var", "log", "mpohost", "manager", sorted(os.listdir(R.path("var", "log", "mpohost", "manager")))[-1])
    evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
    check("still in the room after DOLL_LEAVE_GRACE_VR_S (15 s): a forced leave, its game stopped, said in the log and the "
          "Game Report", active_dolls() == [1] and "forced leave: doll %s" % bot(2) in log and
          any(e["type"] == "doll_leave" and e["b"] == "seat_forced" for e in evs), (active_dolls(), evs[-3:]))
    proxy(real=3, dolls=(1,), seats={"seats": 5, "real_players": 3, "dolls_in_room": 1, "dolls_wanted": 1, "keep": 1,
                                     "play": True, "orders": {}})
    passes(m, 4, 25)
    check("the forced doll does not come back while the real player holds the seat", active_dolls() == [1], active_dolls())
    R.agent("dolls-set", host=1, stdin={"count": 0})
    passes(m, 1, 12)
    a12 = active_dolls()
    passes(m, 2, 5)
    check("a removed doll that stays in the room: told to leave, a forced leave after DOLL_LEAVE_TIMEOUT_VR_S (15 s)",
          a12 == [1] and active_dolls() == [], (a12, active_dolls()))

    # 4b. a rename order the proxy gave about the doll's previous game does not stop its new game
    m = reset(count=1)
    proxy(real=1, seats={"seats": 5, "real_players": 1, "dolls_in_room": 0, "dolls_wanted": 1, "keep": 1, "play": True, "orders": {}})
    passes(m, 1, 1)
    t_start = json.load(open(os.path.join(P.doll_state(1), "start.json")))["t"]
    proxy(real=1, dolls=(1,), seats={"seats": 5, "real_players": 1, "dolls_in_room": 1, "dolls_wanted": 1, "keep": 1, "play": True,
                                     "orders": {"0x6F000001": {"reason": "rename", "since": t_start - 5}}})
    passes(m, 3, 3)
    check("an order older than the doll's start is not its own: the new game keeps playing", active_dolls() == [1], active_dolls())

    # 4c. a doll whose seat file still holds a leave order about its previous game (still in the host's room) is not
    # started until the host's game dropped that one (else its new game reads the order and leaves at once)
    m = reset(count=1)
    seat = {"v": 1, "doll": 1, "id": "0x6F000001", "room": True, "in_room": True, "leave": True, "leave_reason": "rename"}
    R.write_json(seat, "var", "lib", "mpohost", "bot1", "seats", "doll1.json")
    proxy(real=1, seats={"seats": 5, "real_players": 1, "dolls_in_room": 0, "dolls_wanted": 1, "keep": 1, "play": True, "orders": {}})
    passes(m, 2, 25)
    check("seat file: leave, the old game still in the room: no start", active_dolls() == [], active_dolls())
    R.write_json(dict(seat, in_room=False, leave=False, may_join=True), "var", "lib", "mpohost", "bot1", "seats", "doll1.json")
    passes(m, 2, 25)
    check("seat file cleared (the old game dropped): started", active_dolls() == [1], active_dolls())
    os.unlink(R.path("var", "lib", "mpohost", "bot1", "seats", "doll1.json"))

    # 5. a live rename: leaves and comes back under its new name (no back-off)
    m = reset(count=1)
    proxy(real=1)
    passes(m, 2, 25)
    calls = open(R.path("systemd", "calls.log")).read().count("stop --no-block mpodoll@1.service")
    R.agent("doll-set", host=1, stdin={"slot": 1, "name": "FOX_BOT"})
    passes(m, 1, 1)
    check("renamed doll stopped (and started again: no back-off for a rename)",
          open(R.path("systemd", "calls.log")).read().count("stop --no-block mpodoll@1.service") == calls + 1)
    passes(m, 1, 25)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("renamed doll back under its new name", active_dolls() == [1] and st["name"] == "FOX_BOT", st.get("name"))

    # 6. a removed slot leaves
    m = reset(count=2)
    proxy(real=1)
    passes(m, 3, 25)
    R.agent("dolls-set", host=1, stdin={"count": 1})
    passes(m, 1, 1)
    check("count 2 -> 1: doll 2 stopped", active_dolls() == [1], active_dolls())

    # 7. out of soldiers: back after DOLL_RESTORE_S
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    R.systemctl("stop", "mpodoll@1.service")
    R.write_json({"t": int(m.clock.t * 1000), "name": bot(1)}, "var", "lib", "mpohost", "doll1", "out_of_soldiers.json")
    passes(m, 2, 25)
    check("out of soldiers: not back within 60 s", active_dolls() == [], active_dolls())
    passes(m, 2, 15)
    check("out of soldiers: back after 60 s (its unit restored at start)", active_dolls() == [1], active_dolls())

    # 8. host stopped: its dolls stopped once its room is gone 30 s
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    R.systemctl("stop", "mpohost@1.service")
    passes(m, 1, 10)
    check("host stopped: its doll kept for 30 s (a restart)", active_dolls() == [1], active_dolls())
    s = passes(m, 2, 20)
    check("host stopped: doll stopped, waiting host_stopped", active_dolls() == [] and s["hosts"]["1"]["waiting_code"] == "host_stopped",
          s["hosts"]["1"])

    # 9. the server's limit of members, and a room under real time
    m = reset(count=3, MEMBERS_MAX="2")
    proxy(real=1)
    s = passes(m, 3, 25)
    check("the owner's limit of 2 members: one doll beside the host, then server_full", active_dolls() == [1] and
          s["hosts"]["1"]["waiting_code"] == "server_full" and "limit is 2" in s["hosts"]["1"]["waiting_why"], s["hosts"]["1"])
    m = reset(count=1)
    proxy(real=1, dolls=[1])
    passes(m, 2, 25)
    st = {"state": "running", "pace": 1.0, "pid": os.getpid(), "runtime_pid": 0, "emu_us": 0, "brain": {"stage": "n01"}}
    inst = {"host": P.host_inst(1), "doll1": P.doll_inst(1)}
    t = [1.8e9, 0.0]

    def play(seconds, speed):
        out = None
        for _ in range(seconds // 2):
            t[0] += 2
            t[1] += 2 * speed
            for name, d in inst.items():
                os.makedirs(d, exist_ok=True)
                f = os.path.join(d, "status.json")
                with open(f, "w") as fh:
                    json.dump(dict(st, emu_us=int(t[1] * 1e6) if name == "host" else int(t[0] * 1e6) - int(1.8e15)), fh)
                os.utime(f, (t[0], t[0]))
            out = m.tick()["hosts"]["1"]["pace"]
            m.clock.t += 2
        return out

    def said():
        out = []
        for f in sorted(glob.glob(os.path.join(P.bot_events(1), "*.jsonl"))):
            out += [json.loads(x) for x in open(f) if '"slow"' in x]
        return [(e["a"], e["b"], e["c"]) for e in out]
    p = play(100, 1.0)
    check("the room at real time: 1.0, nothing said", p["host"] == 1.0 and p["dolls"] == 1.0 and not p["slow"] and said() == [], p)
    p = play(120, 0.90)
    check("the host at 0.90 for two minutes: said once, with one doll to take out", p["slow"] and p["who"] == "host" and
          p["host"] < 0.92 and p["take_out"] == 1 and len(said()) == 1 and said()[0][0] == "host" and said()[0][2] == "1", (p, said()))
    a = R.agent("status", host=1)
    check("the agent's status tells it", a["pace"]["slow"] and a["pace"]["take_out"] == 1 and a["server"]["budget"]["members"] == 2, (a.get("pace"), a["server"]["budget"]))
    p = play(120, 1.0)
    check("at real time again: said, once", not p["slow"] and len(said()) == 2 and said()[1][0] == "", (p, said()))
    for d in inst.values():
        os.unlink(os.path.join(d, "status.json"))

    # 10. ranked room: AUTO with the floor, and a leave order before the stop
    m = reset(count=2)
    R.agent("dolls-set", host=1, stdin={"level": 3, "auto": False, "ranked_floor": 6})
    proxy(real=1, max_players=5, rc=True)
    passes(m, 3, 25)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("ranked: AUTO forced, its lower bound the floor 6", st["auto"] and st["lo"] == 6 and st["level"] >= 6 and st["ranked"], st)
    os.makedirs(P.doll_inst(2), exist_ok=True)
    proxy(real=2, max_players=5, rc=True, dolls=(1, 2))
    passes(m, 1, 1)
    cmd = open(os.path.join(P.doll_inst(2), "command")).read() if os.path.exists(os.path.join(P.doll_inst(2), "command")) else ""
    check("ranked: the newest doll told to leave first (white flag before it goes)", "leave" in cmd and active_dolls() == [1, 2], (cmd, active_dolls()))
    passes(m, 9, 1)
    check("ranked: still given its grace 10 s after the order", active_dolls() == [1, 2], active_dolls())
    passes(m, 11, 2)
    check("ranked: stopped after the grace (DOLL_LEAVE_GRACE_S, 30 s)", active_dolls() == [1], active_dolls())

    # 11. a level change goes to the running doll as an order
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    os.makedirs(P.doll_inst(1), exist_ok=True)
    R.agent("doll-set", host=1, stdin={"slot": 1, "level": 9, "auto": False})
    passes(m, 1, 1)
    cmd = open(os.path.join(P.doll_inst(1), "command")).read()
    check("level 9 sent to the running doll", "level 9" in cmd and active_dolls() == [1], cmd)

    # 12. no disc
    m = reset(count=1)
    os.rename(R.path("var", "lib", "mpohost", "discs", "ULUS10290.iso"), R.path("var", "lib", "mpohost", "discs", "x.iso"))
    proxy(real=1)
    s = passes(m, 1, 1)
    check("no disc image: no_disc", s["hosts"]["1"]["waiting_code"] == "no_disc" and active_dolls() == [], s["hosts"]["1"])
    os.rename(R.path("var", "lib", "mpohost", "discs", "x.iso"), R.path("var", "lib", "mpohost", "discs", "ULUS10290.iso"))

    # 13. play alone (tests): dolls with no real player
    m = reset(count=1, DOLL_PLAY_ALONE="1")
    proxy(real=0)
    passes(m, 1, 1)
    check("DOLL_PLAY_ALONE=1: a doll with no real player", active_dolls() == [1], active_dolls())
    # 14. an ejected doll (its brain's exit code 4, BRAIN / HOSTOPS 21/12): the seat stays empty, the owner brings it back
    def ejected(n):
        R.systemctl("stop", "mpodoll@%d.service" % n)              # mpohost-run: the mark, then exit 4 (no systemd restart)
        json.dump({"t": 0, "name": bot(n)}, open(os.path.join(P.doll_state(n), "ejected.json"), "w"))
    m = reset(count=3)
    proxy(real=2)
    passes(m, 3, 25)
    check("2 real players: 2 of 3 dolls wanted", active_dolls() == [1, 2], active_dolls())
    ejected(2)
    s = passes(m, 6, 60)
    h1 = s["hosts"]["1"]
    check("doll 2 ejected: not started again, its seat left empty (doll 3 does not take it)", active_dolls() == [1], active_dolls())
    check("the manager says it: waiting ejected, ejected [2]", h1["waiting_code"] == "ejected" and h1["ejected"] == [2], h1)
    live = R.agent("dolls-get", host=1)["live"]
    check("dolls-get: doll 2's state ejected", live[1]["state"] == "ejected" and live[2]["state"] == "waiting", live)
    m2 = MM.Manager(clock=m.clock)
    passes(m2, 3, 60)
    check("a new manager (the server's restart) keeps it out", active_dolls() == [1], active_dolls())
    res = R.agent("doll-order", host=1, stdin={"slot": 2, "order": "join"})
    passes(m2, 1, 25)
    check("the owner's doll-order join: doll 2 starts again", res.get("ok") and active_dolls() == [1, 2], (res, active_dolls()))
    ejected(2)
    R.agent("dolls-set", host=1, stdin={"count": 1})
    passes(m2, 1, 25)
    R.agent("doll-add", host=1, stdin={})
    passes(m2, 1, 25)
    check("its slot removed and added again: it may join", active_dolls() == [1, 2], active_dolls())

    # 14b. a forced leave with the doll gate there: the doll's lobby connection cut (mpo-dollgate drop), its game stopped
    # once the host's game dropped it, or 5 s later
    gate = R.path("fakegate")
    with open(gate, "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> %s\necho '{\"ok\": true}'\n" % R.path("gate.txt"))
    os.chmod(gate, 0o755)
    for gone, what in ((True, "out of the room at once: its game stopped then"), (False, "still in the room: its game stopped 5 s later")):
        m = reset(count=1, DOLLGATE_CMD=gate)
        proxy(real=1)
        passes(m, 1, 1)
        R.agent("dolls-set", host=1, stdin={"count": 0})
        proxy(real=1, dolls=(1,))
        passes(m, 1, 16)
        if os.path.exists(R.path("gate.txt")):
            os.unlink(R.path("gate.txt"))
        passes(m, 1, 1)
        asked, still = R.read("gate.txt").split(), active_dolls()
        proxy(real=1, dolls=() if gone else (1,))
        passes(m, 1, 2)
        first = active_dolls()
        passes(m, 3, 2)
        check("forced leave: its lobby connection cut (drop, doll 1); " + what, asked[0] == "drop" and asked[-1] == "1" and
              "--state-dir" in asked and still == [1] and first == ([] if gone else [1]) and active_dolls() == [],
              (asked, still, first, active_dolls()))
    # in a Real Combat room no doll is cut at the gate: the leave by the menu, then its game stopped (30 s)
    m = reset(count=1, DOLLGATE_CMD=gate)
    proxy(real=1, rc=True)
    passes(m, 1, 1)
    R.agent("dolls-set", host=1, stdin={"count": 0})
    proxy(real=1, dolls=(1,), rc=True)
    if os.path.exists(R.path("gate.txt")):
        os.unlink(R.path("gate.txt"))
    passes(m, 1, 25)
    before = active_dolls()
    passes(m, 3, 5)
    check("Real Combat: a doll that does not go is not cut at the gate; its game is stopped after 30 s", before == [1] and active_dolls() == [] and
          not os.path.exists(R.path("gate.txt")), (before, active_dolls()))
    evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
    check("the Game Report: removed_forced", evs[-1]["type"] == "doll_leave" and evs[-1]["b"] == "removed_forced", evs[-2:])
    set_env_keys(P.server_env(), {"DOLLGATE_CMD": ""}, 0o644)

    # 15. a crashed doll (exit code 5): started fresh at once on its other port; a doubling pause while it keeps crashing
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    p0 = json.load(open(os.path.join(P.doll_state(1), "start.json")))["port"]
    for row, held in ((1, 0), (2, 20), (4, 80)):
        R.systemctl("stop", "mpodoll@1.service")
        json.dump({"t": m.clock() * 1000, "n": row, "name": bot(1), "rc": 5},
                  open(os.path.join(P.doll_state(1), "crashed.json"), "w"))
        m.last_start = 0                  # (not the pause between two dolls' starts, tested above)
        early = []
        if held:
            passes(m, 1, held - 5)
            early = active_dolls()
            passes(m, 2, 10)
        else:
            passes(m, 1, 2)
        check("crash %d in a row: %s, then started" % (row, "held %d s" % held if held else "no pause"),
              early == [] and active_dolls() == [1], (early, active_dolls()))
        if row == 1:
            p1 = json.load(open(os.path.join(P.doll_state(1), "start.json")))["port"]
            check("after a crash: its other UDP port", p1 != p0, (p0, p1))
    os.unlink(os.path.join(P.doll_state(1), "crashed.json"))

    # 15a. the owner's `doll-order leave` (his new unit played now): it leaves as a player does and a new game starts at once
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    proxy(real=1, dolls=[1])
    passes(m, 3, 10)
    t0 = json.load(open(os.path.join(P.doll_state(1), "start.json")))["t"]
    os.makedirs(P.doll_inst(1), exist_ok=True)
    cmdf = os.path.join(P.doll_inst(1), "command")
    if os.path.exists(cmdf):
        os.unlink(cmdf)
    r = R.agent("doll-order", host=1, stdin={"slot": 1, "order": "leave"})
    passes(m, 1, 2)
    asked = open(cmdf).read().splitlines() if os.path.exists(cmdf) else []
    still = active_dolls()
    proxy(real=1)                                    # it is out of the room
    passes(m, 1, 2)
    gone = active_dolls()
    passes(m, 2, 2)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json"))) if active_dolls() else {"t": 0}
    evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
    check("doll-order leave: END BATTLE first, out, and a new game at once, told as the owner's", r.get("ok") and asked == ["leave"] and
          still == [1] and gone in ([], [1]) and active_dolls() == [1] and st["t"] > t0 and
          [e["b"] for e in evs if e["type"] == "doll_leave"][-1] == "owner", (r, asked, still, gone, st["t"] - t0))

    # 15b. a doll whose game runs but that is not in the room (audit M2): stopped and started again; one in the room, one
    # still on its way in and one of a room that just came back are left alone
    m = reset(count=1)
    proxy(real=1)
    passes(m, 1, 1)
    t0 = json.load(open(os.path.join(P.doll_state(1), "start.json")))["t"]
    passes(m, 19, 30)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("never in the room, 570 s after its start: left to its join", active_dolls() == [1] and st["t"] == t0, (st["t"] - t0))
    passes(m, 2, 30)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    row = json.load(open(os.path.join(P.doll_state(1), "crashed.json")))
    log = open([os.path.join(d, f) for d, _, fs in os.walk(R.path("var", "log", "mpohost", "manager")) for f in fs][-1]).read()
    check("after 600 s: stopped, a new game started on its other port, said", active_dolls() == [1] and 600 <= st["t"] - t0 <= 640 and
          row["n"] == 1 and "did not get into the room in 6" in log, (st["t"] - t0, row))
    t1 = st["t"]
    proxy(real=1, dolls=[1])
    passes(m, 40, 30)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("in the room for 20 minutes: left alone", st["t"] == t1 and active_dolls() == [1])
    proxy(real=1)
    passes(m, 3, 30)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json")))
    check("out of the room for 90 s: not yet", st["t"] == t1)
    passes(m, 2, 30)
    st = json.load(open(os.path.join(P.doll_state(1), "start.json"))) if active_dolls() else {"t": 0}
    check("out of the room for 2 minutes: a new game", st["t"] > t1 + 1200 and active_dolls() == [1], st["t"] - t1)
    evs = [json.loads(x) for f in os.listdir(P.bot_events(1)) for x in open(os.path.join(P.bot_events(1), f))]
    check("the Game Report: doll_leave astray, twice", [e["b"] for e in evs if e["type"] == "doll_leave"][-2:] == ["astray", "astray"])
    os.unlink(os.path.join(P.doll_state(1), "crashed.json"))

    # 15c. the server's clock set back an hour, or 40 days ahead: an order to leave counts from its own moment, one given just
    # before the change too
    for shift in (-3600, 40 * 86400):
        for when in ("after", "before"):
            m = reset(count=1)
            steady = {"t": 1000.0}
            m.mono = lambda: steady["t"]             # noqa: B023
            m.off = m.clock() - m.mono()
            seats = {"seats": 5, "keep": 1, "real_players": 1, "dolls_wanted": 1, "play": True, "orders": {}}

            def run(k):
                for _ in range(k):
                    m.tick()
                    m.clock.t += 2.0
                    steady["t"] += 2.0             # noqa: B023

            def order():
                proxy(real=5, dolls=[1], seats=dict(seats, real_players=5, dolls_wanted=0, orders={          # noqa: B023
                    "0x6F000001": {"reason": "seat", "since": m.clock()}}))         # noqa: B023
            proxy(real=1, dolls=[1], seats=seats)
            run(15)
            up = active_dolls()
            if when == "before":
                order()
                run(2)
            m.clock.t += shift
            run(2)
            if when == "after":
                order()
            run(3)
            early = active_dolls()
            run(9)                                      # 15 s (VR), then its connection cut or its game stopped
            check("clock %+d s, the order given %s: the doll is gone after its limit, not before" % (shift, when),
                  up == [1] and early == [1] and active_dolls() == [], (up, early, active_dolls()))

    # 16. a doll whose profile (A22) does not fit the room's limits stays out, told so; the others play
    if os.path.isfile(os.path.join(REPO, "tools", "units", "records.py")):
        m = reset(count=2)
        prof = R.agent("dolls-get", host=1)["slots"][0].get("profile")
        check("no profile until one is given", prof is None, prof)
        import test_profiles as TP
        prof = TP.plus_profile("US")
        res = R.agent("doll-set", host=1, stdin={"slot": 1, "profile": prof})
        check("doll-set {profile} accepted", res.get("ok"), res)
        R.agent("settings-set", host=1, stdin={"settings": {"values": {"w_rifles": 1}}})
        proxy(real=1)
        s = passes(m, 3, 25)
        h1 = s["hosts"]["1"]
        check("ASSAULT RIFLES prohibited: the doll that carries one stays out, the other plays", active_dolls() == [2] and
              h1["waiting_code"] == "unit" and h1["units_out"]["1"][0]["code"] == "weapon_class_limit", h1)
        lv = R.agent("dolls-get", host=1)["live"][0]
        check("dolls-get: state unit_out with the reasons", lv["state"] == "unit_out" and
              lv["reasons"][0]["path"].startswith("unit.soldiers[0].equipment"), lv)
        R.agent("doll-set", host=1, stdin={"slot": 1, "profile": dict(prof, fit="derive")})
        passes(m, 2, 25)
        check("the same doll with fit derive: it joins", active_dolls() == [1, 2], active_dolls())
        R.agent("doll-set", host=1, stdin={"slot": 1, "profile": None})
        R.agent("settings-set", host=1, stdin={"settings": {"values": {"w_rifles": 0}}})

    m = reset(count=1, DOLL_PLAY_ALONE="1")
    proxy(real=0)
    passes(m, 1, 1)
    mj = json.load(open(R.path("var", "lib", "mpohost", "manager.json")))
    check("manager.json: what it counted", "budget" in mj and mj["hosts"]["1"]["dolls_set"] == 1)
    R.close()
    return done("test_doll_manager")


if __name__ == "__main__":
    sys.exit(main())
