# SPDX-License-Identifier: GPL-2.0-or-later
"""Every option the host program gives to brain.run is one it knows (an unknown one ends the brain at its start; 21/12: a
commit without run.py would have kept the host bot from starting)."""
import os
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')


def test_the_host_programs_options_are_known():
    help_ = subprocess.run([sys.executable, '-B', '-m', 'brain.run', '--help'], cwd=ROOT, capture_output=True, text=True).stdout
    known = set(re.findall(r'--[a-z][a-z-]+', help_))
    assert {'--channel', '--room-file', '--lists-file', '--allow-kick', '--names-file', '--seat-file', '--log'} <= known, known
    src = open(os.path.join(ROOT, 'host', 'mpohost-run')).read()
    given = set()
    for m in re.finditer(r'bargs\s*(?:\+=|=)\s*\[(.*?)\]\s*(?:\+|$|\n)|bargs\.append\((.*?)\)', src, re.S):
        given |= set(re.findall(r'"(--[a-z][a-z-]+)"', m.group(1) or m.group(2) or ''))
    assert len(given) >= 15 and not given - known, sorted(given - known)
