#!/usr/bin/env python3
"""The agent on a server that has run for months: the newest lines of a log over 4 MB are the ones shown (audit M9), and a
`watch` reads what is new, not every event since the installation (audit M11).

  python3 -B tests/hostops/test_long_logs.py"""
import base64
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as T  # noqa: E402

DAY = 86400


def agent(R, *args, req=None):
    p = subprocess.run([sys.executable, "-B", T.AGENT, "--host", "1"] + list(args), input=json.dumps(req) if req is not None else "",
                       capture_output=True, text=True, env=R.env, timeout=120)
    try:
        return [json.loads(x) for x in p.stdout.splitlines()]
    except ValueError:
        return [{"ok": False, "raw": p.stdout[-300:] + p.stderr[-300:]}]


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def watch(R):
    """(lines, ms of processor a line) of ten seconds of `watch`, the agent's start and the systemctl stand-in included."""
    u0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    rows = agent(R, "watch", "0.5", "--for", "10")
    u1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    return rows, 1000 * (u1.ru_utime + u1.ru_stime - u0.ru_utime - u0.ru_stime) / max(1, len(rows))


def main():
    R = T.Root("longlogs_")
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now))
    a = agent(R, "host-add", req={"game": "plus", "disc": "ULUS10290", "account": "TESTHOST", "password": "Test1234"})[0]
    T.check("host-add", a.get("ok"), a)
    log = R.path("var", "log", "mpohost", "bot1", day + ".log")
    n = 60000
    put(log, "".join("%s.000Z I line %06d %s\n" % (at, i, "x" * 60) for i in range(n)))
    T.check("a day's log of %.1f MB" % (os.path.getsize(log) / 1e6), os.path.getsize(log) > 5e6)
    last = "line %06d" % (n - 1)
    r = agent(R, "log", req={"lines": 50})[0]
    T.check("log: the newest lines", len(r["lines"]) == 50 and last in r["lines"][-1], r["lines"][-1:])
    r = agent(R, "logs-get", req={"source": "bot1", "day": day, "from": n - 5, "lines": 100})[0]
    T.check("logs-get: the whole day can be paged to its last line", r["total"] == n and last in r["lines"][-1], (r["total"], r["lines"][-1:]))
    r = agent(R, "support-bundle", req={"days": 1})[0]
    t = tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["data"])))
    name = next(x for x in t.getnames() if x.endswith("logs/bot1/%s.log" % day))
    T.check("the problem report has the newest lines", last in t.extractfile(name).read().decode().splitlines()[-1])

    _, new = watch(R)
    # 60 days of 1000 events, a line cut by a power cut, and a proxy that has run long
    ev = R.path("var", "lib", "mpohost", "bot1", "events")
    for b in range(60, -1, -1):
        d = time.strftime("%Y-%m-%d", time.gmtime(now - b * DAY))
        t0 = int((now - b * DAY) * 1000) - 5000000
        put(os.path.join(ev, d + ".jsonl"), "".join('{"t":%d,"type":"join","a":"P%d","b":"","c":""}\n' % (t0 + i, i) for i in range(1000)))
    with open(os.path.join(ev, day + ".jsonl"), "a") as f:
        f.write('{"t":%d,"type":"jo\n{"t":%d,"type":"start","a":"5730","b":"","c":""}\n' % (int(now * 1000), int(now * 1000)))
    r = agent(R, "events", req={"since": int((now - 3 * DAY) * 1000), "limit": 20000})[0]
    T.check("events since 3 days ago: none lost at a day's change", sum(e["type"] == "join" for e in r["events"]) == 3000,
            sum(e["type"] == "join" for e in r["events"]))
    px = R.path("var", "lib", "mpohost", "bot1", "run", "proxy", "events.jsonl")
    put(px, "".join('{"t": %.3f, "event": "doll_joined", "id": "0x6F000001", "name": "BOT"}\n' % (now - 50000 + i) for i in range(50000)))
    r = agent(R, "events", req={"since": int(now * 1000) - 1500})[0]
    T.check("events since a second ago: only those", r["ok"] and [e["type"] for e in r["events"]] == ["doll_in_room", "start"], r["events"][:5])
    r = agent(R, "events", req={"since": 0, "limit": 5})[0]
    T.check("events since ever: the oldest first, more to come", r["ok"] and r["more"] and r["events"][0]["t"] < (now - 59 * DAY) * 1000, r["events"][:1])
    rows, old = watch(R)
    T.check("watch goes on (%d lines in 10 s)" % len(rows), len(rows) >= 2 and all(x["ok"] for x in rows), rows[:1])
    T.check("a line costs what it cost on a new server: %.0f ms, %.0f ms then" % (old, new), old - new < 60, (old, new))
    R.close()
    return T.done("test_long_logs")


if __name__ == "__main__":
    sys.exit(main())
