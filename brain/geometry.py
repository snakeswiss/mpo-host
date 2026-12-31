# SPDX-License-Identifier: GPL-2.0-or-later
"""Vectors and angles in the game's world: Y up, facing (sin yaw, cos yaw) in (X, Z), 65536 units = one turn
(the project's notes, the project's notes)."""
import math

TURN = 65536.0


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def dist2d(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def yaw_of(dx, dz):
    """World yaw in radians of a direction (dx, dz): 0 = +Z, pi/2 = +X (facing = (sin yaw, cos yaw))."""
    return math.atan2(dx, dz)


def wrap(a):
    """Radians to (-pi, pi]."""
    a = (a + math.pi) % (2 * math.pi) - math.pi
    return a if a != -math.pi else math.pi


def rad_to_units(a):
    return a / (2 * math.pi) * TURN


def units_to_rad(u):
    return u / TURN * 2 * math.pi


def pitch_of(d):
    """Elevation in radians of a 3D direction (positive = up)."""
    h = math.hypot(d[0], d[2])
    return math.atan2(d[1], h)


def angle_between_2d(dir_yaw, target_yaw):
    return abs(wrap(target_yaw - dir_yaw))
