#!/usr/bin/env python3
"""Count the files of a package equal (same bytes) to a file of a disc image, or to a stage file read from one.

disc_files_check.py PACKAGE [ISO | FOLDER] ...
FOLDER: stages read from a disc (tools/nav/extract.py --disc); only their stage.geom and scenerio.gcx* are compared.
Prints one line per match ("same: <package path> = <where>") and "matches: N". Standard library only.
"""
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools', 'nav'))
import iso9660  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip())
        return 2
    pkg = argv[0]
    by_size = {}
    for root, _dirs, names in os.walk(pkg):
        for n in names:
            p = os.path.join(root, n)
            if os.path.isfile(p) and not os.path.islink(p):
                by_size.setdefault(os.path.getsize(p), []).append(p)
    pkg_sha = {}

    def pkg_hashes(size):
        out = []
        for p in by_size.get(size, []):
            if p not in pkg_sha:
                with open(p, 'rb') as f:
                    pkg_sha[p] = sha(f.read())
            out.append((p, pkg_sha[p]))
        return out

    matches = 0
    seen = 0
    for src in argv[1:]:
        if os.path.isdir(src):
            items = []
            for root, _dirs, names in os.walk(src):
                for n in names:
                    if n != 'stage.geom' and not n.startswith('scenerio.gcx'):
                        continue
                    p = os.path.join(root, n)
                    items.append((p, os.path.getsize(p), lambda p=p: open(p, 'rb').read()))
        else:
            table = iso9660.files(src)
            items = [(src + ':' + path, size, lambda path=path: iso9660.read(src, path))
                     for path, (_off, size) in table.items()]
        seen += len(items)
        for where, size, get in items:
            if size == 0 or size not in by_size:
                continue
            h = sha(get())
            for p, ph in pkg_hashes(size):
                if ph == h:
                    matches += 1
                    print('same: %s = %s' % (os.path.relpath(p, pkg), where))
    print('files compared: %d, matches: %d' % (seen, matches))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
