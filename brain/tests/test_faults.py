# SPDX-License-Identifier: GPL-2.0-or-later
"""Local faults never restart the game (the audit of 21/12: a full disk or an order file of another user ended the host's
room): a log or status that cannot be written, an order that cannot be read or understood, a dead navigation server."""
import errno
import json
import os
import random
import stat
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))

from brain import mpo_brain as MB              # noqa: E402
from brain import nav as N                     # noqa: E402
from harness import doll as D                  # noqa: E402
from harness import linelog as LL              # noqa: E402
import test_play as T                          # noqa: E402


def test_a_full_disk_is_told_once_and_the_log_comes_back(tmp_path):
    said, clock = [], [0.0]
    log = LL.LineLog('/dev/full', tell=said.append, clock=lambda: clock[0])      # every write: ENOSPC
    assert not log.write('a') and not log.write('b') and log.lost_all == 2
    assert len(said) == 1 and 'No space left' in said[0]
    log.path = str(tmp_path / 'x' / 'l.jsonl')                                   # room again
    log.close()
    assert log.write('d') and len(said) == 2 and '2 lines lost' in said[1]
    assert open(log.path).read() == 'd\n'


def test_a_folder_that_cannot_be_written_is_not_hammered(tmp_path):
    (tmp_path / 'file').write_text('')
    clock, tries = [0.0], []
    log = LL.LineLog(str(tmp_path / 'file' / 'l'), clock=lambda: clock[0])        # a file where a folder is needed
    real = log._open
    log._open = lambda: (tries.append(1), real())
    for _ in range(50):
        assert not log.write('a')
    clock[0] = 6.0
    log.write('a')
    assert len(tries) == 2 and log.lost_all == 51


def test_a_line_cut_by_a_full_disk_does_not_spoil_the_next(tmp_path, monkeypatch):
    log = LL.LineLog(str(tmp_path / 'l'))
    real = os.write
    monkeypatch.setattr(LL.os, 'write', lambda fd, d: real(fd, d[:3]))
    assert not log.write('{"a":1}')
    monkeypatch.setattr(LL.os, 'write', real)
    assert log.write('{"b":2}')
    assert open(log.path).read() == '{"a\n{"b":2}\n'


def test_the_log_is_turned_over(tmp_path):
    log = LL.LineLog(str(tmp_path / 'l'), max_bytes=100, keep=2)
    for i in range(40):
        assert log.write('line %04d' % i)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ['l', 'l.1', 'l.2'] and all(p.stat().st_size <= 100 for p in tmp_path.iterdir())
    assert open(tmp_path / 'l').read().endswith('line 0039\n')


class FakeBrain:
    ranges = ()

    def __init__(self):
        self.got = []

    def on_command(self, ctx, line):
        self.got.append(line)
        if line == 'level x':
            int('x')

    def status(self):
        return {}


def doll(tmp_path):
    spec = types.SimpleNamespace(run_dir=str(tmp_path), name='d', number=1, debugger_port=1,
                                 prepare=lambda: os.makedirs(str(tmp_path / 'logs'), exist_ok=True))
    d = D.Doll(spec, FakeBrain())
    said = []
    d._print = said.append
    return d, said


def poll(d):
    d.last_cmd_t = -1e9
    d.poll_commands()


def test_an_order_file_of_another_user(tmp_path, monkeypatch):
    d, said = doll(tmp_path)
    p = tmp_path / 'command'
    p.write_text('leave\n')
    real = open

    def denied(path, mode='r', *a, **k):
        if str(path) == str(p) and '+' in mode:
            raise PermissionError(errno.EACCES, 'Permission denied', str(path))
        return real(path, mode, *a, **k)
    monkeypatch.setattr('builtins.open', denied)
    for _ in range(3):
        poll(d)
    assert len([s for s in said if 'order not readable' in s]) == 1 and d.brain.got == []
    monkeypatch.undo()
    poll(d)
    assert d.brain.got == ['leave'] and d.cmd_error is None


@pytest.mark.skipif(os.geteuid() != 0, reason='needs root to give the file away')
def test_an_order_file_of_another_user_for_real(tmp_path):
    # the runtime as another user, the file root's (0644), as on an install: a child drops its rights and polls
    d, said = doll(tmp_path)
    (tmp_path / 'command').write_text('leave\n')
    os.chmod(tmp_path / 'command', stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    fd = os.open(tmp_path, os.O_RDONLY)
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.fchdir(fd)
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
            d.cmd_path = 'command'                 # from the open folder: its parents need not be reachable
            poll(d)
            poll(d)
            os.write(w, json.dumps([said, d.brain.got]).encode())
        finally:
            os._exit(0)
    os.close(w)
    data = b''
    while chunk := os.read(r, 65536):
        data += chunk
    os.waitpid(pid, 0)
    os.close(r)
    os.close(fd)
    said, got = json.loads(data)
    assert len([s for s in said if 'order not readable' in s]) == 1 and got == [], said


def test_an_order_nobody_understands(tmp_path):
    d, said = doll(tmp_path)
    d.pacer = types.SimpleNamespace(speed=1.0)
    (tmp_path / 'command').write_bytes(b'pace\npace fast\nlevel x\n\xff\xfe\nleave\n')
    poll(d)
    assert len([s for s in said if 'order not understood' in s]) == 3 and d.brain.got[-1] == 'leave'
    (tmp_path / 'command').write_text('restart\n')
    with pytest.raises(D.RestartRequest):
        poll(d)


def test_logs_and_status_on_a_full_disk(tmp_path, monkeypatch):
    d, said = doll(tmp_path)
    d.logf.path = '/dev/full'
    real = open

    def full(path, mode='r', *a, **k):
        if str(path).endswith('status.json.tmp'):
            raise OSError(errno.ENOSPC, 'No space left on device')
        return real(path, mode, *a, **k)
    monkeypatch.setattr('builtins.open', full)
    for _ in range(4):
        d.log('hello')
        d.write_status(force=True)
    assert len([s for s in said if 'status not written' in s]) == 1 and d.logf.lost_all >= 4
    monkeypatch.undo()
    d.write_status(force=True)
    assert json.load(open(tmp_path / 'status.json'))['log_lines_lost'] >= 4
    monkeypatch.setattr('builtins.print', lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, 'full')))
    D.Doll._print('x')                             # standard output on a full disk


def brain():
    return MB.MpoBrain(level=5, seed=1), T.Ctx()


def failing(e):
    def f(*a):
        raise e
    return f


def test_only_the_games_connection_reaches_the_runtime():
    b, ctx = brain()
    for e in (OSError(errno.ENOSPC, 'full'), PermissionError(errno.EACCES, 'no'), FileNotFoundError(errno.ENOENT, 'no'),
              N.NavError('gone'), KeyError('x')):
        b._on_tick = failing(e)
        b.on_tick(ctx, {})                         # stays in the brain
    assert b.errors == 5
    for e in (ConnectionResetError(errno.ECONNRESET, 'x'), TimeoutError('x'), OSError(errno.EBADF, 'x')):
        b._on_tick = failing(e)
        with pytest.raises(OSError):
            b.on_tick(ctx, {})


def test_the_same_brain_error_is_told_once_then_counted_by_the_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(MB.time, 'monotonic', lambda: now[0])
    b, ctx = brain()

    def f(ctx, mem):                               # (a new error each time: one object raised again and again grows its trail)
        raise KeyError('x')
    g = failing(ValueError('y'))
    for i in range(250):                           # 12.5 s of a fault in every tick
        b._on_tick = f
        b.on_tick(ctx, {})
        now[0] += 0.05
    b._on_tick = g
    b.on_tick(ctx, {})
    told = [m for m in ctx.logs if 'brain error' in m]
    assert len(told) == 2 and b.errors == 251 and 'KeyError' in told[0] and 'Traceback' in told[0], told
    for i in range(3600):                          # three minutes more of it: a line a minute
        b._on_tick = f
        b.on_tick(ctx, {})
        now[0] += 0.05
    told = [m for m in ctx.logs if 'brain error' in m]
    assert len(told) in (4, 5) and told[-1].endswith('times'), told
    assert b.status()['errors'] == 3851


def test_a_fault_in_the_play_step_does_not_fill_the_log():
    # the audit of 22/12: this line had no limit, 20 a second for as long as the fault lasts
    b, ctx = brain()
    w = T.World(enemy=(9000, 0, 0), wall=True)
    b.nav = T.FakeNav(w)

    def bad(ctx, snap):
        raise ZeroDivisionError('in the play step')
    b._play = bad
    try:
        raise ZeroDivisionError('in the play step')
    except ZeroDivisionError as e:
        for _ in range(500):
            b._tell_error(ctx, e)
    told = [m for m in ctx.logs if 'brain error' in m]
    assert len(told) == 1 and b.errors == 500, told
    src = open(MB.__file__).read()
    assert src.count("ctx.log('brain error") == 2, 'a line about an error outside _tell_error'


def play(b, ctx, w, ticks):
    for _ in range(ticks):
        s = w.snap()
        b.ticks += 1
        b.snap = s
        ctx.us += 50_000
        b._play(ctx, s)
        b._log(ctx, s)


def test_the_doll_plays_on_without_its_log_and_lean_is_small(tmp_path):
    size, kinds = {}, {}
    for level in ('full', 'lean', 'broken'):
        random.seed(3)
        w = T.World(enemy=(9000, 0, 0), wall=True)
        w.wall_half = 1e9
        b, ctx = brain()
        b.nav = T.FakeNav(w)
        b.perc = MB.Perception(b.nav, random.Random(1))
        b.stage, b.aligned, b.weapon, b.weapon_tick = 'n02kai', True, (0x0A, 30, 120), 10 ** 9
        b.log_dir, b.log_level = str(tmp_path / level), 'lean' if level == 'lean' else 'full'
        ctx.us = 0
        b.on_start(ctx)
        if level == 'broken':
            b.log_f.path = '/dev/full'
        play(b, ctx, w, 1200)
        assert b.status_line['me'] and 'pad' in b.status_line and b.status_line['t'] > 55      # status.json stays full
        if level == 'broken':
            assert b.log_f.lost_all > 50 and len([m for m in ctx.logs if 'cannot be written' in m]) == 1
            continue
        p = tmp_path / level / 'decisions.jsonl'
        size[level] = p.stat().st_size
        kinds[level] = [e['kind'] for x in open(p) for e in json.loads(x).get('events', ())]
    assert kinds['lean'] == kinds['full'] and size['lean'] < size['full'] / 4, size


def test_a_dead_navserve_comes_back(tmp_path):
    srv = tmp_path / 'srv.py'
    srv.write_text('#!%s\nimport sys\nfor l in sys.stdin:\n    l = l.split()\n    if l[0] == "die": sys.exit(1)\n'
                   '    print("ok " + " ".join(l), flush=True)\n' % sys.executable)
    srv.chmod(0o755)
    n = N.Nav(str(srv))
    n.dir, n.RESPAWN_S = '/some/stage', 1e6                 # (2 s are nothing to a starved test machine)
    assert n.ask('near 1') == 'ok near 1'
    n.proc.kill()
    n.proc.wait()
    assert n.ask('near 2') == 'ok near 2' and n.respawns == 1
    n.respawn_t = -1e9
    with pytest.raises(N.NavError):
        n.ask('die')
    with pytest.raises(N.NavError):               # not started again in a row
        n.ask('near 3')
    n.respawn_t = -1e9
    assert n.ask('near 4') == 'ok near 4'
    n.close()


def test_a_stage_without_a_navserve_is_played_by_sight(monkeypatch):
    b, ctx = brain()
    monkeypatch.setattr(MB, 'Nav', failing(FileNotFoundError(errno.ENOENT, 'navserve')))
    monkeypatch.setattr(MB, 'stage_dir', lambda *a: '/x')
    w = T.World(enemy=(0, 0, 8000))
    b._stage(ctx, w.snap())
    assert b.perc is not None and any(e['kind'] == 'nav_failed' for e in b.events)
    b.aligned, b.weapon, b.weapon_tick = True, (0x0A, 30, 120), 10 ** 9
    play(b, ctx, w, 60)


def test_a_priority_that_is_refused_does_not_stop_the_game(monkeypatch):
    # HOSTOPS priv1b: the runtime at nice 10 asked 5 as a normal user: EACCES, "Exception occurred in preexec_fn", no game
    from harness import instance as I
    asked = []

    def refuse(*a):
        asked.append(a)
        raise PermissionError(errno.EACCES, 'Permission denied')
    monkeypatch.setattr(I.os, 'setsid', lambda: None)
    monkeypatch.setattr(I.ctypes, 'CDLL', lambda *a, **k: types.SimpleNamespace(prctl=lambda *b: 0))
    monkeypatch.setattr(I.os, 'setpriority', refuse)
    monkeypatch.setattr(I.os, 'sched_setaffinity', refuse)
    I._child_setup(5, [900])()
    assert len(asked) == 2
