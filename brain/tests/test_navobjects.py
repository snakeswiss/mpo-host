# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/nav/objects.py (the objects a stage script places): the script's expressions and the rotation, on the forms read in the game's
files (the project's notes); no game file is needed.  python3 -B -m pytest -q brain/tests"""
import ast
import math
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, '..', '..', 'tools', 'nav', 'objects.py')


def _parts(*names):
    """These functions and constants of objects.py alone: the module itself imports the readers of the project."""
    tree = ast.parse(open(SOURCE).read())
    keep = [n for n in tree.body if getattr(n, 'name', None) in names
            or isinstance(n, ast.Assign) and n.targets[0].id in names]
    g = dict(struct=struct, math=math)
    exec(compile(ast.Module(keep, []), SOURCE, 'exec'), g)
    return g


O = _parts('SIZES', 'TURN', 'argument', 'expression', 'matrix')


def ex(raw, args=None, variables=None):
    return O['expression'](bytes.fromhex(raw), args, {} if variables is None else variables)


def test_a_gates_angle_in_degrees():
    """n05kai: variable = argument 1, then 65536 * variable / 360."""
    v = {}
    ex('1110006042b6a0', [0, 90], v)
    assert v == {bytes.fromhex('100060'): 90}
    assert ex('090000010011100060a6016801a7a0', None, v) == 16384
    assert ex('09000001001110005aa6016801a7a0', None, v) is None        # a variable nobody set is not zero


def test_a_crates_place_from_its_corner():
    """n18: argument 5 + 500, argument 7 + 500."""
    args = [1, 2, 3, 4, 29500, -12000, -2000]
    assert ex('4501f401a4a0', args) == 30000 and ex('4701f401a4a0', args) == -1500
    assert ex('4701f401a4a0', args[:3]) is None


def test_what_is_not_known_is_no_number():
    assert ex('4501f401a5a0', [1] * 7) is None                         # 0xA5: not read yet
    assert ex('c1c1a7a0') is None                                       # 0 / 0


def test_the_rotation_of_the_grids_own_gate():
    m = O['matrix']((0, 49153, 0))
    want = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))
    assert all(abs(m[i][j] - want[i][j]) < 1e-3 for i in range(3) for j in range(3))
    turned = O['matrix']((-32768, 0, -32768))                           # n05kai's first gate: half a turn round Y
    assert all(abs(turned[i][j] - ((-1, 0, 0), (0, 1, 0), (0, 0, -1))[i][j]) < 1e-3 for i in range(3) for j in range(3))
