#!/usr/bin/env python3
"""A disc image with nothing of a game in it: an ISO 9660 volume whose only file is PSP_GAME/PARAM.SFO with a disc id and
the title "TEST IMAGE, NO GAME IN IT", then zeros. QUICK SETUP's test sends it to the test server (quick_server.sh).

    python3 tests/panel/test_image.py <DISC ID> <out.iso> [size in MB, 8 by default]
    python3 tests/panel/test_image.py --cso <in.iso> <out.cso>       the same image compressed (CISO, version 1)
"""
import struct
import sys
import zlib

S = 2048


def both(v, n=4):
    return struct.pack("<I" if n == 4 else "<H", v) + struct.pack(">I" if n == 4 else ">H", v)


def record(name, sector, size, folder):
    r = bytes([0]) + both(sector) + both(size) + bytes([126, 12, 21, 0, 0, 0, 0, 2 if folder else 0, 0, 0]) + both(1, 2) + bytes([len(name)]) + name
    if len(r) % 2 == 0:
        r += b"\0"
    r = bytes([len(r) + 1]) + r
    return r


def sfo(pairs):
    keys, data, index = b"", b"", b""
    for k, v in sorted(pairs.items()):
        raw = v.encode() + b"\0"
        room = (len(raw) + 3) // 4 * 4
        index += struct.pack("<HBBIII", len(keys), 4, 2, len(raw), room, len(data))
        keys += k.encode() + b"\0"
        data += raw.ljust(room, b"\0")
    keys = keys.ljust((len(keys) + 3) // 4 * 4, b"\0")
    at = 20 + len(index)
    return b"\0PSF" + struct.pack("<IIII", 0x101, at, at + len(keys), len(pairs)) + index + keys + data


def cso(src, out):
    data = open(src, "rb").read()
    n = (len(data) + S - 1) // S
    index, body, at = [], [], 24 + 4 * (n + 1)
    for i in range(n):
        raw = data[i * S:(i + 1) * S]
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        z = c.compress(raw) + c.flush()
        stored = len(z) >= len(raw) or i % 7 == 3           # (some blocks stored, as real files have)
        index.append(at | (0x80000000 if stored else 0))
        body.append(raw if stored else z)
        at += len(body[-1])
    index.append(at)
    with open(out, "wb") as f:
        f.write(b"CISO" + struct.pack("<IQIBBH", 24, len(data), S, 1, 0, 0) + struct.pack("<%dI" % (n + 1), *index) + b"".join(body))


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--cso":
        return cso(sys.argv[2], sys.argv[3])
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    disc, out, mb = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 8
    param = sfo({"CATEGORY": "UG", "DISC_ID": disc, "TITLE": "TEST IMAGE, NO GAME IN IT"})
    root, game, file_ = 19, 20, 21
    sectors = max(mb * 1024 * 1024 // S, 32)
    pvd = (b"\1CD001\1\0" + b"TEST".ljust(32) + b"NOGAME".ljust(32) + bytes(8) + both(sectors) + bytes(32) + both(1, 2) + both(1, 2) + both(S, 2)
           + both(10) + struct.pack("<II", 18, 0) + struct.pack(">II", 18, 0) + record(b"\0", root, S, True))
    dirs = {root: record(b"\0", root, S, True) + record(b"\1", root, S, True) + record(b"PSP_GAME", game, S, True),
            game: record(b"\0", game, S, True) + record(b"\1", root, S, True) + record(b"PARAM.SFO", file_, len(param), False)}
    with open(out, "wb") as f:
        f.truncate(sectors * S)
        for at, data in [(16, pvd), (17, b"\xffCD001\1"), (18, bytes([1, 0]) + struct.pack("<IH", root, 1) + b"\0\0")] + sorted(dirs.items()) + [(file_, param)]:
            f.seek(at * S)
            f.write(data)


if __name__ == "__main__":
    main()
