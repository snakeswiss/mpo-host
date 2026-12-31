"""The disk of a server that runs for months: what the hosts leave behind is taken away, and a disk that fills is said before
it is full. mpodoll-manager, which always runs, calls clean() at its start and every EVERY_S; mpolog --prune does by hand.
  - daily logs, events and problem reports older than KEEP_DAYS (31) go; the install's own logs keep their last 2 MB;
  - all daily files together stay under LOGS_MAX_MB (500): the oldest days go first, never today's;
  - `level`: "" / "low" (free space under DISK_LOW_MB, 2000) / "critical" (under DISK_CRITICAL_MB, 400, or the file
    system has nearly no file entries left);
  - critical: 3 days of logs, no previous room's folder, no folder of a doll that is not running (it is made again at
    each start), today's logs cut to their last 2 MB.
By age, the newest KEEP_NEWEST days that a source has always stay: a clock that jumps ahead by a year must not take every
log with it. The folders belong to the service user and root cleans them: nothing is removed or cut through a link."""
import glob
import os
import shutil
import time

from . import config as C
from . import paths as P
from .util import day_utc

EVERY_S = 600
KEEP_NEWEST = 3
CRITICAL_DAYS = 3
TAIL_FROM, TAIL_KEEP = 4 << 20, 2 << 20
INODES_CRITICAL = 1000


def _real(path, top):
    """Whether path, with every folder above it, is really inside top (no link on the way out of it)."""
    t = os.path.realpath(top)
    d = os.path.realpath(os.path.dirname(path))
    return d == os.path.join(t, os.path.relpath(os.path.dirname(path), top)) or (d == t and os.path.dirname(path) == top)


def _drop(path, top):
    """A file, a link itself, or a folder of top removed; 1 when it is gone."""
    if not _real(path, top):
        return 0
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.unlink(path)
    except OSError:
        pass
    return 0 if os.path.lexists(path) else 1


def _stat(path):
    """(size, time) of a file, (0, None) when it is gone meanwhile."""
    try:
        s = os.lstat(path)
        return s.st_size, s.st_mtime
    except OSError:
        return 0, None


def disk(srv=None):
    """{free_mb, total_mb, level}: the file system the services write on, the worse of /var/lib and /var/log. Free as a
    plain user has it (the part kept for root is not free for the hosts)."""
    srv = srv or C.server()
    out, files = None, None
    for d in (P.STATE, P.LOGS):
        try:
            u, v = shutil.disk_usage(d), os.statvfs(d)
        except OSError:
            continue
        if out is None or u.free < out[0]:
            out = (u.free, u.total)
        if v.f_files:                                   # 0: a file system that makes its entries as it goes (btrfs)
            files = v.f_favail if files is None else min(files, v.f_favail)
    if out is None:
        return {"free_mb": -1, "total_mb": -1, "level": ""}
    free = out[0] >> 20
    level = "critical" if free < C.ival(srv, "DISK_CRITICAL_MB", 400) or (files is not None and files < INODES_CRITICAL) else \
        "low" if free < C.ival(srv, "DISK_LOW_MB", 2000) else ""
    return {"free_mb": free, "total_mb": out[1] >> 20, "level": level}


def day_files():
    """[(day, path, top)] of every daily file, the logs and the events of all hosts, oldest first."""
    fs = [(f, P.LOGS) for f in glob.glob(os.path.join(P.LOGS, "*", "????-??-??.log"))]
    fs += [(f, P.STATE) for f in glob.glob(os.path.join(P.STATE, "bot*", "events", "????-??-??.jsonl"))]
    return sorted((os.path.basename(f)[:10], f, top) for f, top in fs)


def keep_tail(path, top):
    """A log over TAIL_FROM bytes keeps its last TAIL_KEEP, cut in place: this needs no free space."""
    if _stat(path)[0] <= TAIL_FROM or not _real(path, top):
        return 0
    try:
        with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), "r+b") as f:
            f.seek(-TAIL_KEEP, os.SEEK_END)
            tail = f.read(TAIL_KEEP)
            tail = tail[tail.find(b"\n") + 1:]          # whole lines only
            f.seek(0)
            f.write(tail)
            f.truncate()
    except OSError:
        return 0
    return 1


def _older(now, days):
    """Daily files and problem reports older than `days`, the newest KEEP_NEWEST days of each source left."""
    cut, n, by = day_utc(now - days * 86400), 0, {}
    for day, f, top in day_files():
        by.setdefault(os.path.dirname(f), []).append((day, f, top))
    for fs in by.values():
        for day, f, top in fs[:-KEEP_NEWEST]:
            if day < cut:
                n += _drop(f, top)
    reports = sorted((t, f) for f in glob.glob(os.path.join(P.LOGS, "crash", "*.txt")) for t in (_stat(f)[1],) if t)
    for t, f in reports[:-KEEP_NEWEST]:
        if t < now - days * 86400:
            n += _drop(f, P.LOGS)
    return n


def clean(srv=None, now=None, running=None):
    """One round. running: the numbers of the dolls whose service runs; None: not known, then no doll's folder is touched.
    Returns disk() after it, with `logs_mb` (the daily files), `removed` and `t` (ms)."""
    srv = srv or C.server()
    now = time.time() if now is None else now
    today = day_utc(now)
    removed = _older(now, P.KEEP_DAYS)
    for f in glob.glob(os.path.join(P.LOGS, "*.log")):          # install's: build.log, nav_extract.log ...
        keep_tail(f, P.LOGS)
    most = C.ival(srv, "LOGS_MAX_MB", 500) << 20
    files = day_files()
    total = sum(_stat(f)[0] for _, f, _ in files)
    for day, f, top in files:
        if total <= most:
            break
        if day == today:
            continue
        size = _stat(f)[0]
        if _drop(f, top):
            total -= size
            removed += 1
    d = disk(srv)
    if d["level"] == "critical":
        removed += _older(now, CRITICAL_DAYS)
        for f in glob.glob(os.path.join(P.STATE, "bot*", "run.prev")):
            removed += _drop(f, P.STATE)
        for n in range(1, P.MAX_HOSTS * P.SLOTS + 1):
            if running is not None and n not in running and os.path.isdir(P.doll_inst(n)):
                removed += _drop(P.doll_inst(n), P.STATE)
        for day, f, top in day_files():
            keep_tail(f, top)
        d = disk(srv)
    return dict(d, logs_mb=round(sum(_stat(f)[0] for _, f, _ in day_files()) / 2 ** 20, 1), removed=removed, t=int(now * 1000))
