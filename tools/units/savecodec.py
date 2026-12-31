# SPDX-License-Identifier: GPL-2.0-or-later
"""The save code (mposave, mpoconvert, mpoclassic beside this file), with the PPSSPP source it reads the console constants from.

    codec, cv, classic = load(mpo_src=None, ppsspp=None)

mpo_src: the host program's source root (env MPO_PC_SRC); ppsspp: a PPSSPP source tree holding
ext/libkirk/kirk_engine.c and Core/HLE/sceChnnlsv.cpp (env PPSSPP_SRC, default <mpo_src>/ext/ppsspp).
Nothing of PPSSPP is copied here.
"""
import importlib
import os
import sys

_LOADED = None


def load(mpo_src=None, ppsspp=None):
    global _LOADED
    if _LOADED:
        return _LOADED
    mpo_src = mpo_src or os.environ.get("MPO_PC_SRC")
    ppsspp = ppsspp or os.environ.get("PPSSPP_SRC") or (os.path.join(mpo_src, "ext", "ppsspp") if mpo_src else "")
    if not ppsspp:
        raise RuntimeError("host program's source not given (--mpo-src or MPO_PC_SRC)")
    for need in ("ext/libkirk/kirk_engine.c", "Core/HLE/sceChnnlsv.cpp"):
        if not os.path.isfile(os.path.join(ppsspp, need)):
            raise RuntimeError("PPSSPP source %s has no %s (--ppsspp or PPSSPP_SRC)" % (ppsspp, need))
    os.environ["MPO_SAVE_PPSSPP"] = os.path.abspath(ppsspp)
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    _LOADED = tuple(importlib.import_module(n) for n in ("mposave", "mpoconvert", "mpoclassic"))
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
