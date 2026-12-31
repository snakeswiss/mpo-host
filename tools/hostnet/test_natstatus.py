#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""hostnet/natstatus.py on a toy RAM. The live values (0x90 open, 0xB3 refused) are in the project's notes"""
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from hostnet import natstatus as N  # noqa: E402
from hostnet.portcheck import PLAYABLE  # noqa: E402

bad = 0


def check(what, ok, detail=''):
    global bad
    bad += not ok
    print('%s %s%s' % ('PASS' if ok else 'FAIL', what, '  [%s]' % (detail,) if not ok else ''))


def ram(disc, base, status, ptr=0x09ABABD0):
    m = {base + N.RECORD[disc]: struct.pack('<I', ptr), ptr + N.STATUS_AT: struct.pack('<H', status)}
    return (lambda a: struct.unpack('<I', m.get(a, bytes(4)))[0]), (lambda a: struct.unpack('<H', m.get(a, bytes(2)))[0])


BASE = 0x08F20800
for disc in N.RECORD:
    got = [N.nat_status(*ram(disc, BASE, s), BASE, disc) for s in (0, 0x90, 0xB3, 0x110)]
    check('%s: none yet, open, refused, opened by a router' % disc, got == [None, 0x90, 0xB3, 0x110]
          and [N.refused(s) for s in got] == [False, False, True, False], got)
check('every status the game knows', [s for s in (0x01, 0x02, 0x10, 0x30, 0x50, 0x90, 0xB1, 0xB3, 0xD0) if not N.refused(s)] == [0x10, 0x90])
check('the failed test alone (0x200) is a refusal', N.refused(0x200))
check('the same rule as the check before the start', N.PLAYABLE == PLAYABLE)
u32, u16 = ram('ULUS10290', BASE, 0xB3)
check('no module, another disc, a wild pointer: no result', N.nat_status(u32, u16, 0, 'ULUS10290') is None
      and N.nat_status(u32, u16, BASE, 'XXXX00000') is None and N.nat_status(*ram('ULUS10290', BASE, 0xB3, 0x0BADF00D), BASE, 'ULUS10290') is None)
check('words for every one', all(N.words(s) and 'status' not in N.words(s) for s in N.WORDS))
print('== %s' % ('%d FAIL' % bad if bad else 'all PASS'))
sys.exit(1 if bad else 0)
