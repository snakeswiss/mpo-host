"""The daily logs: /var/log/mpohost/<source>/<YYYY-MM-DD>.log (source: bot<N>, doll<n>, manager), one line a message:
`<UTC time> <level> <text>`, level I (info), W (warning), E (error); kept 31 days. Every line is masked first."""
import glob
import os
import time

from . import own
from . import paths as P
from .mask import redact


DAY_MAX = int(float(os.environ.get("MPOHOST_LOG_DAY_MB") or 20) * (1 << 20))        # one source's log of a day, at most


def stamp(t=None):
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


def write(source, text, level="I", sec=None, t=None):
    d = P.log_dir(source)
    try:
        line = "%s %s %s\n" % (stamp(t), level if level in ("I", "W", "E") else "I",
                               redact(text.replace("\n", " ").rstrip(), sec))
        path = os.path.join(d, time.strftime("%Y-%m-%d", time.gmtime(t)) + ".log")
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if size < DAY_MAX <= size + len(line) + 200:
            # one source's day is full (a fault that repeats itself): said once, the rest of the day is not kept
            line = "%s W this day's log is full (%d MB): nothing more is written until tomorrow%s\n" % (
                stamp(t), DAY_MAX >> 20, " " * (DAY_MAX - size))
        return line if own.append(path, line, most=DAY_MAX) else None
    except OSError:
        return None


def prune(source, keep_days=P.KEEP_DAYS):
    cut = time.strftime("%Y-%m-%d", time.gmtime(time.time() - keep_days * 86400))
    for f in glob.glob(os.path.join(P.log_dir(source), "*.log")):
        if os.path.basename(f)[:10] < cut:
            try:
                os.unlink(f)
            except OSError:
                pass


def days(source):
    return sorted(os.path.basename(f)[:10] for f in glob.glob(os.path.join(P.log_dir(source), "*.log")))


def sources():
    try:
        return sorted(d for d in os.listdir(P.LOGS) if os.path.isdir(os.path.join(P.LOGS, d)) and d != "crash")
    except OSError:
        return []


def parse_ms(line):
    """The time of a log line in ms since 1970 (0 when the line has none)."""
    try:
        t = time.strptime(line[:19], "%Y-%m-%dT%H:%M:%S")
        import calendar
        return calendar.timegm(t) * 1000 + int(line[20:23])
    except (ValueError, IndexError):
        return 0
