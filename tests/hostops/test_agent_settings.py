#!/usr/bin/env python3
"""mpohost-agent off line, in a scratch server root (MGO1 tests/test_agent_settings.py ported to MPO Host): the game file
(every row of settings_table.py for MPO and MPO+ written and read back, refused values with their codes and the file
left as it was, the writers' base version, hand edits with words, game.ini.example), the presets and the server flags they
give (FIRST 0x41A2, MOCK 0xD1A2, REAL 0xD02E as the NET runs saw), the room comment, the account (masked everywhere but
account-get, env file root only), the dolls (names, levels, ranked floor, units within Snake's caps, add / remove), the
host list, and every command of the project's notes section 1 answered.
    python3 tests/hostops/test_agent_settings.py
"""
import json
import os
import re
import stat
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AGENT, HOST, REPO, Root, bot, check, done  # noqa: E402

sys.path.insert(0, HOST)
from mpohostlib import gamefile as G  # noqa: E402
from mpohostlib import table as T  # noqa: E402

UNITS = os.path.isfile(os.path.join(REPO, "tools", "units", "records.py"))      # (private part)


def other_value(r):
    """A valid value other than the default for a row (None when the row has a single value)."""
    if r["type"] == "fixed":
        return None
    for v in (r["hi"], r["lo"], r["lo"] + r["step"], r["hi"] - r["step"]):
        if v != r["default"] and r["lo"] <= v <= r["hi"]:
            return v
    return None


def main():
    R = Root()
    try:
        # ---- hosts
        a = R.agent("host-add", stdin={"game": "plus", "disc": "ULUS10290", "account": "BTHOSTA", "password": "Secret12"})
        check("host-add MPO+: host 1, UDP 5730", a.get("ok") and a["host"] == 1 and a["port"] == 5730, a)
        b = R.agent("host-add", stdin={"game": "mpo", "account": "MPOHOSTB", "password": "Other99"})
        check("host-add MPO: host 2, UDP 5731, its disc the installed MPO one", b.get("ok") and b["host"] == 2 and b["port"] == 5731, b)
        env = R.path("etc", "mpohost", "bot1.env")
        check("bot1.env is root only (0600)", stat.S_IMODE(os.stat(env).st_mode) == 0o600)
        h = R.agent("hosts")
        check("hosts: two, the account masked", h.get("ok") and [x["account"] for x in h["hosts"]] == ["B***", "M***"], h)
        check("hosts: never the password", "Secret12" not in json.dumps(h) and "BTHOSTA" not in json.dumps(h))
        x = R.agent("host-add", stdin={"game": "plus", "port": 5730})
        check("host-add: a taken port refused (bad_port)", x.get("code") == "bad_port", x)
        x = R.agent("host-add", stdin={"game": "mpo", "disc": "ULUS10290"})
        check("host-add: a disc of the other game refused (wrong_game)", x.get("code") == "wrong_game", x)
        x = R.agent("host-add", stdin={"game": "plus", "account": "lower case", "password": "x"})
        check("host-add: a bad account refused (account)", x.get("code") == "account", x)
        g = R.agent("account-get", host=1)
        check("account-get: the account in full, password_set", g.get("account") == "BTHOSTA" and g.get("password_set"), g)
        s = R.agent("account-set", host=1, stdin={"account": "BTHOSTB"})
        check("account-set without password keeps it", s.get("ok") and R.agent("account-get", host=1).get("password_set"), s)

        # ---- the game file: every row of each game
        for host, game in ((1, "plus"), (2, "mpo")):
            sg = R.agent("settings-get", host=host)
            rows = T.value_rows(game)
            check("settings-get %s: %d rows in values (settings_table.py)" % (game, len(rows)),
                  sg.get("ok") and set(sg["settings"]["values"]) == {r["key"] for r in rows}, sg.get("settings"))
            check("settings-get %s: the defaults (MOCK BATTLE)" % game,
                  all(sg["settings"]["values"][r["key"]] == r["default"] for r in rows))
            check("settings-get %s: rows %d, every one decoded" % (game, len(rows)),
                  sg["rows"]["total"] == len(rows) and sg["rows"]["decoded"] == sum(1 for r in rows if r["decoded"]), sg["rows"])
            base = sg["version"]
            n_ok = 0
            # all rows in one order, then back to their defaults (an agent call per row took a minute on a busy machine)
            others = {r["key"]: other_value(r) for r in rows if other_value(r) is not None}
            res = R.agent("settings-set", host=host, stdin={"settings": {"values": others}, "base": base})
            back = R.agent("settings-get", host=host)
            for k, v in others.items():
                if res.get("ok") and back["settings"]["values"][k] == v:
                    n_ok += 1
                else:
                    check("%s %s = %s written and read back" % (game, k, v), False, res)
            one = next(iter(others))
            res = R.agent("settings-set", host=host, stdin={"settings": {"values": {one: next(
                r["default"] for r in rows if r["key"] == one)}}, "base": back["version"]})
            after = R.agent("settings-get", host=host)
            check("%s: one row alone leaves the others as they were" % game, res.get("ok") and [
                k for k in others if after["settings"]["values"][k] != others[k]] == [one], res)
            base = after["version"]
            check("%s: every editable row written and read back through the game file (%d)" % (
                game, sum(1 for r in rows if other_value(r) is not None)), n_ok == sum(1 for r in rows if other_value(r) is not None))
            text = R.read("etc", "mpohost", "bot%d.game" % host)
            parsed, warns = G.parse_file(text, game)
            check("%s: the file parses back with no warning" % game, not warns, warns)
        # texts and rotation
        res = R.agent("settings-set", host=1, stdin={"settings": {"name": "SNAKE ROOM", "comment": "HAVE FUN", "values": {"mode": 1},
                                                                  "password": "PW12", "rotation": [[1, 1], [3, 0x23], [0, 17]]}})
        sg = R.agent("settings-get", host=1)
        check("texts and rotation written", res.get("ok") and sg["settings"]["name"] == "SNAKE ROOM" and
              sg["settings"]["rotation"] == [[1, 1], [3, 0x23], [0, 17]], (res, sg.get("settings")))
        check("settings-get never gives the room password", "PW12" not in json.dumps(sg) and sg["password_set"])
        check("room comment: the owner's, nothing before it and nothing after it", sg["settings"]["room_comment"] == "HAVE FUN",
              sg["settings"]["room_comment"])
        # refused values leave the file as it was
        before = R.read("etc", "mpohost", "bot1.game")
        bad = [({"values": {"nope": 1}}, "bad_setting"), ({"values": {"max_players": 7}}, "bad_setting"),
               ({"values": {"tdm_tickets": 7}}, "bad_setting"), ({"values": {"std_rating": 1000}}, "bad_setting"),
               ({"values": {"host_only": 2}}, "bad_setting"), ({"values": {"ff": True}}, "bad_setting"),
               ({"rotation": [[5, 1]]}, "bad_rotation"), ({"rotation": [[1, 99]]}, "bad_rotation"),
               ({"rotation": []}, "bad_rotation"), ({"rotation": [[1, 1]] * 17}, "bad_rotation"),
               ({"name": "X" * 16}, "bad_name"), ({"name": "XY"}, "bad_name"), ({"name": "  "}, "bad_name"), ({"password": "P" * 16}, "bad_password"), ({"comment": "C" * 129}, "bad_comment"),
               ({"password": "A B"}, "bad_password"), ({"name": "café"}, "bad_name"), ({"game": "mpo"}, "wrong_game")]
        for req, code in bad:
            res = R.agent("settings-set", host=1, stdin={"settings": req})
            check("refused %s: %s" % (json.dumps(req)[:60], code), res.get("code") == code and not res.get("ok"), res)
        check("refused sets left the file as it was", R.read("etc", "mpohost", "bot1.game") == before)
        # the game drops a name of 16 and a password it cannot take, and players type capitals only
        ok = R.agent("settings-set", host=1, stdin={"settings": {"name": "FIFTEEN LETTERS", "password": "Pw12x"}})
        check("a name of 15; the password kept in capitals", ok.get("ok") and "\npassword = PW12X\n" in R.read("etc", "mpohost", "bot1.game"), ok)
        with open(R.path("etc", "mpohost", "bot1.game"), "w") as f:
            f.write(before.replace("name = SNAKE ROOM", "name = PRIVATE BOT ROOM").replace("password = PW12", "password = PW34567890123456"))
        sg = R.agent("settings-get", host=1)
        check("an older file: the name cut to 15, both said", sg["settings"]["name"] == "PRIVATE BOT ROO" and
              [w[:4] for w in sg["warnings"]] == ["name", "pass"], sg.get("warnings"))
        res = R.agent("settings-set", host=1, stdin={"settings": {"values": {"ff": 0}}})
        check("its password cannot be used: nothing saved without a new one (the room would be open)", res.get("code") == "bad_password", res)
        res = R.agent("settings-set", host=1, stdin={"settings": {"password": "PW12"}})
        check("with a new password: saved", res.get("ok"), res)
        with open(R.path("etc", "mpohost", "bot1.game"), "w") as f:
            f.write(before)
        res = R.agent("settings-set", host=2, stdin={"settings": {"rotation": [[4, 1]]}})
        check("MPO: SHOOTING RANGE refused (MPO's CREATE GAME has 4 rules)", res.get("code") == "bad_rotation", res)
        res = R.agent("settings-set", host=2, stdin={"settings": {"rotation": [[1, 6]]}})
        check("MPO: WESTERN WILDERNESS refused (MPO EU disc only)", res.get("code") == "bad_rotation", res)
        # a row that nobody chooses (HOST-ONLY), sent or written by a version with another value for it: this version's stays, nothing is refused
        was = R.agent("settings-get", host=1)["settings"]["values"]["host_only"]
        res = R.agent("settings-set", host=1, stdin={"settings": {"values": {"host_only": 1 - was, "ff": 1}}})
        sg = R.agent("settings-get", host=1)
        check("another version's HOST-ONLY: the rest is saved, the row stays", res.get("ok") and sg["settings"]["values"]["host_only"] == was and
              "\nhost_only = %d\n" % was in R.read("etc", "mpohost", "bot1.game"), res)
        text = R.read("etc", "mpohost", "bot1.game")
        with open(R.path("etc", "mpohost", "bot1.game"), "w") as f:
            f.write(text.replace("\nhost_only = %d\n" % was, "\nhost_only = %d\n" % (1 - was)))
        sg = R.agent("settings-get", host=1)
        check("... in the game file of an earlier version: read without a word", sg["settings"]["values"]["host_only"] == was and not [w for w in sg["warnings"] if "host_only" in w], sg["warnings"])
        # the players' plugin (version 23) has every map, HELIPORT and TANKER DECK too: not a word
        with open(R.path("etc", "mpohost", "bot1.game")) as f:
            before = f.read()
        res = R.agent("settings-set", host=1, stdin={"settings": {"rotation": [[1, 0x24], [1, 0x20], [1, 1], [3, 0x24], [1, 0x23]]}})
        both = []
        check("HELIPORT and TANKER DECK in a rotation: saved, no warning", res.get("ok") and [w for w in res["warnings"] if "map_psp" in w] == both, res)
        check("... and read with them", [w for w in R.agent("settings-get", host=1)["warnings"] if "map_psp" in w] == both)
        res = R.agent("settings-set", host=1, stdin={"settings": {"rotation": [[1, 0x20], [1, 0x13]]}})
        check("the plugin's own maps: no such warning", res.get("ok") and not [w for w in res["warnings"] if "map_psp" in w], res)
        with open(R.path("etc", "mpohost", "bot1.game"), "w") as f:
            f.write(before)
        # the servers: a second STUN server, or none
        res = R.agent("network-get")
        check("network: the built-in second STUN servers", (res.get("stun2"), res.get("stun2_port")) == ("stun.sipgate.net, stunserver2025.stunprotocol.org", 3478), res)
        check("... none", R.agent("network-set", stdin={"stun2": ""}).get("stun2") == "" and R.agent("network-get")["stun2"] == "")
        check("... another", R.agent("network-set", stdin={"stun2": "10.0.0.9", "stun2_port": 3479}).get("stun2_port") == 3479 and
              R.agent("network-set", stdin={"stun2": "stun.example.org:3479, 10.0.0.9"}).get("stun2") == "stun.example.org:3479, 10.0.0.9" and
              [R.agent("network-set", stdin={"stun2": x}).get("code") for x in ("a_b", "x;y", 7)] == ["bad_host"] * 3)
        R.agent("network-set", stdin={"stun2": "stun.sipgate.net, stunserver2025.stunprotocol.org", "stun2_port": 3478})
        check("slow players protected unless switched off", res.get("hold_slow") is True and R.agent("network-set", stdin={"hold_slow": False}).get("hold_slow") is False and
              "HOLD_SLOW_PLAYERS=0" in R.read("etc", "mpohost", "server.env") and R.agent("network-set", stdin={"hold_slow": True}).get("hold_slow") is True)
        # the base version (MGO1's sync rule)
        v0 = R.agent("settings-get", host=1)["version"]
        R.agent("settings-set", host=1, stdin={"settings": {"comment": "CHANGED ELSEWHERE"}})
        res = R.agent("settings-set", host=1, stdin={"settings": {"comment": "MINE"}, "base": v0})
        check("settings-set with an old base: settings_changed", res.get("code") == "settings_changed", res)
        res = R.agent("settings-set", host=1, stdin={"settings": {"comment": "MINE"}, "base": v0, "force": True})
        check("settings-set force: written", res.get("ok") and R.agent("settings-get", host=1)["settings"]["comment"] == "MINE", res)
        # hand edits: words, unknown keys, bad values kept as default with a warning
        with open(R.path("etc", "mpohost", "bot1.game"), "a") as f:
            f.write("mode = real combat mode (rc)\nff = NO\nmax_players = 9\nmystery = 1\n")
        sg = R.agent("settings-get", host=1)
        check("hand edit: words read (mode RC, ff NO)", sg["settings"]["values"]["mode"] == 0 and sg["settings"]["values"]["ff"] == 0, sg["settings"]["values"])
        check("hand edit: a bad value and an unknown key are warnings", len([w for w in sg["warnings"] if not w.startswith("@")]) == 2, sg["warnings"])
        check("a ranked room adds nothing either", sg["settings"]["room_comment"] == "MINE", sg["settings"]["room_comment"])
        check("an empty comment: the bot notice", [G.room_comment({"comment": " ", "values": {"mode": m}}) for m in (0, 1)] ==
              ["RANKED GAME WITH BOTS (DOLLS).", "BOTS (DOLLS) FILL THE EMPTY SEATS."])
        ex, w = G.parse_file(open(os.path.join(HOST, "game.ini.example")).read())
        check("host/game.ini.example parses with no warning", not w, w)

        # ---- presets and the server's flags
        for preset, flags in ((0, 0x41A2), (1, 0xD1A2), (2, 0xD02E)):
            s = G.defaults("plus")
            G.apply_preset(s, preset)
            got = G.proxy_settings(s)["common"]["flags"]
            check("preset %d gives server flags 0x%04X [DOC HOSTNET 5.2 / 6.2, PANEL 3]" % (preset, flags), got == flags, hex(got))
        s = G.defaults("plus")
        ps = G.proxy_settings(s)
        check("proxy settings: 16 rounds, plus block", len(ps["games"]) == 16 and ps["plus"]["memberRestrict"] == 1
              and set(ps["ruleSettings"]) == {"dm", "tdm", "cap", "tcap", "range"}, ps)

        # ---- dolls
        d = R.agent("dolls-get", host=1)
        check("dolls-get: the default names (A8, A27), 4 in use, from level 9, AUTO 6 to 10 (A58), ranked floor 5",
              d.get("ok") and d["names"] == [bot(i) for i in range(1, 7)] and d["count"] == 4 and
              d["ranked_floor"] == 5 and (d["level"], d["auto"], d["auto_min"], d["auto_max"]) == (9, True, 6, 10), d)
        u = d["slots"][0]["unit"]
        # without the plausibility table (built from the owner's saves) tools/units draws from its 3
        # generic types (unitgen PLUS_DEFAULT_TYPES): 3 soldiers
        if UNITS:
            check("default unit MPO+: 1 to 4 soldiers, life <= 400, grades <= S3",
                  u and 1 <= len(u["soldiers"]) <= 4 and all(x["life"] <= 400 for x in u["soldiers"]) and
                  all(g in ("S", "S1", "S2", "S3", "A", "B", "C", "D", "E") for x in u["soldiers"] for g in x["grades"].values()), u)
            check("MPO+ unit: different characters", len({x["type"] for x in u["soldiers"]}) == len(u["soldiers"]), u)
        else:
            check("without the private part: no unit, and the rest answers", u is None, u)
        res = R.agent("dolls-set", host=1, stdin={"names": ["FOX_BOT", "OCELOT"], "count": 2, "level": 7})
        check("dolls-set: renamed, the warning for a name without BOT", res.get("ok") and res["renamed"] == [
            [bot(1), "FOX_BOT"], [bot(2), "OCELOT"]] and "@w_doll_name_no_bot|OCELOT" in res["warnings"], res)
        names = json.load(open(R.path("var", "lib", "mpohost", "bot1", "doll_names.json")))
        check("the doll gate's names file (hostnet/names.py form)", names["names"]["1"] == "FOX_BOT" and names["names"]["2"] == "OCELOT", names)
        before = json.load(open(R.path("etc", "mpohost", "bot1.dolls.json")))
        for nm in ("X" * 17, "", "   ", " LEAD", "FOX_BOT", bot(5), "café"):
            res = R.agent("dolls-set", host=1, stdin={"names": ["FOX_BOT", "OCELOT", nm]})
            check("doll name %r refused (doll_name), nothing written" % nm, res.get("code") == "doll_name" and
                  json.load(open(R.path("etc", "mpohost", "bot1.dolls.json"))) == before, res)
        res = R.agent("dolls-set", host=1, stdin={"count": 6})
        check("6 dolls in a room of 6 refused: one seat for a real player... (most 5)", res.get("code") == "doll_count", res)
        res = R.agent("dolls-set", host=1, stdin={"ranked_floor": 2})
        check("ranked floor never below 3", res.get("code") == "ranked_floor", res)
        res = R.agent("doll-set", host=1, stdin={"slot": 2, "level": 3, "auto": False})
        sl = res["slots"][1]
        check("doll-set: slot 2 level 3; the host is ranked (hand edit above): AUTO forced, over the floor 5",
              res.get("ok") and res["ranked"] and sl["level"] == 3 and sl["effective_level"].startswith("AUTO 6-10"), sl)
        R.agent("settings-set", host=1, stdin={"settings": {"values": {"mode": 1}}})
        sl = R.agent("dolls-get", host=1)["slots"][1]
        check("unranked: slot 2 plays at its own level 3", sl["effective_level"] == "3 NORMAL", sl)
        if UNITS:
            res = R.agent("doll-set", host=2, stdin={"slot": 1, "unit": {"seed": 9}})
            u = res["slots"][0]["unit"] if res.get("ok") else None
            check("MPO unit: 4 soldiers, life 210 and S (190 or one grade at A where the type asks it, A29), Athlete Artist "
                  "Quarterback (ball_game_player) Scout (assassin) (A4)",
                  u and len(u["soldiers"]) == 4 and all(x["life"] in (190, 210) for x in u["soldiers"]) and
                  all(set(x["grades"].values()) <= {"S", "A"} and sum(g == "A" for g in x["grades"].values()) <= 1 for x in u["soldiers"]) and
                  all(sorted(x["perks"]) == ["artist", "assassin", "athlete", "ball_game_player"] for x in u["soldiers"]), res)
            for req in ({"count": 5}, {"profile": "godlike"}, {"types": "x"}):
                res = R.agent("doll-set", host=1, stdin={"slot": 1, "unit": req})
                check("unit %s refused (unit)" % req, res.get("code") == "unit", res)
        res = R.agent("doll-add", host=1, stdin={"name": "BOT THREE"})
        check("doll-add: slot 3 named", res.get("ok") and res["slot"] == 3 and res["names"][2] == "BOT THREE", res)
        res = R.agent("doll-remove", host=1, stdin={"slot": 1})
        check("doll-remove slot 1: the others move down", res.get("ok") and res["count"] == 2 and
              res["names"][:2] == ["OCELOT", "BOT THREE"], res.get("names"))
        check("doll-remove: a doll with a default name takes its new slot's, the freed slot is fresh", res["names"][2] ==
              bot(3) and R.agent("doll-set", host=1, stdin={"slot": 2, "name": "BOT THREE"}).get("ok"), res.get("names"))
        res = R.agent("doll-order", host=1, stdin={"slot": 1, "order": "leave"})
        check("doll-order to a doll not running: doll_not_running", res.get("code") == "doll_not_running", res)
        res = R.agent("doll-order", host=1, stdin={"slot": 1, "order": "loadout"})
        check("doll-order loadout refused (weapons come from the save): doll_order", res.get("code") == "doll_order", res)
        res = R.agent("doll-order", host=1, stdin={"slot": 1, "order": "dance"})
        check("doll-order unknown: usage", res.get("code") == "usage", res)
        R.systemctl("start", "mpodoll@1.service")
        os.makedirs(R.path("var", "lib", "mpohost", "doll1", "doll1"), exist_ok=True)
        sent = [R.agent("doll-order", host=1, stdin={"slot": 1, "order": o}).get("sent")
                for o in ("follow SNAKE", "order team blue", "objective")]
        # how an order ended: the brain's own word (status.json brain.said), passed on
        R.write_json({"created": True, "dolls": {"0x6F000001": {"team": 0}}, "real_players": {}}, "var", "lib", "mpohost", "bot1", "run", "proxy", "status.json")
        was = R.systemctl("is-active", "--quiet", "mpohost@1.service")
        R.systemctl("start", "mpohost@1.service")
        stf = R.path("var", "lib", "mpohost", "doll1", "doll1", "status.json")
        st0 = json.load(open(stf)) if os.path.exists(stf) else None
        says = []
        for said in (None, {"kind": "order", "order": "team", "arg": "blue", "note": "changes sides at the next quiet moment", "at": time.time() - 3},
                     {"kind": "side_changed", "from": "red", "to": "blue", "secs": 9.5, "at": time.time() - 60}):
            R.write_json(dict(st0 or {}, brain=dict((st0 or {}).get("brain") or {}, said=said)), "var", "lib", "mpohost", "doll1", "doll1", "status.json")
            says.append(R.agent("dolls-get", host=1)["live"][0]["said"])
        check("dolls-get: how the doll's last order ended, by its brain", says[0] == {} and (says[1].get("kind"), says[1].get("arg"), says[1].get("note")) == (
            "order", "blue", "changes sides at the next quiet moment") and 3 <= says[1]["age"] < 30 and (says[2].get("kind"), says[2].get("from"), says[2].get("to")) == (
            "side_changed", "red", "blue") and 60 <= says[2]["age"] < 90 and "at" not in says[2], says)
        if st0 is None:
            os.unlink(stf)
        else:
            R.write_json(st0, "var", "lib", "mpohost", "doll1", "doll1", "status.json")
        os.unlink(R.path("var", "lib", "mpohost", "bot1", "run", "proxy", "status.json"))
        if was:
            R.systemctl("stop", "mpohost@1.service")
        cmd = R.read("var", "lib", "mpohost", "doll1", "doll1", "command")
        check("doll-order roles written as the brain reads them (order follow SNAKE, order team blue, order objective)",
              sent == ["order follow SNAKE", "order team blue", "order objective"] and cmd.splitlines()[-3:] == sent, (sent, cmd))
        R.systemctl("stop", "mpodoll@1.service")
        # kick is open by disc (config.KICK_DISCS: all six), the white list on MPO+ US alone, the black one on MPO EU, too; names are stored
        # with a warning elsewhere, nothing reaches the brain until the owner's switch is on
        cmdf = R.path("var", "lib", "mpohost", "bot1", "run", "host1", "command")
        lists_json = lambda: json.loads(R.read("var", "lib", "mpohost", "bot1", "lists.json"))      # noqa: E731
        off = {"mode": "off", "black": [], "white": []}
        res = R.agent("lists", host=2)
        check("MPO classic: kick open", res["kick_ok"] is True and res["kick_why"] == "", res)
        env2, lists2 = R.path("etc", "mpohost", "bot2.env"), {}
        t2 = open(env2).read()
        for d in ("ULES00645", "ULUS10202", "ULJM05193"):
            with open(env2, "w") as f:
                f.write(re.sub(r"(?m)^HOST_DISC=.*$", "HOST_DISC=" + d, t2))
            x = R.agent("lists", host=2)
            lists2[d] = (x["kick_ok"], x["lists_ok"], x["white_ok"])
        check("MPO: the black list on the EU disc, the white list on none", lists2 == {
            "ULES00645": (True, True, False), "ULUS10202": (True, False, False), "ULJM05193": (True, False, False)}, lists2)
        with open(env2, "w") as f:
            f.write(re.sub(r"(?m)^HOST_DISC=.*$", "HOST_DISC=ULUS10202", t2))
        envf = R.path("etc", "mpohost", "bot1.env")
        envt = open(envf).read()
        with open(envf, "w") as f:
            f.write(envt.replace("ULUS10290", "ULES01003"))
        res, why = [R.agent(c, host=1, stdin={"on": True}) for c in ("lists-auto", "white-only")], R.agent("lists", host=1)
        check("MPO+ EU: kick open, the automatic lists refused (lists_off)", why["kick_ok"] is True and why["kick_why"] == "" and
              why["lists_ok"] is False and why["white_ok"] is False and [x.get("code") for x in res] == ["lists_off"] * 2, (res, why))
        with open(envf, "w") as f:
            f.write(envt)
        os.makedirs(os.path.dirname(cmdf), exist_ok=True)
        R.systemctl("start", "mpohost@1.service")
        res = [R.agent("kick", host=1, stdin=x) for x in ({"name": "SNAKE"}, {"name": "SNAKE", "now": True}, {"name": R.agent("dolls-get", host=1)["names"][0]})]
        check("MPO+ US: kick NAME and kick-now NAME written, a doll's name refused", [x.get("sent") for x in res[:2]] == [
            True, True] and res[2].get("code") == "kick_doll" and open(cmdf).read().splitlines()[-2:] == [
            "kick SNAKE", "kick-now SNAKE"], res)
        R.systemctl("stop", "mpohost@1.service")
        os.unlink(cmdf)
        res = [R.agent(c, host=2, stdin={"on": True}) for c in ("white-only", "lists-auto")]
        check("both lists refused on MPO US: lists_off", [x.get("code") for x in res] == ["lists_off"] * 2, res)
        with open(env2, "w") as f:
            f.write(t2)
        res = R.agent("list-add", host=1, stdin={"list": "black", "name": "CHEATER"})
        res2 = R.agent("list-add", host=1, stdin={"list": "white", "name": "FRIEND"})
        check("list-add: stored; both lists wait for the owner's switch", res.get("ok") and
              res2.get("ok") and res["warnings"] == ["@w_lists_auto_off"] and res2["warnings"] == ["@w_lists_auto_off"] and
              res2["black"] == ["CHEATER"] and res2["white"] == ["FRIEND"], (res, res2))
        check("nothing for the brain while the switch is off: lists.json off, without names", lists_json() == off, lists_json())
        li, stt = R.agent("lists", host=1), R.agent("status", host=1)
        check("lists and status: kick_ok, lists_ok and white_ok for this disc, lists_auto false", all(
            x.get("ok") and x["kick_ok"] is True and x["kick_why"] == "" and x["lists_ok"] is True and x["white_ok"] is True and
            x["lists_auto"] is False for x in (li, stt)), (li, stt))
        res = R.agent("lists-auto", host=1, stdin={"on": True})
        check("MPO+ US: lists-auto on by the owner, white-only off: the black list acts, the white one is known to the brain", res.get("ok") and
              lists_json() == {"mode": "black", "black": ["CHEATER"], "white": ["FRIEND"]}, lists_json())
        R.agent("lists-auto", host=1, stdin={"on": False})
        # an earlier version's "only = on": not acted on either
        with open(R.path("etc", "mpohost", "bot1.whitelist"), "w") as f:
            f.write("only = on\nFRIEND\n")
        res = R.agent("list-remove", host=1, stdin={"list": "white", "name": "NOBODY"})
        check("an earlier version's white-only on: lists.json still off", res.get("ok") and lists_json() == off, lists_json())

        # kicking proven one day (MPOHOST_TEST_KICK=1): the stored names still eject no one until the owner's switch is on
        R.env["MPOHOST_TEST_KICK"] = "1"
        res = R.agent("list-add", host=1, stdin={"list": "black", "name": "CHEATER2"})
        check("kick_ok, lists-auto off: names stored with w_lists_auto_off, lists.json still off (white-only on, 2 black names)",
              res.get("ok") and res["warnings"] == ["@w_lists_auto_off"] and res["white_only"] and lists_json() == off, (res, lists_json()))
        R.agent("white-only", host=1, stdin={"on": False})
        res = R.agent("lists-auto", host=1, stdin={"on": True})
        lf = lists_json()
        check("lists-auto on by the owner: lists.json mode black with the names", res.get("ok") and res["lists_auto"] is True
              and lf["mode"] == "black" and lf["black"] == ["CHEATER", "CHEATER2"], (res, lf))
        check("lists-auto is each host's own: host 2 still off", R.agent("lists", host=2).get("lists_auto") is False and
              json.loads(R.read("var", "lib", "mpohost", "bot2", "lists.json"))["mode"] == "off")
        R.agent("list-add", host=1, stdin={"list": "white", "name": "CHEATER"})
        R.agent("white-only", host=1, stdin={"on": True})
        lf = lists_json()
        check("white-only on: mode white; a name on both lists may not play", lf["mode"] == "white" and lf["white"] == ["FRIEND"], lf)
        R.agent("white-only", host=1, stdin={"on": False})
        res = R.agent("lists-auto", host=1, stdin={"on": False})
        check("lists-auto off: lists.json off, the names kept", res.get("ok") and lists_json() == off and
              res["black"] == ["CHEATER", "CHEATER2"], (res, lists_json()))
        for ls, nm in (("black", "CHEATER"), ("black", "CHEATER2"), ("white", "CHEATER"), ("white", "FRIEND")):
            res = R.agent("list-remove", host=1, stdin={"list": ls, "name": nm})
        check("lists emptied", res.get("ok") and res["black"] == [] and res["white"] == [], res)
        R.env.pop("MPOHOST_TEST_KICK")

        # ---- the host's own team holds unique characters (template.json `uniques`, units rules 3) and the room admits none
        for f in ("ULUS10290", "ULUS10202"):
            R.write_json({"disc": f, "game": "plus", "teams": {"0": 4}, "max_team": 4, "uniques": {"0": 2, "1": 3}, "rules": 3},
                         "var", "lib", "mpohost", "saves", f, "template.json")
        cur = R.agent("settings-get", host=1)["settings"]
        got = []
        for v in (0, 1):
            r = R.agent("settings-set", host=1, stdin={"settings": dict(cur, values=dict(cur["values"], unique=v))})
            got.append([w for w in r.get("warnings", ["?"]) if w.startswith("@w_unique_team") or w == "?"])
        check("a room without unique characters and 2 of them in the host's team: warned; with them admitted: nothing", got == [["@w_unique_team|2"], []], got)
        for f in ("ULUS10290", "ULUS10202"):
            os.unlink(R.path("var", "lib", "mpohost", "saves", f, "template.json"))

        # ---- how far a start is, from the brain's own word
        R.systemctl("start", "mpohost@1.service")
        w = {"code": "step", "at": "lobbies", "step": "Select Lobby", "n": 9, "of": 17, "words": "on the way: Select Lobby"}
        said = []
        for x in (w, dict(w, code="in_room"), None):
            R.write_json({"brain": {"start": x} if x else {}}, "var", "lib", "mpohost", "bot1", "run", "host1", "status.json")
            said.append(R.agent("status", host=1).get("start"))
        check("status.start: the brain's word while it is on its way, {} in the room and without one", said == [w, {}, {}], said)
        R.systemctl("stop", "mpohost@1.service")

        # ---- the host bot's room orders and its notices
        res = R.agent("host-order", host=1, stdin={"order": "restart-game"})
        check("host-order with the host stopped: host_not_running", res.get("code") == "host_not_running", res)
        R.systemctl("start", "mpohost@1.service")
        os.makedirs(R.path("var", "lib", "mpohost", "bot1", "run", "host1"), exist_ok=True)
        cmdf = R.path("var", "lib", "mpohost", "bot1", "run", "host1", "command")
        res = [R.agent("host-order", host=1, stdin={"order": o}) for o in ("restart-game", "warn SNAKE", "dance", "warn OCELOT")]
        check("host-order: restart-game and warn NAME written; another order and a doll's name refused",
              [x.get("sent") or x.get("code") for x in res] == ["restart-game", "warn SNAKE", "host_order", "kick_doll"] and
              open(cmdf).read().splitlines() == ["restart-game", "warn SNAKE"], res)
        d = R.agent("dolls-set", host=1, stdin={"host_notices": False})
        check("host_notices off: kept and told to the host bot", d.get("ok") and d["host_notices"] is False and
              open(cmdf).read().splitlines()[-1] == "notices off", d.get("error"))
        R.systemctl("stop", "mpohost@1.service")

        # ---- logs and masking
        os.makedirs(R.path("var", "log", "mpohost", "bot1"), exist_ok=True)
        with open(R.path("var", "log", "mpohost", "bot1", "2026-12-15.log"), "w") as f:
            f.write("2026-12-15T04:00:00.000Z I log-in BTHOSTB with Secret12 into room PW12\n")
        lg = R.agent("log", host=1)
        check("log: account, password and room password masked", lg.get("ok") and "Secret12" not in json.dumps(lg) and
              "BTHOSTB" not in json.dumps(lg) and "PW12" not in json.dumps(lg), lg)
        p = subprocess.run([sys.executable, AGENT, "redact"], input="BTHOSTB Secret12 btHOSTb PW12 BTHOSTBX\n", capture_output=True,
                           text=True, env=R.env)
        check("redact: masked (case ignored; an id inside a longer word kept)", p.stdout.strip() == "*** *** *** *** BTHOSTBX", p.stdout)

        # ---- the problem report to send (support-bundle): masked, no save, no disc
        with open(R.path("etc", "mpohost", "blacklist"), "w") as f:
            f.write("SNEAKY99\n")
        with open(R.path("var", "log", "mpohost", "bot1", "2026-12-15.log"), "a") as f:
            f.write("2026-12-15T04:01:00.000Z I real player SNEAKY99 joined from 203.0.113.7 (lobby 127.0.0.20)\n")
        sb = R.agent("support-bundle", stdin={"days": 7})
        import base64 as _b64, io as _io, tarfile as _tar
        texts = {}
        if sb.get("ok"):
            with _tar.open(fileobj=_io.BytesIO(_b64.b64decode(sb["data"]))) as t:
                for m in t.getmembers():
                    texts[m.name] = t.extractfile(m).read().decode("utf-8", "replace")
        # a player who left, seen only in the previous room, a problem report and an order; numbers, a MAC, a folder
        R.write_json({"created": False, "host_id": 101, "real_players": {"70231": {"team": 0, "name": "GONE GUY"}}},
                     "var", "lib", "mpohost", "bot1", "run.prev", "proxy", "status.json")
        with open(R.path("var", "lib", "mpohost", "bot1", "run.prev", "proxy", "events.jsonl"), "w") as f:
            f.write('{"t": 1.0, "event": "real_joined", "id": 70231}\n{"t": 2.0, "event": "real_left", "id": 88123}\n')
        os.makedirs(R.path("var", "log", "mpohost", "crash"), exist_ok=True)
        with open(R.path("var", "log", "mpohost", "crash", "bot1_2026-12-21T10-00-00_lost.txt"), "w") as f:
            f.write('proxy {"created": false, "real_players": {"90777": {"name": "LOST ONE", "team": 1}}}\n')
        # the lobby never told this one's name: the host's brain did (seats/players.json)
        R.write_json({"v": 1, "names": {"71111": "NAMED LATE"}}, "var", "lib", "mpohost", "bot1", "seats", "players.json")
        with open(R.path("var", "log", "mpohost", "bot1", "2026-12-15.log"), "a") as f:
            f.write("2026-12-15T04:02:00.000Z I doll 1: order follow FOLLOWED\n"
                    "2026-12-15T04:02:01.000Z I GONE GUY said hi; real player 70231; user 88123\n"
                    "2026-12-15T04:02:02.000Z I game: NAMED LATE typed hello; kick NAMED LATE: done\n"
                    "2026-12-15T04:02:02.000Z I GONE GUY (70231) from the lobby; 88123 left; 70231.\n"
                    "2026-12-15T04:02:03.000Z I peer 0x00011257, 0x1583b; port 5730; pid 170231; 3.70231 s\n"
                    "2026-12-15T04:03:00.000Z I identity inst 91 mac fa:cb:01:02:03:5b in /home/snake/games, 25088123 bytes\n")
        R.write_json({"names": {"SEEN BEFORE": __import__("time").time() * 1000}, "ids": {"70231": "GONE GUY"}},
                     "var", "lib", "mpohost", "players_seen.json")
        with open(R.path("var", "log", "mpohost", "bot1", "2026-12-15.log"), "a") as f:
            f.write("2026-12-15T04:04:00.000Z I SEEN BEFORE has the last seat\n")
        for p in (("bot1", "run.prev", "host1", "brain"), ("doll1", "doll1", "brain"), ("doll1", "brain.prev")):
            os.makedirs(R.path("var", "lib", "mpohost", *p), exist_ok=True)
            with open(R.path("var", "lib", "mpohost", *p, "decisions.jsonl"), "w") as f:
                f.write('{"t":1.0,"events":[{"kind":"first_sight","name":"GONE GUY","id":70231}]}\n')
        sb = R.agent("support-bundle", stdin={"days": 7})
        texts = {}
        with _tar.open(fileobj=_io.BytesIO(_b64.b64decode(sb.get("data", "")))) as t:
            for m in t.getmembers():
                texts[m.name] = t.extractfile(m).read().decode("utf-8", "replace")
        alltext = "\n".join(texts.values())
        still = [x for x in ("GONE GUY", "NAMED LATE", "LOST ONE", "FOLLOWED", "SEEN BEFORE", "real_players\": {\"70231", "id\": 70231", "player 70231",
                             "88123}", "user 88123", "\"90777\"", "fa:cb:01", "/home/snake", "\"host_id\": 101") if x in alltext]
        check("support-bundle: players who left hidden too (previous room, reports, orders, seen before), numbers, MACs, folders",
              not still and sb["left_out"] == [] and any("reports/bot1_" in n for n in texts), (still, sb.get("left_out"), sorted(texts)))
        rest = alltext.replace("pid 170231", "").replace("3.70231 s", "").replace("25088123 bytes", "")
        check("support-bundle: a player's number hidden wherever it stands, in hexadecimal too; other numbers kept",
              not re.search(r"(?i)70231|88123|0x00011257|0x1583b", rest) and "pid 170231; 3.70231 s" in alltext and "port 5730" in alltext,
              re.findall(r"(?i).{30}(?:70231|88123|11257|1583b).{10}", rest)[:4])
        check("support-bundle: what the bots decided, this game and the one before, the players masked", all("PLAYER-" in texts.get("mpohost_report/state/" + n, "") for n in (
            "bot1/decisions_before.jsonl", "doll1/decisions.jsonl", "doll1/decisions_before.jsonl")), [n for n in texts if "decisions" in n])
        num = re.search(r"said hi; real player (PLAYER-\d+)", alltext)
        check("the same player is the same PLAYER-<k> by name and number; other numbers untouched", num and num.group(1) + " said hi" in alltext
              and "25088123 bytes" in alltext, num and num.group(0))
        check("support-bundle: a .tar.gz with about.json, the settings and the logs (%d files)" % len(texts),
              sb.get("ok") and "mpohost_report/about.json" in texts and "mpohost_report/etc/bot1.game" in texts and
              "mpohost_report/logs/bot1/2026-12-15.log" in texts, sb.get("files"))
        check("support-bundle: account, password, room password, the player's name and the public address masked",
              not any(x in alltext for x in ("BTHOSTB", "Secret12", "PW12", "SNEAKY99", "203.0.113.7")) and
              "PLAYER-1" in alltext and "x.x.x.x" in alltext and "127.0.0.20" in alltext, sb.get("players_masked"))
        check("support-bundle: no save, no disc image, no key in it",
              not any(re.search(r"(SAVEDATA|\.iso$|\.bin$|_key|PARAM\.SFO)", n) for n in texts), sorted(texts))
        R.agent("list-remove", host=1, stdin={"list": "black", "name": "SNEAKY99"})

        # ---- the Game Report names a real player whose name is known
        R.write_json({"names": {"BIG BOSS": 1}, "ids": {"70517": "BIG BOSS", "70518": ""}}, "var", "lib", "mpohost", "players_seen.json")
        px_ev = R.path("var", "lib", "mpohost", "bot1", "run", "proxy", "events.jsonl")
        os.makedirs(os.path.dirname(px_ev), exist_ok=True)
        with open(px_ev, "w") as f:
            f.write('{"t": 1.0, "event": "real_joined", "id": 70517}\n{"t": 2.0, "event": "real_joined", "id": 70518}\n{"t": 3.0, "event": "real_left", "id": 70517}\n')
        got = [(e["type"], e["a"]) for e in R.agent("events", host=1).get("events", []) if e["type"] in ("join", "leave")]
        check("events: joins and leaves by name, by number when it is not known", got == [
            ("join", "BIG BOSS"), ("join", "PLAYER 70518"), ("leave", "BIG BOSS")], got)

        # ---- how many members the server may run
        b = R.agent("sysinfo")["budget"]
        check("sysinfo: the members this server may run, 4 a core at most", b["per_core"] <= 4 and b["owner"] == 0 and
              b["members_max"] == b["plan"] == min(b["cpu_max"], b["mem_max"]), b)
        a = R.agent("members-max", stdin={"value": b["plan"] + 1}) if b["mem_max"] > b["plan"] else None
        check("members-max over the server's plan: taken, with the warning", a is None or a["budget"]["members_max"] == b["plan"] + 1 and
              a["warnings"] == ["@w_members_over|%d|%d|%d" % (b["plan"] + 1, b["plan"], b["cores"])], a)
        a = R.agent("members-max", stdin={"value": b["mem_max"] + 1})
        check("... over the memory: refused", not a["ok"] and a["code"] == "members_mem", a)
        a = R.agent("members-max", stdin={"value": 1})
        check("... under a host and a doll: refused", not a["ok"] and a["code"] == "usage", a)
        a = R.agent("members-max", stdin={"value": "auto"})
        check("... auto: the server's plan again", a["ok"] and a["budget"]["owner"] == 0 and
              a["budget"]["members_max"] == b["plan"] and a["warnings"] == [], a)

        # ---- every command of the contract is answered (none unknown)
        notes = os.path.join(REPO, "docs", "HOSTOPS.md")             # (not in every copy of the repository)
        doc = open(notes).read() if os.path.exists(notes) else ""
        sec = doc[doc.index("## 1. Agent commands"):doc.index("## 2.")] if doc else ""
        cmds = sorted(set(re.findall(r"^\| `([a-z][a-z0-9-]+)`", sec, re.M)) |
                      set(re.findall(r"`([a-z]+-[a-z]+)` W", sec)))
        unknown = []
        for c in cmds:
            if c in ("host-remove", "host-stop", "scheduled-restart", "redact", "schedule-set"):
                continue
            r = R.agent(c, host=1, stdin={})
            if r.get("code") == "unknown_cmd":
                unknown.append(c)
        check("every command of HOSTOPS.md 1 is known to the agent (%d)" % len(cmds), not unknown and (len(cmds) > 30 or not doc), unknown)
        v = R.agent("version")
        check("version: agent build 1.00, max 4 hosts", v.get("agent") == "build 1.00" and v["max_hosts"] == 4, v)
        rm = R.agent("host-remove", host=2)
        check("host-remove: its files gone", rm.get("ok") and not os.path.exists(R.path("etc", "mpohost", "bot2.env")), rm)
    finally:
        R.close()
    return done("test_agent_settings")


if __name__ == "__main__":
    sys.exit(main())
