#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One seat stays free for a real player, whatever an older dolls file or an older program says.

  python3 -B tests/hostops/test_seat_kept.py      exit 0 = PASS
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'host'))
from mpohostlib import dolls as D  # noqa: E402

old = D.normalize({'count': 5, 'seat_for_player': False})
assert old['count'] == 5 and old['seat_for_player'] is True
print('PASS a dolls file with seat_for_player false')
