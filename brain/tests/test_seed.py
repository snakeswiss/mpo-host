# SPDX-License-Identifier: GPL-2.0-or-later
"""The memory stick of an instance: seeded once from the fixture, the served custom stages by hard links, all else copied."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from harness import instance as inst           # noqa: E402

STAGE = 'PSP/SAVEDATA/X/savempo/files/stage/a.bin'
SAVE = 'PSP/SAVEDATA/X/savempo/files/files.sig'


def seed(tmp_path, run, env=None):
    fx = tmp_path / 'fixture'
    for f in (STAGE, SAVE):
        (fx / f).parent.mkdir(parents=True, exist_ok=True)
        if not (fx / f).exists():
            (fx / f).write_text(f)
    s = inst.InstanceSpec(name=run, number=1, boot='x', run_root=str(tmp_path / 'run'), fixture=str(fx), env=env or {})
    s.prepare()
    return fx, tmp_path / 'run' / run / 'memstick'


def same(a, b):
    return os.stat(a).st_ino == os.stat(b).st_ino


def test_stages_are_links_and_saves_are_copies(tmp_path, monkeypatch):
    monkeypatch.delenv('MPO_SAVEMPO_TEST_MISMATCH', raising=False)
    fx, ms = seed(tmp_path, 'a')
    assert same(fx / STAGE, ms / STAGE) and not same(fx / SAVE, ms / SAVE)
    assert (ms / SAVE).read_text() == SAVE and (ms / '.seeded').exists()


def test_the_switch_that_alters_a_stage_gets_its_own_copy(tmp_path):
    fx, ms = seed(tmp_path, 'b', env={'MPO_SAVEMPO_TEST_MISMATCH': '1'})
    assert not same(fx / STAGE, ms / STAGE) and (ms / STAGE).read_text() == STAGE


def test_no_hard_links_here_means_copies(tmp_path, monkeypatch):
    def no(*a, **k):
        raise PermissionError(1, 'Operation not permitted')
    monkeypatch.delenv('MPO_SAVEMPO_TEST_MISMATCH', raising=False)
    monkeypatch.setattr(inst.os, 'link', no)
    fx, ms = seed(tmp_path, 'c')
    assert not same(fx / STAGE, ms / STAGE) and (ms / STAGE).read_text() == STAGE
