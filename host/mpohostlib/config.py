"""A server's configuration as the agent and the manager read it: server.env (with its defaults), the hosts, each host's
env, game file and dolls file, and the files the manager hands to the doll gate and the lobby proxy."""
import glob
import json
import os
import re

from . import dolls as D
from . import gamefile as G
from . import own
from . import paths as P
from . import table as T
from .util import read_env, read_json, read_text, write_atomic, write_json

# server.env keys and their defaults (host/server.env.example says what each one does)
SERVER_DEFAULTS = {
    "NETWORK_CUSTOM": "0",
    "GATE_HOST": "mpo.savemgo.com", "GATE_PORT": "5731",
    "STUN_HOST": "stun.mgo2pc.com", "STUN_PORT": "3478",
    "STUN2_HOST": "stun.sipgate.net, stunserver2025.stunprotocol.org", "STUN2_PORT": "3478",      # when that one is of no use; "": none
    "WEB_HOST": "mpo.savemgo.com", "WEB_PORT": "80",
    "UPDATE_URL": "http://mgo2pc.com/files/mpo/",
    "HOLD_SLOW_PLAYERS": "1",            # a player whose console hangs for some seconds stays in the room (the project's notes)
    "MAPS_SOURCE": "savemgo",            # whose custom maps the hosts play: SaveMGO's list (UPDATE_URL), or "own" (stages.py add)
    "DISC_DIR": "/var/lib/mpohost/discs",
    "PROGRAM": "",                       # empty: /opt/mpohost/bin/mpo-host, else the test build's mpo-test
    "GRAPHICS": "null",
    "NICE_HOST": "5", "NICE_DOLL": "10",
    "INSTANCE_BASE": "0",
    "DOLL_PORT_BASE": "5740",
    "DOLL_PORT_ALT_BASE": "",                # empty: DOLL_PORT_BASE + 24 (config.doll_port)
    "DOLL_KEEP_SEAT": "1",
    "DOLL_PLAY_ALONE": "0",
    "DOLL_START_GAP_S": "20",
    "DOLL_BACK_S": "20",
    "DOLL_RESTORE_S": "60",
    "DOLL_LEAVE_GRACE_S": "30",
    "DOLL_LEAVE_GRACE_VR_S": "15",
    "HOST_LEAVE_TIMEOUT_S": "15",
    "DOLL_ALONE_GRACE_S": "60",
    "HOST_TAKES_SEAT": "auto",
    "MEMBERS_PER_CORE": "4",             # capacity.py
    "MEMBERS_MAX": "",                   # the owner's own limit (the agent's members-max); empty: by cores and memory
    "MEM_PER_MEMBER_MB": "215",
    "MEM_RESERVE_MB": "400",
    "DOLLGATE": "1",
    "DOLLGATE_CMD": "",
    "DOLLGATE_PORT_BASE": "",
    "DOLLGATE_WEAPON_PARAMS": "",
    "DOLLGATE_WEAPON_PARAMS_URL": "",
    "HOST_ONLY": "1",
    "HOST_SHOWN": "1",
    "SCHEDULE": "off",
}
SAVEMGO = {"gate": "mpo.savemgo.com", "gate_port": 5731, "stun": "stun.mgo2pc.com", "stun_port": 3478,
           "web": "mpo.savemgo.com", "web_port": 80}


ROOTED_KEYS = ("DISC_DIR", "SAVES_DIR", "PROGRAM", "MPO_CIPHER_TABLE", "MPO_NAVSERVE", "MPO_NAV_STAGES",
               "DOLLGATE_WEAPON_PARAMS")


def server():
    """server.env over its defaults. Under MPOHOST_ROOT (a test root) the standard folders of a path value
    (/var/lib/mpohost, /opt/mpohost, /etc/mpohost) are taken inside that root, as every other path is."""
    e = dict(SERVER_DEFAULTS)
    e.update(read_env(P.server_env()))
    root = os.environ.get("MPOHOST_ROOT", "").rstrip("/")
    if root:
        for k in ROOTED_KEYS:
            v = e.get(k) or ""
            if v.startswith(("/var/lib/mpohost", "/opt/mpohost", "/etc/mpohost")) and not v.startswith(root + "/"):
                e[k] = root + v
    return e


def ival(env, key, default=0):
    try:
        return int(str(env.get(key, default)).strip())
    except ValueError:
        return int(SERVER_DEFAULTS.get(key, default) or default)


def hosts():
    out = []
    for f in glob.glob(os.path.join(P.CONF, "bot*.env")):
        m = re.match(r"^bot(\d+)\.env$", os.path.basename(f))
        if m and 1 <= int(m.group(1)) <= P.MAX_HOSTS:
            out.append(int(m.group(1)))
    return sorted(out)


HOST_KEYS = ("HOST_ACCOUNT_ID", "HOST_ACCOUNT_PASSWORD", "HOST_GAME", "HOST_DISC", "UDP_PORT")


def host_env(h):
    """bot<h>.env. The file holds the account, so root alone reads it: the agent and the manager do; the host's own
    service has the same keys in its environment, given by systemd (EnvironmentFile); a doll's service is told its game
    and disc in start.json and never asks here."""
    if os.environ.get("BOT") == str(h) and "HOST_DISC" in os.environ:
        return {k: os.environ[k] for k in HOST_KEYS if k in os.environ}
    return read_env(P.bot_env(h))


def host_game(h):
    """(game, disc) of a host: HOST_GAME / HOST_DISC of its env, the game file's game otherwise."""
    e = host_env(h)
    disc = (e.get("HOST_DISC") or "").upper()
    game = e.get("HOST_GAME") or (T.DISCS.get(disc, (None,))[0]) or "plus"
    return game, disc


def host_port(h, env=None):
    e = env if env is not None else host_env(h)
    try:
        return int(e.get("UDP_PORT") or (P.PORT_BASE + h - 1))
    except ValueError:
        return P.PORT_BASE + h - 1


def instance_of_port(port, srv=None):
    """The game instance's number for a UDP port: the test build takes its UDP port from MPO_INSTANCE (5730 + N - 1,
    the project's notes), so the number follows the port."""
    return port - P.PORT_BASE + 1


def doll_port(n, srv=None, alt=0):
    """Doll n's UDP ports: DOLL_PORT_BASE + n - 1 (5740 .. 5763) and, its second one, DOLL_PORT_ALT_BASE + n - 1
    (default DOLL_PORT_BASE + 24: 5764 .. 5787). A doll uses them in turn at every start in the same room (doll_ports):
    a doll started again into the room it left, on the UDP port (and instance) of its previous life, fails its P2P join
    (after 20 s) and the host's game then drops another member with it, a real player or a doll;
     the same doll from another UDP port joins fine."""
    s = srv or server()
    base = ival(s, "DOLL_PORT_BASE", P.DOLL_PORT_BASE)
    if alt:
        base = ival(s, "DOLL_PORT_ALT_BASE", base + P.MAX_HOSTS * P.SLOTS)
    return base + n - 1


def doll_next_port(n, room, srv=None):
    """(port, alt) for doll n's next start into `room` (its host's run: the host's start time): the port it did not use
    the last time in that room; the first port again once the host started again (a new room). Kept in
    /var/lib/mpohost/doll<n>/ports.json {room, alt}."""
    path = os.path.join(P.doll_state(n), "ports.json")
    last = read_json(path, {}) or {}
    alt = 0
    if room and last.get("room") == room:
        alt = 1 - int(last.get("alt", 0) or 0)
    try:
        own.make_dirs(P.doll_state(n))
        write_json(path, {"room": room, "alt": alt})
    except OSError:
        pass
    return doll_port(n, srv, alt), alt


def load_settings(h, game=None):
    """(Settings, warnings, text) of a host's game file; the game's defaults when it has none."""
    text = read_text(P.bot_game(h))
    g = game or host_game(h)[0]
    if text is None:
        return G.defaults(g), [], None
    s, w = G.parse_file(text, g)
    return s, w, text


def room_settings(h, game=None):
    """The settings the running room was made with (its host's run keeps the game file it started from), else the saved
    ones: a doll joins the room as it is, not as it will be after the next restart."""
    g = game or host_game(h)[0]
    text = read_text(os.path.join(P.bot_run(h), "game.src"))
    return G.parse_file(text, g)[0] if text is not None else load_settings(h, g)[0]


def save_settings(h, s):
    text = G.format_file(s, h)
    write_atomic(P.bot_game(h), text, 0o640, owner=service_owner())
    return text


def load_dolls(h):
    return D.normalize(read_json(P.bot_dolls(h), None))


def save_dolls(h, cfg):
    write_json(P.bot_dolls(h), cfg, 0o644)


def service_owner():
    """(uid, gid) of the root user and the mpohost group, for the files the services read; None when not there."""
    try:
        import pwd
        return 0, pwd.getpwnam(own.USER).pw_gid
    except (KeyError, ImportError):
        return None


def doll_account(slot):
    """A doll's log-in on its host's doll gate: DOLL_<slot>, no password (hostnet/dollgate.py)."""
    return "DOLL_%d" % slot


def names_path(h):
    """The dolls' names file of host h, read by its doll gate at each log-in and by its lobby proxy (a doll renamed in
    the room is told to leave): /var/lib/mpohost/bot<h>/doll_names.json, {"names": {"<slot>": name}} (hostnet/names.py)."""
    return os.path.join(P.bot_state(h), "doll_names.json")


def names_files(h, cfg, srv=None):
    """The names file from the host's dolls file (the one place an owner's names are kept); True when it changed."""
    obj = {"names": {str(s): cfg["slots"][s - 1]["name"] for s in range(1, P.SLOTS + 1)}}
    path = names_path(h)
    if read_json(path) != obj:
        own.make_dirs(os.path.dirname(path))
        write_json(path, obj, 0o644)
        return True
    return False


def gate_args(h, srv=None):
    """mpo-dollgate's arguments for host h (its ports: 5900 + 10 x (h - 1) unless DOLLGATE_PORT_BASE moves them)."""
    s = srv or server()
    a = ["--bot", str(h), "--state-dir", P.bot_state(h)]
    if str(s.get("DOLLGATE_PORT_BASE") or "").strip():
        a += ["--port-base", str(ival(s, "DOLLGATE_PORT_BASE") + 10 * (h - 1))]
    return a


def door_path(n):
    """There while doll n may enter its host's room (mpodoll-manager doors): its game waits at JOIN GAME for it."""
    return os.path.join(P.doll_state(n), "door")


def gate_dolls(h):
    """{slot: whether that doll is in the doll gate's lobby, so at the menu where it joins}, None when the gate does not say."""
    d = (read_json(os.path.join(P.bot_state(h), "dollgate_status.json"), {}) or {}).get("dolls")
    if not isinstance(d, dict):
        return None
    return {int(n): bool(v.get("in_lobby")) for n, v in d.items() if n.isdigit() and isinstance(v, dict)}


def gate_weapons(h):
    """Where host h's doll gate has the weapon values from ("none": no doll can log in), "" without a gate's word, and on the discs of
    the first MPO, whose game never asks for them [NET: no file of the three names them]."""
    if host_game(h)[0] != "plus":
        return ""
    return (read_json(os.path.join(P.bot_state(h), "dollgate_status.json"), {}) or {}).get("weapon_values") or ""


def weapon_args(srv, net, disc):
    """Where the dolls' weapon values come from (hostnet/webfiles.py): the web server that the host itself uses, unless the owner names another
    address or a file; without them no doll can log in. The package's own copy is the spare. The first MPO's game asks for none."""
    if T.DISCS.get(disc, ("",))[0] == "mpo":
        return []
    a = ["--region", T.DISCS.get(disc, ("", "US"))[1].lower()]
    if srv.get("DOLLGATE_WEAPON_PARAMS"):
        a += ["--weapon-params", srv["DOLLGATE_WEAPON_PARAMS"]]
    a += ["--weapon-params-url", srv.get("DOLLGATE_WEAPON_PARAMS_URL") or "http://%s%s/{region}/mpo/text/weapon_params.bin" % (
        net["web"], "" if net["web_port"] == 80 else ":%d" % net["web_port"])]
    spare = os.path.join(P.HOME, "private", "weapon_params.bin")
    return a + (["--weapon-params-spare", spare] if os.path.isfile(spare) else [])


def lists_read(h):
    """(black, white, white_only) of host h: /etc/mpohost/blacklist (every host's) and bot<h>.whitelist."""
    black = [x.strip() for x in (read_text(P.blacklist(), "") or "").splitlines() if x.strip() and not x.startswith("#")]
    white, only = [], False
    for x in (read_text(P.bot_white(h), "") or "").splitlines():
        s = x.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^only\s*=\s*(on|off)$", s, re.I)
        if m:
            only = m.group(1).lower() == "on"
        else:
            white.append(s)
    return black, white, only


def lists_auto(h):
    """The owner's switch for host h's automatic lists (bot<h>.lists, "auto = on"): off until he turns it on himself, so
    a stored name or an earlier version's "only = on" never starts ejecting anyone by itself."""
    m = re.search(r"^\s*auto\s*=\s*(on|off)\s*$", read_text(P.bot_lists(h), "") or "", re.I | re.M)
    return bool(m) and m.group(1).lower() == "on"


# The host bot's EJECT PLAYER by name, opened for each disc once it was proven there in a match, checked against the lobby's
# log: the player list's row is read again at every step and any doubt ejects nobody (BRAIN.md 9d; runs m30 VOTE and m31
# IMMEDIATE on MPO+ US, 4 of 4 right; TEST jp_plus_1222 on MPO+ JP and eu_plus_1222 on MPO+ EU, VOTE, 2 of 2 each; MPO, where YES
# ejects at once: BRAIN cljp1_1222 on JP and clusrc1_1222 on US, 2 of 2 each, clht1 on EU, an order and the black list; an early
# version had ejected the wrong player in m26).
KICK_DISCS = {"ULUS10290", "ULJM05261", "ULES01003", "ULES00645", "ULUS10202", "ULJM05193"}
# The automatic lists (the brain ejects on join), each opened for a disc once a match has shown it there. The black list: a
# listed joiner ejected, an unlisted one and a renamed doll left alone (BRAIN m34, MPO+ US; BRAIN clht1, MPO EU; 22/12). The white list (only its
# names may play): an unlisted player ejected, a listed one left alone (BRAIN m35, MPO+ US, 22/12). The other discs wait for a
# run of their own. Names can be stored meanwhile; no list ejects anyone until the owner turns lists_auto on.
BLACK_DISCS = {"ULUS10290", "ULES00645"}
WHITE_DISCS = {"ULUS10290"}


def host_disc(h):
    return host_game(h)[1] if h else ""


def kick_ok(h):
    """Whether host h's bot may be told to eject a player by name (MPOHOST_TEST_KICK=1: tests and proof runs only)."""
    return host_disc(h) in KICK_DISCS or os.environ.get("MPOHOST_TEST_KICK") == "1"


def lists_ok(h):
    """Whether host h's black list may eject by itself."""
    return host_disc(h) in BLACK_DISCS or os.environ.get("MPOHOST_TEST_KICK") == "1"


def white_ok(h):
    return host_disc(h) in WHITE_DISCS or os.environ.get("MPOHOST_TEST_KICK") == "1"


def kick_why(h):
    """"" or the reason kick is refused for host h: the program's key and the same in English."""
    if kick_ok(h):
        return "", ""
    d = host_disc(h)
    if T.DISCS.get(d, ("",))[0] == "mpo":
        return "@kick_off_mpo", "kicking a player is not possible yet in the first MPO: the host bot cannot be sure to eject the right one"
    return "@kick_off_disc|" + (d or "-"), ("kicking a player is not proven yet on this disc (%s): the host bot could eject another "
                                            "player than the one named" % (d or "none"))


LISTS_OFF_TEXT = "the automatic lists are not proven yet on this host's disc: nobody is ejected by them"
WHITE_OFF_TEXT = "letting only the white list's names play is not proven yet on this host's disc: nobody is ejected by it"


def lists_path(h):
    return os.path.join(P.bot_state(h), "lists.json")


def write_lists_file(h):
    """The lists for the host's brain (--lists-file), re-read by it when the file changes: {"mode": "off" |
    "black" | "white", "black": [names], "white": [names]}; white = only the white list's names may play (the owner's
    white-only; a name that is also on the black list may not), black = the black list's names are ejected; dolls are
    never ejected. While the owner's switch lists_auto is off, or lists_ok() is false, the file says off, with no names
    (the owner's lists stay in /etc/mpohost)."""
    black, white, only = lists_read(h) if lists_ok(h) and lists_auto(h) else ([], [], False)
    if not white_ok(h):
        white, only = [], False
    obj = {"mode": "white" if only else ("black" if black else "off"), "black": black,
           "white": [n for n in white if n not in black]}
    own.make_dirs(P.bot_state(h))
    write_json(lists_path(h), obj, 0o644)
    return obj["mode"]


def seats_dir(h):
    return os.path.join(P.bot_state(h), "seats")


def proxy_status(h):
    """The lobby proxy's room state (hostnet/proxy.py status.json) of host h, or {}."""
    return read_json(os.path.join(P.bot_run(h), "proxy", "status.json"), {}) or {}


def room_over(h):
    """The last room's state says "created" until a new proxy writes its own; a server that went down hard leaves it so, and a program that
    looks in that moment sees a room that is not there [found in run whole2: ONLINE with the lobby away]. First thing at every start."""
    p = os.path.join(P.bot_run(h), "proxy", "status.json")
    px = read_json(p, {}) or {}
    if px.get("created"):
        write_json(p, dict(px, created=False), 0o644)


def runtime_status(path):
    return read_json(path, {}) or {}


def hold_slow(srv):
    """The protection of slow players in the hosts' games (on unless the owner switched it off)."""
    return str(srv.get("HOLD_SLOW_PLAYERS", "1")).strip() != "0"


def max_players(px, s):
    """MAX NUMBER OF PLAYERS as the owner set it: who can play. In a HOST-ONLY room the game itself adds one for the host, who does not
    (the lobby's number, px["max_players"], is then one more; the project's notes)."""
    m = px.get("max_players")
    return int(m) - (1 if px.get("host_plays") is False else 0) if m else int(s["values"].get("max_players", 6))


def stun_list(text, port=3478):
    """STUN2_HOST: [(name, port)] of "name, name:port ..."."""
    out = []
    for w in re.split(r"[,\s]+", (text or "").strip()):
        m = re.match(r"^([A-Za-z0-9.-]+)(?::(\d{1,5}))?$", w)
        if m:
            out.append((m.group(1), int(m.group(2) or port)))
    return out


def network(srv=None):
    s = srv or server()
    custom = str(s.get("NETWORK_CUSTOM", "0")) == "1"
    cur = {"custom": custom, "gate": s["GATE_HOST"], "gate_port": ival(s, "GATE_PORT", 5731), "stun": s["STUN_HOST"],
           "stun_port": ival(s, "STUN_PORT", 3478), "web": s["WEB_HOST"], "web_port": ival(s, "WEB_PORT", 80)}
    if not custom:
        cur.update(SAVEMGO)
    # the second STUN servers; with servers of one's own the built-in ones are not asked (a test never leaves its machine)
    two = (s.get("STUN2_HOST") or "").strip()
    cur["stun2"], cur["stun2_port"] = "" if custom and two == SERVER_DEFAULTS["STUN2_HOST"] else two, ival(s, "STUN2_PORT", 3478)
    cur["hold_slow"] = hold_slow(s)
    cur["savemgo"] = dict(SAVEMGO)
    return cur


def dump(obj):
    return json.dumps(obj, separators=(",", ":"))
