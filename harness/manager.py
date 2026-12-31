# SPDX-License-Identifier: GPL-2.0-or-later
"""Manager: the room's host instance and N doll instances on one machine, within a CPU budget.

  python3 -m harness.manager run CONFIG.json [--for SECONDS]   foreground; SIGTERM / SIGINT = clean stop
  python3 -m harness.manager stop [--run-root DIR]              asks a running manager to stop
  python3 -m harness.manager status [--run-root DIR]

Modelled on MGO1 Host's mgo1doll-manager (MGO1 PC the project's notes): every member is a doll
runtime process (harness.doll) owning one headless instance; the host first, then the dolls one
start every `start_gap_s` (a boot costs a core); a member that exits is started again after a
backoff; nothing is started while the measured CPU of the running members plus the new one's
estimate would pass the budget. Every `sample_s` it measures each instance and runtime (CPU %
of one core, RSS) from /proc and writes RUN_ROOT/manager/status.json and metrics.csv. When the
total stays over the budget for `over_budget_s`, the last doll is stopped (the host never waits
for CPU its dolls take), and started again later when there is room.

CONFIG (JSON): {"run_root", "binary", "boot", "cpu", "graphics", "net_ini",
  "budget": {"cores": 2, "cpu_pct": 170, "mem_mb": 5000, "doll_cpu_estimate": 45, "doll_mem_estimate_mb": 250},
  "host": {"cpus": [0], "nice": 15, "brain": "idle"},
  "dolls": {"count": 2, "cpus": [1], "nice": 15, "brain": "fakegame"},
  "members": [optional explicit list of {"name","number","role","brain","cpus","nice","fixture","env"}],
  "pace": 1.0, "start_gap_s": 20, "sample_s": 2, "over_budget_s": 30, "cooldown_s": 60, "relearn_s": 600}
After a park, no doll starts for cooldown_s, and the number of dolls is capped to what kept real time
until relearn_s seconds pass without lag.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

from . import procstat

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
BACKOFF = (5, 10, 30, 60, 120)


def utc():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


class Member:
    def __init__(self, spec, mgr):
        self.spec = spec
        self.mgr = mgr
        self.name = spec['name']
        self.proc = None
        self.starts = []
        self.next_start = 0.0
        self.parked = False          # stopped by the budget rule
        self.cpu_rt = None
        self.cpu_inst = None
        self.inst_pid = None
        self.last = {}

    @property
    def run_dir(self):
        return os.path.join(self.spec['run_root'], self.name)

    def start(self):
        os.makedirs(self.run_dir, exist_ok=True)
        path = os.path.join(self.run_dir, 'spec.json')
        with open(path, 'w') as f:
            json.dump(self.spec, f, indent=1)
        log = open(os.path.join(self.run_dir, 'runtime.out'), 'ab', buffering=0)
        self.proc = subprocess.Popen([sys.executable, '-B', '-m', 'harness.doll', '--spec', path], cwd=REPO,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        self.starts.append(time.monotonic())
        self.cpu_rt = procstat.CpuMeter(self.proc.pid)
        self.cpu_inst = None
        self.inst_pid = None
        self.mgr.log('%s started (runtime pid %d, MPO_INSTANCE=%d, cpus %s, nice %d)' % (
            self.name, self.proc.pid, self.spec['number'], self.spec.get('cpus') or 'any', self.spec.get('nice', 0)))

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def status(self):
        try:
            with open(os.path.join(self.run_dir, 'status.json')) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def sample(self):
        st = self.status()
        pid = st.get('pid')
        if pid and pid != self.inst_pid:
            self.inst_pid = pid
            self.cpu_inst = procstat.CpuMeter(pid)
        c_rt = self.cpu_rt.sample() if self.cpu_rt and self.alive() else None
        c_in = self.cpu_inst.sample() if self.cpu_inst and self.inst_pid else None
        self.last = dict(name=self.name, role=self.spec.get('role'), state=st.get('state', 'down' if not self.alive() else '?'),
                         runtime_pid=self.proc.pid if self.alive() else None, instance_pid=self.inst_pid,
                         instance_cpu_pct=round(c_in, 1) if c_in is not None else None,
                         runtime_cpu_pct=round(c_rt, 1) if c_rt is not None else None,
                         instance_rss_mb=round(procstat.rss_mb(self.inst_pid) or 0, 1) if self.inst_pid else None,
                         runtime_rss_mb=round(procstat.rss_mb(self.proc.pid) or 0, 1) if self.alive() else None,
                         instance_threads=procstat.threads(self.inst_pid) if self.inst_pid else None,
                         affinity=procstat.affinity(self.inst_pid) if self.inst_pid else None,
                         nice=procstat.nice_of(self.inst_pid) if self.inst_pid else None,
                         speed=st.get('speed'), slices=st.get('slices'), behind_s=st.get('behind_s'),
                         restarts_inside=st.get('restarts'), starts=len(self.starts), parked=self.parked,
                         brain=st.get('brain'))
        return self.last

    def stop(self, grace=10.0):
        if not self.alive():
            return None
        self.proc.send_signal(signal.SIGTERM)
        try:
            return self.proc.wait(grace)
        except subprocess.TimeoutExpired:
            self.mgr.log('%s: runtime did not stop in %.0f s, killing it (its instance dies with it)' % (self.name, grace))
            self.proc.kill()
            return self.proc.wait(5)


class Manager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.root = cfg.get('run_root', '/opt/mpohost/dev/harness/run')
        self.dir = os.path.join(self.root, 'manager')
        os.makedirs(self.dir, exist_ok=True)
        self.logf = open(os.path.join(self.dir, 'manager.log'), 'a', buffering=1)
        self.metrics = open(os.path.join(self.dir, 'metrics.csv'), 'a', buffering=1)
        if self.metrics.tell() == 0:
            self.metrics.write('time,name,role,state,instance_cpu_pct,runtime_cpu_pct,instance_rss_mb,runtime_rss_mb,'
                               'speed,slices,behind_s,machine_cpu_pct\n')
        self.stop_req = False
        self.members = [Member(s, self) for s in self.member_specs()]
        self.over_since = None
        self.last_start = 0.0
        self.cooldown_until = 0.0     # no start before this (set when a doll is parked)
        self.max_dolls = None         # learned capacity: dolls running when one had to be parked
        self.calm_since = time.monotonic()
        self.mcpu = procstat.machine_cpu()

    def log(self, msg):
        line = '%s manager %s' % (utc(), msg)
        self.logf.write(line + '\n')
        print(line, flush=True)

    def member_specs(self):
        c = self.cfg
        common = dict(run_root=self.root, binary=c.get('binary'), boot=c['boot'], cpu=c.get('cpu', 'recomp'),
                      graphics=c.get('graphics', 'null'), net_ini=c.get('net_ini', ''), pace=c.get('pace', 1.0),
                      slice_us=c.get('slice_us', 50050), feed=c.get('feed', 'ws'))
        common = {k: v for k, v in common.items() if v is not None}
        if c.get('members'):
            out = []
            for m in c['members']:
                s = dict(common)
                s.update(m)
                out.append(s)
            return out
        h, d = c.get('host', {}), c.get('dolls', {})
        out = [dict(common, name='host', number=1, role='host', brain=h.get('brain', 'idle'), cpus=h.get('cpus', []),
                    nice=h.get('nice', 15), runtime_nice=h.get('nice', 15), fixture=h.get('fixture', ''),
                    env=h.get('env', {}))]
        for i in range(d.get('count', 0)):
            out.append(dict(common, name='doll%d' % (i + 1), number=i + 2, role='doll', brain=d.get('brain', 'idle'),
                            cpus=d.get('cpus', []), nice=d.get('nice', 15), runtime_nice=d.get('nice', 15),
                            fixture=d.get('fixture', ''), env=d.get('env', {})))
        return out

    # ---- budget
    def budget(self):
        b = self.cfg.get('budget', {})
        cores = b.get('cores', os.cpu_count())
        return dict(cpu_pct=b.get('cpu_pct', 85 * cores), mem_mb=b.get('mem_mb', 5000),
                    doll_cpu=b.get('doll_cpu_estimate', 50), doll_mem=b.get('doll_mem_estimate_mb', 250))

    def totals(self):
        cpu = sum((m.last.get('instance_cpu_pct') or 0) + (m.last.get('runtime_cpu_pct') or 0)
                  for m in self.members if m.alive())
        mem = sum((m.last.get('instance_rss_mb') or 0) + (m.last.get('runtime_rss_mb') or 0)
                  for m in self.members if m.alive())
        return cpu, mem

    def estimate(self, m):
        """CPU / memory a member will take: the mean of running members of its role, else the config's guess."""
        same = [x for x in self.members if x.alive() and x.spec.get('role') == m.spec.get('role')
                and x.last.get('instance_cpu_pct') is not None]
        b = self.budget()
        if same:
            cpu = sum((x.last['instance_cpu_pct'] or 0) + (x.last.get('runtime_cpu_pct') or 0) for x in same) / len(same)
            mem = sum((x.last.get('instance_rss_mb') or 0) + (x.last.get('runtime_rss_mb') or 0) for x in same) / len(same)
            return max(cpu, 5.0), max(mem, 50.0)
        return b['doll_cpu'], b['doll_mem']

    # ---- loop
    def run(self, seconds=0.0):
        signal.signal(signal.SIGTERM, lambda *a: setattr(self, 'stop_req', True))
        signal.signal(signal.SIGINT, lambda *a: setattr(self, 'stop_req', True))
        with open(os.path.join(self.dir, 'manager.pid'), 'w') as f:
            f.write(str(os.getpid()))
        self.log('start: %d members, budget %s, machine %d cores' % (len(self.members), self.budget(), os.cpu_count()))
        t_end = time.monotonic() + seconds if seconds else None
        gap = self.cfg.get('start_gap_s', 20)
        sample_s = self.cfg.get('sample_s', 2)
        next_sample = 0.0
        while not self.stop_req:
            now = time.monotonic()
            if t_end and now > t_end:
                self.log('run time over (%.0f s)' % seconds)
                break
            if now >= next_sample:
                next_sample = now + sample_s
                self.sample_all()
            # exits and restarts
            for m in self.members:
                if m.proc is not None and not m.alive():
                    code = m.proc.returncode
                    m.proc = None
                    if m.parked:
                        continue
                    k = len([t for t in m.starts if now - t < 600])
                    wait = BACKOFF[min(k - 1, len(BACKOFF) - 1)] if code != 0 else 2
                    m.next_start = now + wait
                    self.log('%s: runtime exited with code %s; start again in %d s' % (m.name, code, wait))
            # one start per gap, host first, within the budget
            if now - self.last_start >= gap or not any(x.alive() for x in self.members):
                running_dolls = len([x for x in self.members if x.alive() and x.spec.get('role') != 'host'])
                for m in self.members:
                    if m.alive() or now < m.next_start:
                        continue
                    if m.spec.get('role') != 'host':
                        if now < self.cooldown_until or self.over_since is not None:
                            continue
                        if self.max_dolls is not None and running_dolls >= self.max_dolls:
                            if not getattr(m, '_capped', False):
                                self.log('%s: held: %d dolls is what this machine kept in real time' % (m.name, self.max_dolls))
                                m._capped = True
                            continue
                    m._capped = False
                    cpu, mem = self.totals()
                    ec, em = self.estimate(m)
                    b = self.budget()
                    if m.spec.get('role') != 'host' and (cpu + ec > b['cpu_pct'] or mem + em > b['mem_mb']):
                        if not getattr(m, '_held', False):
                            self.log('%s: held: CPU %.0f%% + %.0f%% or memory %.0f + %.0f MB over the budget (%d%%, %d MB)'
                                     % (m.name, cpu, ec, mem, em, b['cpu_pct'], b['mem_mb']))
                            m._held = True
                        continue
                    m._held = False
                    m.parked = False
                    m.start()
                    self.last_start = now
                    break
            time.sleep(0.25)
        self.stop_all()
        return 0

    def sample_all(self):
        rows = [m.sample() for m in self.members]
        busy, total = procstat.machine_cpu()
        b0, t0 = self.mcpu
        self.mcpu = (busy, total)
        machine = 100.0 * os.cpu_count() * (busy - b0) / (total - t0) if total > t0 else None
        cpu, mem = self.totals()
        b = self.budget()
        stamp = utc()
        for r in rows:
            self.metrics.write('%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' % (
                stamp, r['name'], r['role'], r['state'], r['instance_cpu_pct'], r['runtime_cpu_pct'],
                r['instance_rss_mb'], r['runtime_rss_mb'], r['speed'], r['slices'], r['behind_s'],
                round(machine, 1) if machine is not None else ''))
        st = dict(time=stamp, members=rows, total_cpu_pct=round(cpu, 1), total_mem_mb=round(mem, 1),
                  machine_cpu_pct=round(machine, 1) if machine is not None else None, budget=b,
                  load=os.getloadavg())
        tmp = os.path.join(self.dir, 'status.json.tmp')
        with open(tmp, 'w') as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, os.path.join(self.dir, 'status.json'))
        # Over the budget for long, or members that cannot keep real time (a doll lags when the
        # cores it may use are full, whatever the total): park the last running doll.
        lagging = [r['name'] for r in rows if r['state'] == 'lagging']
        if cpu > b['cpu_pct'] or lagging:
            if self.over_since is None:
                self.over_since = time.monotonic()
                self.log('over capacity: CPU %.0f%% (budget %d%%), lagging: %s' % (cpu, b['cpu_pct'], ', '.join(lagging) or 'none'))
            elif time.monotonic() - self.over_since > self.cfg.get('over_budget_s', 30):
                dolls = [m for m in self.members if m.alive() and m.spec.get('role') != 'host']
                if dolls:
                    m = dolls[-1]
                    self.max_dolls = len(dolls) - 1
                    self.cooldown_until = time.monotonic() + self.cfg.get('cooldown_s', 60)
                    self.log('%s: parked (over capacity for %d s: CPU %.0f%%, lagging %s)'
                             % (m.name, self.cfg.get('over_budget_s', 30), cpu, ', '.join(lagging) or 'none'))
                    m.parked = True
                    m.stop()
                    m.proc = None
                self.over_since = time.monotonic()
        else:
            if self.over_since is not None:
                self.log('back within capacity: CPU %.0f%%, no member lagging' % cpu)
                self.calm_since = time.monotonic()
            self.over_since = None
            if self.max_dolls is not None and time.monotonic() - self.calm_since > self.cfg.get('relearn_s', 600):
                self.log('capacity limit of %d dolls lifted after %d s without lag' % (self.max_dolls, self.cfg.get('relearn_s', 600)))
                self.max_dolls = None

    def stop_all(self):
        self.log('stopping: dolls first, then the host')
        for m in reversed(self.members):
            if m.alive():
                code = m.stop()
                self.log('%s stopped (runtime exit %s)' % (m.name, code))
        left = []
        for m in self.members:
            if m.inst_pid and procstat.cpu_seconds(m.inst_pid) is not None:
                left.append(m.inst_pid)
        if left:
            self.log('instances still alive after stop: %s, killing' % left)
            for pid in left:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        self.log('stopped: no instance left' if not left else 'stopped (killed %d leftovers)' % len(left))
        try:
            os.remove(os.path.join(self.dir, 'manager.pid'))
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog='harness.manager')
    ap.add_argument('cmd', choices=['run', 'stop', 'status'])
    ap.add_argument('config', nargs='?')
    ap.add_argument('--for', dest='seconds', type=float, default=0.0)
    ap.add_argument('--run-root', default='/opt/mpohost/dev/harness/run')
    a = ap.parse_args(argv)
    if a.cmd == 'run':
        cfg = json.load(open(a.config))
        return Manager(cfg).run(a.seconds)
    root = a.run_root
    if a.config:
        root = json.load(open(a.config)).get('run_root', root)
    d = os.path.join(root, 'manager')
    if a.cmd == 'stop':
        try:
            pid = int(open(os.path.join(d, 'manager.pid')).read())
        except OSError:
            print('no manager running under', root)
            return 1
        os.kill(pid, signal.SIGTERM)
        for _ in range(120):
            try:
                os.kill(pid, 0)
            except OSError:
                print('manager stopped')
                return 0
            time.sleep(0.5)
        print('manager still running after 60 s')
        return 1
    try:
        print(open(os.path.join(d, 'status.json')).read())
    except OSError:
        print('no status under', d)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
