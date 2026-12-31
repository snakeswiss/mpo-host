"""Who owns the files. The hosts' and dolls' services run as the user mpohost; the agent and mpodoll-manager run as root
and write into the same folders (/var/lib/mpohost, /var/log/mpohost): orders to a game, the daily logs, the events, the
units, the owner's saves. A file root makes there would be one the services cannot write, or read (a game that could not
open its order file was restarted; a doll that could not read its template played the host's save). So everything root
creates in those two trees is given to the service user, here and nowhere else: write_json / write_atomic (util.py),
append, make_dirs and give_tree below. The table of every file, its writer and its readers: the project's notes"""
import fcntl
import glob
import os

from . import paths as P

USER = os.environ.get("MPOHOST_USER", "mpohost")      # (tests: another existing user)


def service_ids():
    """(uid, gid) of the service user, when we are root and it exists; else None (nothing to give)."""
    if os.geteuid() != 0:
        return None
    try:
        import pwd
        u = pwd.getpwnam(USER)
    except (KeyError, ImportError):
        return None
    return u.pw_uid, u.pw_gid


def shared(path):
    """Whether path is in a tree the services write."""
    p = os.path.abspath(path)
    return any(p == d or p.startswith(d + os.sep) for d in (os.path.abspath(P.STATE), os.path.abspath(P.LOGS)))


def give(path):
    """A file or folder of the two trees to the service user (a link itself, never what it points to)."""
    ids = service_ids()
    if ids and shared(path):
        try:
            os.chown(path, ids[0], ids[1], follow_symlinks=False)
        except OSError:
            pass


def give_tree(top):
    ids = service_ids()
    if not ids or not shared(top):
        return
    give(top)
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            give(os.path.join(d, n))


def clear_locks(folder="/dev/shm"):
    """mpo-host locks its UDP port, MAC and address with files that stay when it ends (src/host/identity.cpp), its owner's
    alone. One that another user left (root, who tried the program by hand) would refuse the services' games for as long as
    the server runs: those nobody holds go. Root, before a host's start and at the manager's start."""
    ids = service_ids()
    if not ids:
        return
    for f in glob.glob(os.path.join(folder, "mpo-host-*.lock")):
        try:
            if os.lstat(f).st_uid == ids[0]:
                continue
            fd = os.open(f, os.O_RDWR | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.unlink(f)
            finally:
                os.close(fd)
        except OSError:
            pass                      # held by a running game, or gone


def make_dirs(path):
    """os.makedirs(exist_ok) with every folder it makes given to the service user."""
    missing, p = [], os.path.abspath(path)
    while not os.path.isdir(p):
        missing.append(p)
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    os.makedirs(path, exist_ok=True)
    for d in reversed(missing):
        give(d)


def append(path, text, mode=0o644, most=0):
    """text at the end of a file both users write (an order, a log line, an event); made, or found, as the service
    user's. Never through a link. most: the size in bytes the file may reach (0: any); past it nothing is written and
    the answer is False."""
    make_dirs(os.path.dirname(path))
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, mode)
    try:
        ids = service_ids()
        if ids and shared(path) and os.fstat(fd).st_uid != ids[0]:
            os.fchown(fd, ids[0], ids[1])
        if most and os.fstat(fd).st_size >= most:
            return False
        data = text.encode("utf-8", "replace")
        while data:
            data = data[os.write(fd, data):]
        return True
    finally:
        os.close(fd)
