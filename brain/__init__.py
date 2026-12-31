# SPDX-License-Identifier: GPL-2.0-or-later
"""MPO Host doll brain (the project's notes): perception limited to what a player knows, navigation on the stage's
mesh, combat techniques (lock-on, STRAFF, QHS, headshot first), Real Combat (fulton, white flag), levels 1-10
and AUTO. Python over the harness brain API (harness/brain.py); written to be ported to C++ in a host-only
build: no harness or Python-only idea in the decision code, all state in plain objects, one tick at a time."""
