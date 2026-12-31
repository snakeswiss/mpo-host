#!/usr/bin/env python3
"""A disc image's files by path, Python standard library only (ISO 9660, the level a UMD image uses): for a server with
no 7z. Paths as 7z gives them: PSP_GAME/USRDIR/stage/n02kai/_zar (names compared without case and without ';1').

    files(iso)          -> {path: (offset, size)}
    read(iso, path)     -> bytes or None
"""
import struct

SECTOR = 2048


def _records(f, lba, size):
    f.seek(lba * SECTOR)
    data = f.read(size)
    i = 0
    while i < len(data):
        n = data[i]
        if n == 0:                                  # the rest of this sector is padding
            i = (i // SECTOR + 1) * SECTOR
            continue
        rec = data[i:i + n]
        ext = struct.unpack_from('<I', rec, 2)[0]
        length = struct.unpack_from('<I', rec, 10)[0]
        flags = rec[25]
        nl = rec[32]
        name = rec[33:33 + nl]
        i += n
        if name in (b'\0', b'\1'):
            continue
        yield name.decode('latin-1').split(';')[0], ext, length, bool(flags & 2)


def files(iso):
    out = {}
    with open(iso, 'rb') as f:
        f.seek(16 * SECTOR)
        pvd = f.read(SECTOR)
        if pvd[1:6] != b'CD001':
            raise ValueError('%s: not an ISO 9660 image' % iso)
        root = pvd[156:156 + 34]
        todo = [('', struct.unpack_from('<I', root, 2)[0], struct.unpack_from('<I', root, 10)[0])]
        seen = set()
        while todo:
            base, lba, size = todo.pop()
            if lba in seen:
                continue
            seen.add(lba)
            for name, ext, length, is_dir in _records(f, lba, size):
                p = base + '/' + name if base else name
                if is_dir:
                    todo.append((p, ext, length))
                else:
                    out[p] = (ext * SECTOR, length)
    return out


_CACHE = {}


def read(iso, path):
    if iso not in _CACHE:
        _CACHE[iso] = {k.upper(): v for k, v in files(iso).items()}
    hit = _CACHE[iso].get(path.upper())
    if not hit:
        return None
    with open(iso, 'rb') as f:
        f.seek(hit[0])
        return f.read(hit[1])
