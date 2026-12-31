#!/usr/bin/env python3
"""mpohostlib/disk.py: a month and more of logs taken away by age and by size, a small file system really filled (a tmpfs,
as root; those checks are skipped without the right to mount), a clock that jumps, links planted in the services' folders.

  python3 -B tests/hostops/test_disk.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "host"))
ROOT = tempfile.mkdtemp(prefix="disk_")
os.environ["MPOHOST_ROOT"] = ROOT
from mpohostlib import disk as K  # noqa: E402
from mpohostlib import paths as P  # noqa: E402
from mpohostlib.util import day_utc  # noqa: E402

FAILS = []
DAY = 86400
NOW = 1798000000.0                       # 22/12/2026
SOURCES = ["manager"] + ["bot%d" % h for h in range(1, 5)] + ["doll%d" % n for n in range(1, 25)]
SRV = {"DISK_LOW_MB": "0", "DISK_CRITICAL_MB": "0", "LOGS_MAX_MB": "500"}       # the test machine's own disk plays no part


def check(what, cond, detail=""):
    print(("ok    " if cond else "FAIL  ") + what + ("" if cond else "  (%s)" % str(detail)[:600]), flush=True)
    if not cond:
        FAILS.append(what)


def put(path, size=100, t=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write((b"x" * 99 + b"\n") * (size // 100))
    if t:
        os.utime(path, (t, t))
    return path


def log(source, back, size=100, now=NOW):
    return put(os.path.join(P.LOGS, source, day_utc(now - back * DAY) + ".log"), size)


def events(h, back, size=100):
    return put(os.path.join(P.bot_events(h), day_utc(NOW - back * DAY) + ".jsonl"), size)


def wipe():
    for d in (P.STATE, P.LOGS):
        for f in os.listdir(d) if os.path.isdir(d) else []:
            p = os.path.join(d, f)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
        os.makedirs(d, exist_ok=True)


def days(source):
    return sorted(f[:10] for f in os.listdir(os.path.join(P.LOGS, source)))


def months():
    """45 days of a full server, one clean() a day: nothing older than 31 days, nothing younger lost."""
    wipe()
    for back in range(45, -1, -1):
        now = NOW - back * DAY
        for s in SOURCES:
            log(s, 0, now=now)
        events(1, back)
        put(os.path.join(P.LOGS, "crash", "bot1_%02d_crash.txt" % back), t=now)
        r = K.clean(SRV, now, running=())
    cut = day_utc(NOW - 31 * DAY)
    check("45 days, 4 hosts and 24 dolls: every source keeps its last 32 days, today with them",
          all(len(days(s)) == 32 and days(s)[0] == cut and days(s)[-1] == day_utc(NOW) for s in SOURCES), [len(days(s)) for s in SOURCES])
    check("the events and the problem reports too", len(os.listdir(P.bot_events(1))) == 32 and len(os.listdir(os.path.join(P.LOGS, "crash"))) == 32,
          (len(os.listdir(P.bot_events(1))), len(os.listdir(os.path.join(P.LOGS, "crash")))))
    check("the answer: %s" % r, r["level"] == "" and r["removed"] == len(SOURCES) + 2 and r["t"] == int(NOW * 1000), r)


def by_size():
    wipe()
    for back in range(10):
        for s in ("bot1", "doll1"):
            log(s, back, 1 << 20)
    r = K.clean(dict(SRV, LOGS_MAX_MB="8"), NOW, running=())
    check("LOGS_MAX_MB 8 of 20 MB: the oldest days go first", r["logs_mb"] <= 8 and days("bot1")[-1] == day_utc(NOW) and
          len(days("bot1")) == 4 == len(days("doll1")), (r, days("bot1"), days("doll1")))
    r = K.clean(dict(SRV, LOGS_MAX_MB="1"), NOW, running=())
    check("today's are never removed, even over the limit", days("bot1") == days("doll1") == [day_utc(NOW)], (r, days("bot1")))
    f = put(os.path.join(P.LOGS, "build.log"), 9 << 20)
    K.clean(SRV, NOW, running=())
    check("the install's log keeps its last 2 MB, in whole lines", (1 << 20) < os.path.getsize(f) <= (2 << 20) and
          open(f, "rb").readline() == b"x" * 99 + b"\n", os.path.getsize(f))


def clocks():
    wipe()
    for back in range(20):
        log("bot1", back)
    K.clean(SRV, NOW + 400 * DAY, running=())
    check("the clock 400 days ahead: the newest 3 days stay", len(days("bot1")) == 3 and days("bot1")[-1] == day_utc(NOW), days("bot1"))
    log("bot1", -400)
    K.clean(SRV, NOW, running=())
    check("the clock set back: today's log and those written ahead stay", len(days("bot1")) == 4, days("bot1"))


def links():
    """The service user owns the folders: a link there must not lead root's clean elsewhere."""
    wipe()
    out = os.path.join(ROOT, "elsewhere")
    old = [put(os.path.join(out, day_utc(NOW - b * DAY) + ".log")) for b in range(60, 70)]
    rep = [put(os.path.join(out, "r%d.txt" % i), t=NOW - 90 * DAY) for i in range(6)]
    big = put(os.path.join(out, "big.log"), 9 << 20)
    size = os.path.getsize(big)
    os.symlink(out, os.path.join(P.LOGS, "bot1"))
    os.symlink(out, os.path.join(P.LOGS, "crash"))
    os.symlink(big, os.path.join(P.LOGS, "build.log"))
    os.makedirs(P.bot_state(1))
    os.symlink(out, os.path.join(P.bot_state(1), "run.prev"))
    os.makedirs(P.doll_state(2))
    os.symlink(out, P.doll_inst(2))
    K.clean(dict(SRV, DISK_CRITICAL_MB="999999999"), NOW, running=())
    check("nothing removed or cut through a link", all(map(os.path.exists, old + rep)) and os.path.getsize(big) == size,
          ([f for f in old + rep if not os.path.exists(f)], size, os.path.getsize(big)))


def full():
    """A server on a 40 MB file system, filled to the last byte by its own logs."""
    wipe()
    top = os.path.join(ROOT, "var")
    if os.geteuid() != 0 or subprocess.run(["mount", "-t", "tmpfs", "-o", "size=40m", "tmpfs", top], capture_output=True).returncode:
        print("skip  the full disk: no right to mount a tmpfs here")
        return
    try:
        srv = dict(SRV, DISK_LOW_MB="20", DISK_CRITICAL_MB="10")
        os.makedirs(P.STATE)
        os.makedirs(P.LOGS)
        check("an empty disk has no level", K.disk(srv)["level"] == "", K.disk(srv))
        for back in range(10, 0, -1):
            log("bot1", back, 1 << 20)
        put(os.path.join(P.STATE, "bot1", "run.prev", "host1", "decisions.jsonl"), 6 << 20)
        put(os.path.join(P.doll_inst(1), "status.json"), 1000)
        put(os.path.join(P.doll_inst(2), "decisions.jsonl"), 4 << 20)
        check("low", K.disk(srv)["level"] == "low", K.disk(srv))
        today = log("bot1", 0, 5 << 20)
        try:
            put(os.path.join(P.LOGS, "manager", day_utc(NOW) + ".log"), 40 << 20)
            check("the disk is really full", False, K.disk(srv))
        except OSError as e:
            check("the disk is really full: %s" % e.strerror, K.disk(srv)["free_mb"] == 0, K.disk(srv))
        by_hand = K.clean(srv, NOW)
        check("by hand (which dolls run is not known): no doll's folder touched", os.path.exists(P.doll_inst(1)) and os.path.exists(P.doll_inst(2)))
        put(os.path.join(P.STATE, "bot1", "run", "host1", "fill"), max(0, K.disk(srv)["free_mb"] - 5) << 20)
        r = K.clean(srv, NOW, running=(1,))
        check("cleaned: the previous room and the stopped doll's folder gone, the running doll's kept",
              not os.path.exists(os.path.join(P.STATE, "bot1", "run.prev")) and not os.path.exists(P.doll_inst(2)) and
              os.path.exists(os.path.join(P.doll_inst(1), "status.json")), (by_hand, r))
        check("3 days before today stay, today's log is cut to 2 MB", len(days("bot1")) == 4 and os.path.getsize(today) <= 2 << 20,
              (days("bot1"), os.path.getsize(today)))
        check("the services can write again (%d MB free)" % r["free_mb"], put(os.path.join(P.STATE, "bot1", "run", "x"), 1 << 20), r)
    finally:
        subprocess.run(["umount", top])


def main():
    t0 = time.time()
    for d in (P.STATE, P.LOGS):
        os.makedirs(d, exist_ok=True)
    try:
        for t in (months, by_size, clocks, links, full):
            t()
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
    print("test_disk: %s (%.1f s)" % ("PASS" if not FAILS else "%d FAIL" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
