"""Where everything lives on a server (the project's notes). Every root can be moved by an environment variable, which
the tests use to run in a scratch folder (MPOHOST_ROOT puts all of them under one folder)."""
import os

_ROOT = os.environ.get("MPOHOST_ROOT", "")


def _p(var, default):
    v = os.environ.get(var)
    if v:
        return v
    return (_ROOT.rstrip("/") + default) if _ROOT else default


CONF = _p("MPOHOST_CONF_DIR", "/etc/mpohost")
HOME = _p("MPOHOST_HOME_DIR", "/opt/mpohost")
STATE = _p("MPOHOST_STATE_DIR", "/var/lib/mpohost")
LOGS = _p("MPOHOST_LOG_DIR", "/var/log/mpohost")
SYSTEMD = _p("MPOHOST_SYSTEMD_DIR", "/etc/systemd/system")
SYSTEMCTL = os.environ.get("MPOHOST_SYSTEMCTL", "systemctl")

MAX_HOSTS = 4          # hosts (bots) a server runs: 4 x (1 host + 6 dolls) = 28 game instances
SLOTS = 6              # doll slots a host has (a room holds 6 players at most)
PORT_BASE = 5730       # the host's UDP port: 5730 + host - 1 by default
DOLL_PORT_BASE = 5740  # doll n's UDP port: 5740 + n - 1 by default (n = 6 x (host - 1) + slot)
KEEP_DAYS = 31         # daily logs, events and problem reports kept


def server_env():
    return os.path.join(CONF, "server.env")


def bot_env(h):
    return os.path.join(CONF, "bot%d.env" % h)


def bot_game(h):
    return os.path.join(CONF, "bot%d.game" % h)


def bot_dolls(h):
    return os.path.join(CONF, "bot%d.dolls.json" % h)


def bot_white(h):
    return os.path.join(CONF, "bot%d.whitelist" % h)


def bot_lists(h):
    return os.path.join(CONF, "bot%d.lists" % h)


def blacklist():
    return os.path.join(CONF, "blacklist")


def doll_env(n):
    return os.path.join(CONF, "doll%d.env" % n)


def bot_state(h):
    return os.path.join(STATE, "bot%d" % h)


def bot_run(h):
    return os.path.join(STATE, "bot%d" % h, "run")


def host_inst(h):
    """Host h's game instance folder (status.json, command, brain logs): its name is the instance's name, unique on the
    server, since mpo-host names its brain channel after it (/dev/shm/mpo-host-host<h>, brain/channel.py)."""
    return os.path.join(bot_run(h), "host%d" % h)


def doll_inst(n):
    """Doll n's game instance folder (its channel /dev/shm/mpo-host-doll<n>)."""
    return os.path.join(STATE, "doll%d" % n, "doll%d" % n)


def bot_events(h):
    return os.path.join(STATE, "bot%d" % h, "events")


def doll_state(n):
    return os.path.join(STATE, "doll%d" % n)


def log_dir(source):
    return os.path.join(LOGS, source)


def doll_number(host, slot):
    """Slot s (1..6) of host h (1..4) is doll n = 6 x (h - 1) + s on the server (its unit mpodoll@n, its folder)."""
    return SLOTS * (host - 1) + slot


def doll_of(n):
    """(host, slot) of doll n."""
    return (n - 1) // SLOTS + 1, (n - 1) % SLOTS + 1


def doll_user_id(slot):
    """A doll's name in its host's files: 0x6F000000 + its slot (DESIGN 2.6, UNITS 5.3; hostnet/names.py). Each host has
    its own doll gate and lobby proxy, so the ids are the host's own. On the wire each log-in of the doll gets a new id
    0x6F00LLNN (life LL); the proxy's status, events, seat files and orders keep naming the doll by
    this one, with the life's id beside it (life_id)."""
    return 0x6F000000 + slot


def slot_of_id(uid):
    """The doll's slot from its id: 0x6F0000NN or a life's 0x6F00LLNN (the doll range 0x6F000001 .. 0x6F00FFFF)."""
    if (uid & 0xFFFF0000) != 0x6F000000:
        return None
    s = uid & 0xFF
    return s if 1 <= s <= SLOTS else None
