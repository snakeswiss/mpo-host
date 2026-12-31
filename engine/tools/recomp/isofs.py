#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026- SaveMGO.
"""Read-only ISO9660 access: list and read files of a disc image without extracting it."""
import struct


class Iso:
    def __init__(self, path):
        self.f = open(path, 'rb')
        pvd = self._read(16 * 2048, 2048)
        assert pvd[1:6] == b'CD001', 'not an ISO9660 image'
        self.root = self._dirent(pvd, 156)
        self.files = {}
        self._walk(self.root[0], self.root[1], '')

    def _read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    @staticmethod
    def _dirent(buf, o):
        ln = buf[o]
        lba = struct.unpack_from('<I', buf, o + 2)[0]
        size = struct.unpack_from('<I', buf, o + 10)[0]
        flags = buf[o + 25]
        nlen = buf[o + 32]
        name = buf[o + 33:o + 33 + nlen]
        return lba, size, flags, name, ln

    def _walk(self, lba, size, prefix):
        buf = self._read(lba * 2048, size)
        o = 0
        while o < len(buf):
            ln = buf[o]
            if ln == 0:
                o = (o // 2048 + 1) * 2048
                continue
            elba, esize, flags, name, _ = self._dirent(buf, o)
            o += ln
            if name in (b'\x00', b'\x01'):
                continue
            n = name.decode('latin1').split(';')[0]
            p = prefix + n
            if flags & 2:
                self._walk(elba, esize, p + '/')
            else:
                self.files[p] = (elba, esize)

    def read(self, path):
        lba, size = self.files[path]
        return self._read(lba * 2048, size)
