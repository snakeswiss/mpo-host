# SPDX-License-Identifier: GPL-2.0-or-later
"""The channel's requests, on a made-up segment (no game): a slow answer is waited for, a dead game is not."""
import os
import struct
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from brain import channel as C                 # noqa: E402


@pytest.fixture
def chan():
    name = 'mpo-host-test-%d' % os.getpid()
    path = '/dev/shm/' + name
    with open(path, 'wb') as f:
        f.truncate(0x8000)
    with open(path, 'r+b') as f:
        for off, v in ((C.OFF_VERSION, C.VERSION), (C.OFF_GAME_PID, os.getpid()), (C.OFF_DATA_OFF, 0x4000), (C.OFF_DATA_SIZE, 0x1000),
                       (C.OFF_RBUF_OFF, 0x5000), (C.OFF_RBUF_SIZE, 0x1000), (C.OFF_TIMEOUT_MS, 2000)):
            f.seek(off)
            f.write(struct.pack('<I', v))
        f.seek(C.OFF_MAGIC)
        f.write(C.MAGIC)
    c = C.Channel(name)
    yield c
    c.close()
    os.unlink(path)


def answer(c, after):
    def go():
        time.sleep(after)
        c.mv[c.rbuf_off:c.rbuf_off + 4] = b'game'
        struct.pack_into('<i', c.mm, C.OFF_REP_STATUS, C.REP_OK)
        c.set32(C.OFF_REP_LEN, 4)
        c.set32(C.OFF_REP_SEQ, c.u32(C.OFF_REQ_SEQ))
    t = threading.Thread(target=go)
    t.start()
    return t


def test_a_slow_answer_is_waited_for(chan):
    assert 5.0 < C.REQUEST_WAIT_S < 30.0               # under the hang_s of every runtime (brain/run.py)
    t = answer(chan, 0.6)
    chan.alive = lambda: True
    assert chan.read(0x08800000, 4) == b'game'
    t.join()
    with pytest.raises(TimeoutError):
        chan.request(C.REQ_PING, timeout=0.3)


def test_a_dead_game_is_not_waited_for(chan):
    chan.alive = lambda: False
    t0 = time.monotonic()
    with pytest.raises(C.ChannelClosed):
        chan.read(0x08800000, 4)
    assert time.monotonic() - t0 < 2.0
