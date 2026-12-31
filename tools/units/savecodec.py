# SPDX-License-Identifier: GPL-2.0-or-later
"""Loads the project's save codec (of the host program's private source) at run time, with the PPSSPP source it reads the console constants from.

    codec, cv, classic = load(mpo_src=None, ppsspp=None)

mpo_src: the host program's source root (env MPO_PC_SRC); ppsspp: a PPSSPP source tree holding
ext/libkirk/kirk_engine.c and Core/HLE/sceChnnlsv.cpp (env PPSSPP_SRC, default <mpo_src>/ext/ppsspp).
Nothing of either tree is copied here.
"""
import os
import sys
import types

_LOADED = None


def _module(name, path, patch=None):
    src = open(path).read()
    if patch:
        old, new = patch
        if old not in src:
            raise RuntimeError("%s: line to patch not found (%s)" % (path, old))
        src = src.replace(old, new, 1)
    m = types.ModuleType(name)
    m.__file__ = path
    sys.modules[name] = m
    exec(compile(src, path, "exec"), m.__dict__)
    return m


def load(mpo_src=None, ppsspp=None):
    global _LOADED
    if _LOADED:
        return _LOADED
    mpo_src = mpo_src or os.environ.get("MPO_PC_SRC")
    if not mpo_src:
        raise RuntimeError("host program's source not given (--mpo-src or MPO_PC_SRC)")
    ppsspp = ppsspp or os.environ.get("PPSSPP_SRC") or os.path.join(mpo_src, "ext", "ppsspp")
    for need in ("ext/libkirk/kirk_engine.c", "Core/HLE/sceChnnlsv.cpp"):
        if not os.path.isfile(os.path.join(ppsspp, need)):
            raise RuntimeError("PPSSPP source %s has no %s (--ppsspp or PPSSPP_SRC)" % (ppsspp, need))
    saves = os.path.join(mpo_src, "tools", "saves")
    codec = _module("mposave", os.path.join(saves, "mposave.py"),
                    ('PPSSPP = os.path.join(ROOT, "ext", "ppsspp")', "PPSSPP = %r" % os.path.abspath(ppsspp)))
    cv = _module("mpoconvert", os.path.join(saves, "mpoconvert.py"))
    classic = _module("mpoclassic", os.path.join(saves, "mpoclassic.py"))
    _LOADED = (codec, cv, classic)
    return _LOADED


def decode_data(codec, path, disc, mode=5):
    """The game's plain data of a data file without its PARAM.SFO (test saves ship none):
    PSP savedata mode `mode` with the game key, then the MPO+ word stream."""
    game, _ = codec.TITLES[disc]
    blob = open(path, "rb").read()
    iv, body = blob[:16], blob[16:]
    pad = (-len(body)) % 16
    psp = codec._xor(body + bytes(pad), codec._keystream(mode, iv, codec.GAME_KEYS[game], len(body) + pad))[:len(body)]
    if game == "MPO+" and len(psp) == codec.MPOP_SIZE:
        return codec.lcg(psp)
    return bytearray(psp)
