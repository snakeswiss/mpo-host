# SPDX-License-Identifier: GPL-2.0-or-later
"""CPU and memory of processes from /proc (Linux), as the manager and the dolls report them."""
import os
import time

CLK = os.sysconf('SC_CLK_TCK')


def cpu_seconds(pid):
    """utime + stime of the process (all its threads), seconds; None if gone."""
    try:
        with open('/proc/%d/stat' % pid) as f:
            rest = f.read().rsplit(')', 1)[1].split()
        return (int(rest[11]) + int(rest[12])) / CLK
    except (OSError, IndexError, ValueError):
        return None


def rss_mb(pid):
    try:
        with open('/proc/%d/status' % pid) as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    return None


def threads(pid):
    try:
        return len(os.listdir('/proc/%d/task' % pid))
    except OSError:
        return None


def affinity(pid):
    try:
        return sorted(os.sched_getaffinity(pid))
    except OSError:
        return None


def nice_of(pid):
    try:
        with open('/proc/%d/stat' % pid) as f:
            return int(f.read().rsplit(')', 1)[1].split()[16])
    except (OSError, IndexError, ValueError):
        return None


class CpuMeter:
    """CPU % of one pid between two samples (100 = one full core)."""

    def __init__(self, pid):
        self.pid = pid
        self.last = (time.monotonic(), cpu_seconds(pid))

    def sample(self):
        now, c = time.monotonic(), cpu_seconds(self.pid)
        t0, c0 = self.last
        self.last = (now, c)
        if c is None or c0 is None or now <= t0:
            return None
        return 100.0 * (c - c0) / (now - t0)


def machine_cpu():
    """(busy, total) jiffies of the whole machine, for the load share."""
    with open('/proc/stat') as f:
        v = [int(x) for x in f.readline().split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v) - idle, sum(v)
