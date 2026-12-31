"""How many members (hosts and dolls, each a game with its brain) this server may run, and whether those that play keep the
game's real time (the project's notes).

The plan: MEMBERS_PER_CORE members a core (4) and MEM_PER_MEMBER_MB of memory each, the smaller of the two. A member costs
12 to 17.5 % of a core of the machine this was measured on; the rest is for map loads, the agent, the services
and a slower rented core. A server whose members cost more than that, measured while they play, gets fewer. The owner may go
over the processors' number (MEMBERS_MAX, the agent's members-max), never over the memory's."""
import collections
import math
import os

from . import paths as P
from .util import read_json, read_text

PER_CORE = 4.0          # members a core, unless MEMBERS_PER_CORE says otherwise
SHARE = 72.0            # percent of a core the members may take together: 4 of them at 18 %
SLOW = 0.97             # below it (game clock against real clock) players feel it
GOOD = 0.98             # from here on it is over
WINDOW = 70.0           # seconds looked at
WORST = 10.0            # of them the slowest left out: a map load stands still for some seconds on any server


def fval(env, key, default):
    try:
        return float(str(env.get(key, "")).strip().replace(",", "."))
    except ValueError:
        return default


def capacity_file():
    return os.path.join(P.STATE, "capacity.json")


def mem_total_mb():
    for line in (read_text("/proc/meminfo", "") or "").splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) // 1024
    return 0


def budget(srv, members=0, cores=None, mem_mb=None, measured=None):
    """{cores, per_core, member_pct (measured on this server while playing, None before), cpu_max, mem_max, plan (the smaller
    one), owner (his own number, 0: none), members_max (what counts), members (running now)}."""
    cores = cores or os.cpu_count() or 1
    mem_mb = mem_total_mb() if mem_mb is None else mem_mb
    pct = measured if measured is not None else (read_json(capacity_file(), {}) or {}).get("member_pct")
    per = max(0.5, fval(srv, "MEMBERS_PER_CORE", PER_CORE))
    if pct and pct > 0:
        per = min(per, SHARE / pct)
    cpu_max = max(2, int(cores * per + 1e-6))           # a host and one doll always
    mem_max = max(0, int((mem_mb - fval(srv, "MEM_RESERVE_MB", 400)) // max(1.0, fval(srv, "MEM_PER_MEMBER_MB", 215)))) if mem_mb else cpu_max
    plan = min(cpu_max, mem_max)
    owner = max(0, int(fval(srv, "MEMBERS_MAX", 0)))
    return {"cores": cores, "per_core": round(per, 2), "member_pct": pct, "cpu_max": cpu_max, "mem_max": mem_max, "plan": plan,
            "owner": owner, "members_max": min(owner, mem_max) if owner else plan, "members": members}


def full_why(b):
    """Why no more dolls start, for the logs."""
    if b["owner"]:
        return "the server runs %d members, the owner's limit is %d" % (b["members"], b["members_max"])
    return "the server runs %d members, it may run %d (%s)" % (b["members"], b["members_max"], "its memory: %d" % b["mem_max"]
           if b["mem_max"] < b["cpu_max"] else "%d cores, %.2g members a core" % (b["cores"], b["per_core"]))


class Pace:
    """The members' game clock against the real clock and what a second of the game costs, from each member's status.json (written
    once a second: `emu_us`, the file's time) and its processes' processor time."""

    def __init__(self):
        self.seen = {}          # name -> deque of (real s, game s, processor s)
        self.cost = [0.0, 0.0]  # processor seconds and game seconds of all members' play since the last note()

    def add(self, name, real_s, game_s, cpu_s, playing=True):
        """One look at a member; the same file twice counts once. A restart, a set clock or a pause begins anew."""
        d = self.seen.setdefault(name, collections.deque())
        if not playing:
            d.clear()
            return
        if d:
            dt, dg, dc = real_s - d[-1][0], game_s - d[-1][1], cpu_s - d[-1][2]
            if dt == 0:
                return
            if dt < 0 or dt > 15 or dg < 0 or dc < 0:
                d.clear()
            else:
                self.cost[0] += dc
                self.cost[1] += dg
        d.append((real_s, game_s, cpu_s))
        while d and real_s - d[0][0] > WINDOW:
            d.popleft()

    def drop(self, keep):
        for name in [n for n in self.seen if n not in keep]:
            del self.seen[name]

    def ratio(self, name):
        """The member's speed over the window without its slowest WORST seconds; None with less than 50 s seen."""
        d = self.seen.get(name) or ()
        if len(d) < 3 or d[-1][0] - d[0][0] < 50:
            return None
        steps = sorted((b[1] - a[1], b[0] - a[0]) for a, b in zip(d, list(d)[1:]))
        steps.sort(key=lambda s: s[0] / s[1])
        left = WORST
        while len(steps) > 1 and steps[0][1] <= left:
            left -= steps.pop(0)[1]
        return round(sum(g for g, _ in steps) / sum(r for _, r in steps), 3)

    def note(self, need_s=600.0):
        """The cost of a member in percent of a core once need_s game seconds are together, else None; begins anew."""
        c, g = self.cost
        if g < need_s:
            return None
        self.cost = [0.0, 0.0]
        return round(100.0 * c / g, 1)


def take_out(members, ratio, dolls):
    """How many dolls to take out so that the rest keep real time: the share that is missing, one at least."""
    return max(0, min(dolls, max(1, math.ceil(members * (1.0 - ratio) - 1e-6))))
