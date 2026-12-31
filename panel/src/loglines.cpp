// loglines.h. The texts looked for are the server side's own sentences: tests/panel/check_log_words.py reads them out of this file and
// looks for each in host/, so that a sentence changed there is seen, and runs real lines through --log-words.
#include "loglines.h"
#include "i18n.h"
#include <cctype>
#include <cstring>
#include <utility>

static bool Has(const std::string& t, const char* what) { return t.find(what) != std::string::npos; }
static bool Starts(const std::string& t, const char* what) { return t.compare(0, strlen(what), what) == 0; }
static std::string Between(const std::string& t, const char* a, const char* b) {
    size_t p = t.find(a);
    if (p == std::string::npos) return {};
    p += strlen(a);
    const size_t e = *b ? t.find(b, p) : std::string::npos;
    std::string s = t.substr(p, e == std::string::npos ? std::string::npos : e - p);
    for (char& c : s) if (c == '|') c = ' ';
    return s;
}
static std::string Number(const std::string& t, const char* after) {
    std::string n;
    size_t p = t.find(after);
    if (p != std::string::npos) for (p += strlen(after); p < t.size() && isdigit((unsigned char)t[p]); ++p) n += t[p];
    return n;
}
// a code in words when the program has them, else as it is
static std::string Word(const char* prefix, const std::string& code) { return HasKey((prefix + code).c_str()) ? "@" + (prefix + code) : code; }
// "<who>|<why it left>": why: a code of the doll manager's, "<code>_forced" when the server ended it
static std::string Left(const std::string& who, std::string why) {
    const bool forced = why.size() > 7 && why.compare(why.size() - 7, 7, "_forced") == 0;
    if (forced) why.resize(why.size() - 7);
    return "@ev_doll_leave|" + who + "|" + (forced ? "@evw_forced|" : "") + Word("evw_", why);
}

// "mpohost: ..." (mpohost-run, mpohost.sh)
static std::string Host(const std::string& t) {
    if (Has(t, " (instance ") && Has(t, " preset; program ")) {
        // "host 1, plus ULUS10290, UDP 5730 (instance 1), unranked (VR) room, DEATHMATCH, CUSTOMIZE preset; program ..."
        std::string what = Between(t, ", ", " (instance ");
        if (Starts(what, "plus ")) what = "MPO+ " + what.substr(5);
        else if (Starts(what, "mpo ")) what = "MPO " + what.substr(4);
        return "@lg_start|" + what + ", " + Between(t, " room, ", ",");
    }
    if (Starts(t, "stopped (its service was stopped)")) return "@lg_stop";
    if (Has(t, "\" on the lobby (")) return (Has(t, "(ranked, Real Combat") ? "@ev_room_ranked|" : "@ev_room_unranked|") + Between(t, "room \"", "\" on the lobby (");
    if (Has(t, "the room has the game file's settings")) return "@lg_settings_ok";
    if (Has(t, "starts in a row ended early")) return "@st_waiting|" + Number(t, "the next one in ");
    if (Has(t, "SaveMGO refused the log-in of its account")) {
        std::string code = Between(t, "its account (", ":");
        for (char& c : code) c = (char)toupper((unsigned char)c);
        return (Has(t, "the host waits for its owner") ? "@ev_login_stopped|" : "@ev_login_again|") + code;
    }
    if (Has(t, "the room was made with other settings than the game file")) return "-";      // (the Game Report's settings_wrong names the rows)
    if (Has(t, "is open: players can reach it")) return "@lg_port_open|" + Number(t, "UDP ");
    if (Has(t, "could not be tested (the STUN server")) return "@st_port_unknown|" + Number(t, "UDP ");
    if (Has(t, " is in use by another program: no room")) return "@ev_port_used|" + Number(t, "UDP ");
    if (Has(t, " belongs to another program on this server: ")) return "@lg_port_owner|" + Number(t, "UDP ") + "|" + Between(t, " belongs to another program on this server: ", " (process ");
    if (Has(t, "its game's own port test ended badly")) return (Has(t, "though the port was found open") ? "@st_port_game|" : "@ev_port_closed|") + Number(t, "(UDP ");
    if (Has(t, "players cannot reach UDP ")) return "@ev_port_closed|" + Number(t, "UDP ");
    if (Has(t, " has no SaveMGO account (")) return "@st_no_account";
    if (Has(t, " has no disc (")) return "@st_no_disc";
    // the custom maps (mpohostlib/stages.py)
    if (Has(t, "downloading the custom maps from SaveMGO, about ")) return "@st_maps_load|" + Number(t, "about ");
    if (Has(t, "the custom maps are here: ")) return "@st_maps_here|" + Between(t, "are here: ", " MB");
    if (Has(t, "the custom maps are not all here yet: ")) return "@w_maps_late";
    if (Has(t, "SaveMGO does not give us the custom maps (")) return "@w_maps_refused";
    if (Has(t, "the custom maps' server cannot be reached (")) return "@w_maps_unreachable";
    if (Has(t, ": the dolls' way through it was made here in ")) return "@st_map_made|" + Between(t, "a new version of ", ": the dolls'");
    if (Has(t, ": its way for the dolls could not be made (")) return "@w_map_nomesh|" + Between(t, "a new version of ", ": its way");
    if (Has(t, "none of the rotation's maps can be played yet: no room is made")) return "@st_no_map";
    if (Has(t, " is left out of this room's rotation: ")) {
        // "[host 1: ]AIRPORT is left out of this room's rotation: <why>"
        std::string map = t.substr(0, t.find(" is left out of this room's rotation: "));
        if (const size_t c = map.rfind(": "); c != std::string::npos) map = map.substr(c + 2);
        const std::string why = Between(t, " room's rotation: ", "");
        return "@w_map_out|" + map + "|" + (Has(why, "SaveMGO does not have it") ? "@mo_not_listed" : Has(why, "not all of its files are here") ? "@mo_incomplete" :
                                            Has(why, "its files are not here") ? "@mo_no_set" : Has(why, "the dolls have no way through this version of it") ? "@mo_no_mesh" : Has(why, "plays the disc's maps only") ? "@mo_no_part" : why);
    }
    if (Has(t, "the host bot ended its room in ")) return "@ev_host_left|" + Number(t, " s (");
    if (Has(t, "forced leave: the host bot was told to leave")) return "@ev_host_forced|" + Number(t, "its game is stopped (");
    if (Starts(t, "kick ")) {                      // "kick NAME: <end> (why)"
        const std::string rest = Between(t, "kick ", "");
        for (size_t c = rest.find(": "); c != std::string::npos; c = rest.find(": ", c + 1)) {
            std::string end = rest.substr(c + 2);
            end = end.substr(0, end.find(' '));
            if (end == "done") return "@ev_kick|" + rest.substr(0, c);
            if (HasKey(("evk_" + end).c_str())) return "@ev_kick_result|" + rest.substr(0, c) + "|@evk_" + end;
        }
        return {};
    }
    // mpohost.sh's words for how a run ended
    if ((Starts(t, "its room was lost (none for ") && Has(t, "; a new room")) || Starts(t, "the lobby proxy ended (the lobby connection with it)")) return "@lg_room_lost";
    if (Starts(t, "the room ended (a restart was asked)") || Starts(t, "its game ended a stalled battle; a new room")) return "@lg_new_room";
    if (Starts(t, "no room of its own in time")) return "@lg_no_room";
    if (Starts(t, "the game instance failed; it starts again") || Starts(t, "ended by signal ") || Starts(t, "ended with code ")) return "@lg_again";
    if (Starts(t, "the host waits for the owner (above)")) return "@lg_waits_owner";
    // said by the line before
    for (const char* s : {"a setting is missing (above)", "players cannot reach its port (above)", "SaveMGO refused the log-in (above)", "its room had other settings than the game file"})
        if (Starts(t, s)) return "-";
    for (const char* s : {"the game instance's runtime ended with ", "its room was lost (none for ", "the lobby proxy ended (", "its game ended a stalled battle: a new room", "its game has no room any more ("})
        if (Has(t, s)) return "-";
    return {};
}

// "bot 1: ..." (mpodoll-manager)
static std::string Dolls(const std::string& t) {
    if (Starts(t, "dolls waiting: ")) {
        static const std::pair<const char*, const char*> kWhy[] = {{" has no room yet", "@dw_not_hosting"}, {" is stopped", "@dw_host_stopped"}, {"no real player in the room (dolls never play a round alone)", "@dw_no_player"},
            {" ejected from the room: the seat stays empty", "@dw_ejected"}, {": the unit does not fit the room", "@dw_unit"}, {" members, the owner's limit is ", "@dw_server_full"}, {" members, it may run ", "@dw_server_full"}, {": its disc image ", "@dw_no_disc"},
            {": the dolls have no lobby", "@dw_gate_off"}, {" kept free: room for ", "@dw_seats"}};
        for (const auto& [text, key] : kWhy) if (Has(t, text)) return key;
        return "-";
    }
    if (Has(t, " of real time: the server cannot keep up with ")) return "@pace_slow|" + Number(t, " runs at ");
    if (Has(t, "the room keeps real time again")) return "@pace_ok";
    if (!Starts(t, "doll ")) return {};
    const std::string name = Between(t, "doll ", " (slot ");
    if (Has(t, " starts: level ")) return "@ev_doll_join|" + name;
    if (Has(t, " stays out: its unit does not fit the room: ")) return "@dw_unit";
    if (Has(t, " runs but ")) return Left(name, "astray");
    if (Has(t, " is now called ")) return "@ev_rename|" + Between(t, "doll ", " is now called ") + "|" + Between(t, " is now called ", ": it leaves");
    for (const char* s : {" stopped (", " ended by itself ("}) if (Has(t, s)) return Left(Between(t, "doll ", s), Between(t, s, ")"));
    return "-";                                    // (a leave under way, a level: the lines above say the rest)
}

// "mpodoll: ..." (a doll's own log)
static std::string Doll(const std::string& t) {
    const std::string name = Between(t, "\"", "\"");
    if (Has(t, " (host ") && Has(t, ", level ") && Has(t, ", team ")) return "@ev_doll_join|" + name;
    if (Has(t, " left the room on its order (")) return Left(name, Between(t, " left the room on its order (", ";"));
    if (Has(t, " left the room on its seat signal (")) { const std::string why = Between(t, " left the room on its seat signal (", ")"); return Left(name, why == "room ended" ? "room_ended" : why); }
    if (Has(t, " is out of soldiers: it left the room")) return Left(name, "out_of_soldiers");
    if (Has(t, " was ejected from the room (")) return Left(name, "ejected");
    if (Has(t, " is not in the room any more (")) return Left(name, "astray");
    if (Has(t, "its unit does not fit the room (")) return "@dw_unit";
    if (Has(t, "its game crashed") || Has(t, ": the game instance's runtime ended with ")) return Left("DOLL " + Number(t, "doll "), "crash");
    if (Starts(t, "stopped (the manager or the program)")) return "-";
    if (Has(t, ": its unit ")) return "-";
    return {};
}

std::string LogKey(const std::string& line) {
    if (line.empty() || line[0] == '@') return line;
    if (Starts(line, "mpohost: ")) {
        std::string t = line.substr(9);
        // "host 1: " taken off (the log is that host's)
        if (Starts(t, "host ")) { const size_t c = t.find(": "); if (c != std::string::npos && c < 9 && !Number(t, "host ").empty()) t.erase(0, c + 2); }
        return Host(t);
    }
    if (Starts(line, "bot ")) { const size_t c = line.find(": "); return c != std::string::npos && c < 8 ? Dolls(line.substr(c + 2)) : std::string(); }
    if (Starts(line, "mpodoll: ")) return Doll(line.substr(9));
    return {};
}
