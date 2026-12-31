#!/bin/bash
# MGO1 Host on the same server (the host program of Metal Gear Online 1: /opt/mgo1host, /etc/mgo1host, services mgo1host@N, mgo1doll@N,
# mgo1doll-manager, mgo1host-restart.timer). Two host programs at once are too much for a small server, and both take UDP 5730 first.
# This script finds MGO1's services, stops them for good, and brings them back. It deletes nothing and writes nothing of MGO1's: its
# accounts, settings, lists and files stay as they are. As root, alone (it needs nothing of MPO Host's):
#   bash mgo1.sh look    what is there; changes nothing
#   bash mgo1.sh stop    stopped now, and not started with the server any more; the list of them is kept in /etc/mpohost/mgo1_stopped
#   bash mgo1.sh start   those of that list as they were before (not while a host of MPO Host runs)
# MPOHOST_MARKS=1: one line for the program instead of the text (the project's notes):
#   look    @mgo1|<none, off, on or stopped>|<hosts running>|<dolls running>|<services started with the server>|<UDP ports>|<MB on the disk>|<version>
#   stop    @mgo1_stopped|<services>        failed: @mgo1_still|<service>
#   start   @mgo1_started|<services>        refused: @mgo1_busy|<MPO hosts running>, @mgo1_nothing
set -u
export LC_ALL=C
ROOT=${MPOHOST_ROOT:-}
SYSTEMCTL=${MPOHOST_SYSTEMCTL:-systemctl}
UNITS=${MPOHOST_SYSTEMD_DIR:-$ROOT/etc/systemd/system}
KEPT=$ROOT/etc/mpohost/mgo1_stopped
say() {   # mark, English text, arguments
    local k=$1 t=$2; shift 2
    if [ "${MPOHOST_MARKS:-0}" = 1 ]; then local IFS='|'; echo "@$k${*:+|$*}"; else echo "$t"; fi
}
units() {   # MGO1's services on this server, in the order they are stopped: what starts others first
    local e n
    for n in mgo1doll-manager.service mgo1host-restart.timer mgo1host.service; do [ -f "$UNITS/$n" ] && echo "$n"; done
    for e in "$ROOT"/etc/mgo1host/bot*.env; do n=$(basename "$e" .env); [ -f "$e" ] && [ -f "$UNITS/mgo1host@.service" ] && echo "mgo1host@${n#bot}.service"; done
    for e in "$ROOT"/etc/mgo1host/doll*.env; do n=$(basename "$e" .env); [ -f "$e" ] && [ -f "$UNITS/mgo1doll@.service" ] && echo "mgo1doll@${n#doll}.service"; done
}
runs() { case "$("$SYSTEMCTL" is-active "$1" 2>/dev/null)" in active|activating|reloading) return 0 ;; esac; return 1; }
boots() { [ "$("$SYSTEMCTL" is-enabled "$1" 2>/dev/null)" = enabled ]; }

case "${1:-}" in
look)
    hosts=0 dolls=0 other=0 boot=0
    for u in $(units); do
        if runs "$u"; then case "$u" in mgo1host@*|mgo1host.service) hosts=$((hosts + 1)) ;; mgo1doll@*) dolls=$((dolls + 1)) ;; *) other=$((other + 1)) ;; esac; fi
        if boots "$u"; then boot=$((boot + 1)); fi
    done
    ports=$(for e in "$ROOT"/etc/mgo1host/bot*.env; do [ -f "$e" ] && { p=$(sed -n 's/^UDP_PORT=\([0-9]*\).*/\1/p' "$e" | tail -n 1); echo "${p:-5730}"; }; done | sort -nu | paste -sd, -)
    mb=$({ du -smc "$ROOT/opt/mgo1host" "$ROOT/var/lib/mgo1host" 2>/dev/null || true; } | tail -n 1 | cut -f1)
    ver=$(head -n 1 "$ROOT/opt/mgo1host/VERSION" 2>/dev/null | tr '|' ' ')
    state=none
    [ -z "$(units)" ] && [ ! -d "$ROOT/opt/mgo1host" ] || state=off
    if [ $((hosts + dolls + other + boot)) -gt 0 ]; then state=on; elif [ "$state" = off ] && [ -s "$KEPT" ]; then state=stopped; fi
    case $state in
        none) t="No MGO1 Host on this server." ;;
        on) t="MGO1 Host is on this server: $hosts of its hosts and $dolls of its dolls run, $boot of its services start with the server; UDP ${ports:-none}, ${mb:-0} MB on the disk." ;;
        off) t="MGO1 Host is on this server and nothing of it runs (${mb:-0} MB on the disk)." ;;
        stopped) t="MGO1 Host is on this server, stopped by this script (${mb:-0} MB on the disk); bash $0 start brings it back." ;;
    esac
    say mgo1 "$t" "$state" "$hosts" "$dolls" "$boot" "$ports" "${mb:-0}" "$ver" ;;
stop)
    list=$(for u in $(units); do a=0; b=0; if runs "$u"; then a=1; fi; if boots "$u"; then b=1; fi; if [ $a$b != 00 ]; then echo "$u $a $b"; fi; done)
    if [ -n "$list" ]; then
        install -d -m 0755 "$(dirname "$KEPT")"
        # (a second stop adds services; those of the first one's list keep their first state)
        { if [ -f "$KEPT" ]; then grep -v '^#' "$KEPT"; fi; echo "$list"; } | awk 'NF == 3 && !($1 in a) { o[++n] = $1; a[$1] = $2; b[$1] = $3 } END { print "# MGO1 services stopped for MPO Host: name, was running, started with the server"; for (i = 1; i <= n; i++) print o[i], a[o[i]], b[o[i]] }' > "$KEPT.new" && mv -f "$KEPT.new" "$KEPT"
    fi
    n=0
    for u in $(echo "$list" | cut -d' ' -f1); do
        "$SYSTEMCTL" disable "$u" >/dev/null 2>&1
        "$SYSTEMCTL" stop "$u" >/dev/null 2>&1
        n=$((n + 1))
    done
    for u in $(units); do      # (a doll the manager started between the two)
        if runs "$u"; then "$SYSTEMCTL" stop "$u" >/dev/null 2>&1; fi
        if runs "$u" || boots "$u"; then say mgo1_still "MGO1's service $u could not be stopped: systemctl status $u" "$u"; exit 1; fi
    done
    say mgo1_stopped "MGO1 Host is stopped ($n services) and does not start with the server any more. Nothing of it was deleted; bash $0 start brings it back." "$n" ;;
start)
    [ -s "$KEPT" ] || { say mgo1_nothing "Nothing to bring back: this script has not stopped MGO1 Host."; exit 1; }
    m=0; for e in "$ROOT"/etc/mpohost/bot*.env; do n=$(basename "$e" .env); if [ -f "$e" ] && runs "mpohost@${n#bot}.service"; then m=$((m + 1)); fi; done
    [ $m = 0 ] || { say mgo1_busy "$m hosts of MPO Host run: stop them first (both programs use the same UDP ports)." "$m"; exit 1; }
    n=0
    while read -r u a b; do
        case "$u" in ''|'#'*) continue ;; mgo1*) ;; *) continue ;; esac
        if [ "$b" = 1 ]; then "$SYSTEMCTL" enable "$u" >/dev/null 2>&1; fi
        if [ "$a" = 1 ]; then "$SYSTEMCTL" start "$u" >/dev/null 2>&1; fi
        n=$((n + 1))
    done < <(tac "$KEPT")
    rm -f "$KEPT"
    say mgo1_started "MGO1 Host is back as it was ($n services)." "$n" ;;
*) sed -n '2,16p' "$0" 2>/dev/null; exit 2 ;;
esac
