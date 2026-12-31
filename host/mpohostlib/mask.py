"""No log-in data anywhere (DESIGN 2.1 "Log masking", MGO1 "No log-in data in the logs"): every host's SaveMGO account id
and password and every room password are masked as *** in logs, answers, events and problem reports."""
import glob
import json
import os
import re

from . import paths as P
from .util import now_ms, read_env, read_json, read_text, write_json

MASK = "***"


def secrets():
    """(ids, passwords): every host's account id; every account password and room password."""
    ids, pws = set(), set()
    for f in glob.glob(os.path.join(P.CONF, "bot*.env")):
        if not os.access(f, os.R_OK):
            continue            # a service's own words: root alone reads the accounts (it masks what it was given)
        e = read_env(f)
        if e.get("HOST_ACCOUNT_ID"):
            ids.add(e["HOST_ACCOUNT_ID"])
        if e.get("HOST_ACCOUNT_PASSWORD"):
            pws.add(e["HOST_ACCOUNT_PASSWORD"])
    for f in glob.glob(os.path.join(P.CONF, "bot*.game")):
        if not os.access(f, os.R_OK):
            continue            # (said by whoever needs the settings: masking must never stop a line that says so)
        for line in (read_text(f, "") or "").splitlines():
            m = re.match(r"^\s*password\s*=\s*(.*?)\s*$", line)
            if m and m.group(1):
                pws.add(m.group(1))
    return sorted(ids, key=len, reverse=True), sorted(pws, key=len, reverse=True)


def redact(text, sec=None):
    """Passwords masked wherever they appear (case ignored); account ids where they stand as a word (an id that is
    also part of a longer word, a room or player name, is left: the masking would hide game text). An id is short and
    upper case; the bot's own room is often named after it, so its room name is masked too."""
    if not text:
        return text
    ids, pws = sec if sec is not None else secrets()
    for s in pws:
        if len(s) >= 3:
            text = re.sub(re.escape(s), MASK, text, flags=re.I)
        else:                   # one or two signs: where they stand alone (audit P3)
            text = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(s) + r"(?![A-Za-z0-9_])", MASK, text)
    for s in ids:
        if len(s) >= 3:
            text = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(s) + r"(?![A-Za-z0-9_])", MASK, text, flags=re.I)
    return text


def masked_account(a):
    return (a[:1] + MASK) if a else ""


# ---- real players: their names and numbers never leave the server (the problem report, audit P1) ---------------------

SEEN_DAYS = 40            # longer than any log or report is kept
_SEEN = {}


def seen_path():
    return os.path.join(P.STATE, "players_seen.json")


def remember(px):
    """Every real player the lobby proxy names, kept in players_seen.json {"names": {name: ms}, "ids": {id: name}} so that
    a report made after he left still hides him. Called by the host's service every second: written only for a new one."""
    new = {str(i): str((v or {}).get("name") or "") if isinstance(v, dict) else "" for i, v in (px.get("real_players") or {}).items()}
    if all(_SEEN.get(i) == n for i, n in new.items()):
        return
    d = read_json(seen_path(), {}) or {}
    names, ids = d.get("names") or {}, d.get("ids") or {}
    now = now_ms()
    names = {n: t for n, t in names.items() if now - t < SEEN_DAYS * 86400000}
    for i, n in new.items():
        ids[i] = n or ids.get(i, "")
        if n:
            names[n] = now
        _SEEN[i] = n
    write_json(seen_path(), {"names": names, "ids": dict(list(ids.items())[-5000:])}, 0o640)


def _players_in(text):
    """[(id, name)] of every "real_players" object in a text (a status, a crash report)."""
    out = []
    for m in re.finditer(r'"real_players"\s*:\s*(?=\{)', text):
        try:
            o = json.JSONDecoder().raw_decode(text, m.end())[0]
        except ValueError:
            continue
        out += [(str(i), str(v.get("name") or "") if isinstance(v, dict) else "") for i, v in o.items()]
    return out


class People:
    """The real players this server has seen, from every file that names one, and the words for them in a report:
    PLAYER-<k>, the same for a player's name and number in every file."""
    PEERS = re.compile(r'(?<="peer_slots": )\[[^\]]*\]')
    ORDER = re.compile(r"\b(?:kick|kick-now|warn|follow|target) ([\x20-\x7e]{1,16}?)\s*(?=[\"',;:()\]]|$)", re.M)

    def __init__(self, ours, lists=()):
        """ours: the names that are not players' (the dolls', the hosts' rooms and accounts)."""
        keep = {n.lower() for n in ours if n}
        ids, names = {}, []
        d = read_json(seen_path(), {}) or {}
        pairs = [(i, n) for i, n in (d.get("ids") or {}).items()] + [("", n) for n in (d.get("names") or {})] + [("", n) for n in lists]
        for f in glob.glob(os.path.join(P.STATE, "bot*", "seats", "players.json")):       # the host's brain: {"names": {id: name}}
            pairs += [(str(i), str(n)) for i, n in ((read_json(f, {}) or {}).get("names") or {}).items()]
        files = glob.glob(os.path.join(P.STATE, "bot*", "run*", "proxy", "status.json")) + glob.glob(os.path.join(P.LOGS, "crash", "*.txt"))
        for f in files:
            pairs += _players_in(read_text(f, "") or "")
        for f in glob.glob(os.path.join(P.STATE, "bot*", "run*", "proxy", "events.jsonl*")):
            for m in re.finditer(r'"event": ?"real_\w+"[^\n]*?"id": ?(\d+)(?:[^\n]*?"name": ?"([^"]+)")?', read_text(f, "") or ""):
                pairs.append((m.group(1), m.group(2) or ""))
        for f in glob.glob(os.path.join(P.STATE, "bot*", "events", "*.jsonl")) + glob.glob(os.path.join(P.LOGS, "*", "*.log")):
            text = read_text(f, "") or ""
            pairs += [(i, "") for i in re.findall(r'"PLAYER (\d+)"', text)]
            pairs += [("", n) for n in self.ORDER.findall(text)]
            pairs += [("", n) for n in re.findall(r'"type": ?"kick\w*","a": ?"([^"]+)"', text)]
        for i, n in pairs:
            if n and n.lower() not in keep and len(n.strip()) >= 2 and n not in names:
                names.append(n)
            if i and (i not in ids or (n and not ids[i])):
                ids[i] = n if n.lower() not in keep else ""
        self.alias, k = {}, 0
        for n in names:
            k += 1
            self.alias[n] = "PLAYER-%d" % k
        self.ids = {}
        for i, n in ids.items():
            if n in self.alias:
                self.ids[i] = self.alias[n]
            else:
                k += 1
                self.ids[i] = "PLAYER-%d" % k
        self.count = k
        self.by_len = sorted(self.alias, key=lambda n: (-len(n), n))

    def _id_re(self, i):
        """A player's number: wherever it stands as a whole number from 4 digits on, a shorter one (it could be any count)
        after a word that names a player; and in hexadecimal."""
        before = r'(?<![A-Za-z0-9_.])' if len(i) >= 4 else r'\b(?:id|uid|user|player|players|member|real|joined|left)\b[\s:=#(\["]*|"'
        return r'(?i)(%s)%s(?![A-Za-z0-9_]|\.\d)|\b0x0*%x\b' % (before, re.escape(i), int(i))

    def hide(self, text):
        for n in self.by_len:
            if n in text:
                text = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", self.alias[n], text)
        low = text.lower()
        for i, a in self.ids.items():
            if i in text or "%x" % int(i) in low:
                text = re.sub(self._id_re(i), lambda m: (m.group(1) or "") + a, text)
        # a short number in the host's list of peers stands after no word that names a player
        return self.PEERS.sub(lambda m: re.sub(r"(?<![\w\"-])\d+(?![\w\"])", lambda n: '"%s"' % self.ids.get(n.group(0), "PLAYER"), m.group(0)), text)

    def found(self, text):
        """What of a player still stands in a finished text (nothing, after hide)."""
        return [n for n in self.by_len if re.search(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", text)] + \
               [i for i in self.ids if re.search(self._id_re(i), text)]


IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
MAC_RE = re.compile(r"(?i)\b(?:[0-9a-f]{2}:){5}(?=[0-9a-f]{2}\b)")
HOME_RE = re.compile(r"/(home|Users)/[^/\s\"':]+")


def _ip(m):
    a, b = int(m.group(1)), int(m.group(2))
    if a in (0, 10, 127) or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168) or (a == 169 and b == 254):
        return m.group(0)
    return "x.x.x.x"


def for_report(text, sec, people):
    """A file's text as it leaves the server: no account, password, player, public address, MAC (its last byte stays, to
    tell the members apart) or person's folder."""
    text = re.sub(r"(?m)^(\s*password\s*=\s*)\S.*$", r"\1" + MASK, text)
    text = re.sub(r'("host_id": ?)\d+', r'\1"HOST"', people.hide(redact(text, sec)))
    return HOME_RE.sub(r"/\1/USER", MAC_RE.sub("xx:xx:xx:xx:xx:", IPV4_RE.sub(_ip, text)))


def left_in(text, sec, people):
    """Why a finished text must not leave: what of the above is still in it."""
    why = [w for w in people.found(text)]
    ids, pws = sec
    why += [x for x in pws if len(x) >= 3 and x.lower() in text.lower()]
    why += [x for x in ids if len(x) >= 3 and re.search(r"(?<![A-Za-z0-9_])" + re.escape(x) + r"(?![A-Za-z0-9_])", text, re.I)]
    why += [m.group(0) for m in IPV4_RE.finditer(text) if _ip(m) != m.group(0)]
    why += [m.group(0) for m in re.finditer(r"(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", text)]
    return why
