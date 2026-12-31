#!/bin/bash
# One host bot of MPO Host (the project's notes): its doll gate, its lobby proxy and its game instance making a room from
# its game file, watched (mpohost-run host <N>). Started by systemd (mpohost@<N>.service) with /etc/mpohost/server.env
# and /etc/mpohost/bot<N>.env; ends when the room ends or fails, and the service starts a new one. Starts that end early
# (a missing setting, a room that ends in its first 10 minutes for another reason than a restart) wait longer each time
# (30, 60 ... 600 s), as MGO1 Host's mgo1host.sh: this script writes when the next start may come (.next_start), the wait
# is the unit's ExecStartPre.
set -u
BOT=${BOT:-1}
case "$BOT" in [1-4]) ;; *) echo "mpohost: BOT must be 1 to 4"; exit 1 ;; esac
HOME_DIR=${HOME_DIR:-/opt/mpohost}
STATE=${STATE_DIR:-/var/lib/mpohost/bot$BOT}
export MPOHOST_HOME_DIR=$HOME_DIR
say() { "$HOME_DIR/mpolog" --source "bot$BOT" --note "$1" --level "${2:-I}" 2>/dev/null || echo "$1"; }
QUICK=$STATE/.quick_ends
early_end() {
    mkdir -p "$STATE" 2>/dev/null
    N=$(( 10#0$(tr -cd 0-9 < "$QUICK" 2>/dev/null | head -c 6) + 1 ))
    P=$(( (N - 1) * 30 )); [ "$P" -gt 600 ] && P=600
    echo "$N" > "$QUICK" 2>/dev/null
    [ "$P" -gt 0 ] || return 0
    echo $(( $(date +%s) + P )) > "$STATE/.next_start" 2>/dev/null
    say "mpohost: $N starts in a row ended early: the next one in $P s" W
}
lasted() { rm -f "$QUICK" "$STATE/.next_start" 2>/dev/null; }
mkdir -p "$STATE" "$STATE/events" 2>/dev/null
# the account is typed on the game's keyboard: capitals and digits (MPO accounts), the password letters and digits
for v in "${HOST_ACCOUNT_ID:-}" "${HOST_ACCOUNT_PASSWORD:-}"; do
    case "$v" in *[!A-Za-z0-9]*) say "mpohost: HOST_ACCOUNT_ID / HOST_ACCOUNT_PASSWORD may only hold letters and digits (/etc/mpohost/bot$BOT.env)" E
                                 early_end; exit 1 ;; esac
done
STOPPED=0
trap 'STOPPED=1; [ -n "${CHILD:-}" ] && kill -TERM "$CHILD" 2>/dev/null' TERM INT
python3 "$HOME_DIR/mpohost-run" host "$BOT" &
CHILD=$!
wait "$CHILD"; RC=$?
# a TERM during wait: wait for the child's own end
if [ "$STOPPED" = 1 ]; then wait "$CHILD" 2>/dev/null; lasted; say "mpohost: stopped (its service was stopped)"; exit 0; fi
case "$RC" in
    0) say "mpohost: the room ended (a restart was asked); a new room" ;;
    1) say "mpohost: a setting is missing (above); it starts again later" E ;;
    2) say "mpohost: its room was lost (none for 30 s); a new room" W ;;
    3) say "mpohost: no room of its own in time (the log-in or the lobby); it starts again" W ;;
    4) say "mpohost: its game ended a stalled battle; a new room" ;;
    5) say "mpohost: the custom maps are here; a new room with them" ;;
    6) say "mpohost: the lobby proxy ended (the lobby connection with it); a new room" W ;;
    7) say "mpohost: its room had other settings than the game file and was closed; a new room" E ;;
    8) say "mpohost: the host waits for the owner (above): correct it, then start the host again" E; lasted; exit 8 ;;
    9) say "mpohost: players cannot reach its port (above); it tries again later" E ;;
    10) say "mpohost: SaveMGO refused the log-in (above); it tries again" E ;;
    70) say "mpohost: the game instance failed; it starts again" E ;;
    *) if [ "$RC" -gt 128 ]; then say "mpohost: ended by signal $((RC - 128)); it starts again" E
       else say "mpohost: ended with code $RC; it starts again" E; fi ;;
esac
if [ "$RC" != 0 ] && [ "$RC" != 4 ] && [ "$RC" != 5 ] && [ "$SECONDS" -lt "${MPOHOST_QUICK_SECONDS:-600}" ]; then early_end; else lasted; fi
exit "$RC"
