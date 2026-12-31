#!/bin/bash
# One doll of MPO Host (the project's notes): a game instance with its brain, a player of its host's room with no SaveMGO
# account (mpohost-run doll <n>). Started and stopped by mpodoll-manager through systemd (mpodoll@<n>.service) with
# /etc/mpohost/server.env and, if there, /etc/mpohost/doll<n>.env (per-doll overrides: DOLL_GRAPHICS, DOLL_EXTRA_ARGS).
# Exit 3: out of soldiers (it left the room at the round's end); the manager brings it back after the battle with its
# unit restored from its template save. Exit 4: ejected from the room: its seat stays empty until the owner brings it back
# (doll-order join). Exit 5: its game crashed or its runtime gave up: the manager starts it fresh on its other UDP port
# (at once; a growing pause while it keeps crashing). systemd starts none of the three again (RestartPreventExitStatus=3 4 5).
set -u
DOLL=${DOLL:-1}
case "$DOLL" in [1-9]|1[0-9]|2[0-4]) ;; *) echo "mpodoll: DOLL must be 1 to 24"; exit 1 ;; esac
HOME_DIR=${HOME_DIR:-/opt/mpohost}
export MPOHOST_HOME_DIR=$HOME_DIR
STOPPED=0
trap 'STOPPED=1; [ -n "${CHILD:-}" ] && kill -TERM "$CHILD" 2>/dev/null' TERM INT
python3 "$HOME_DIR/mpohost-run" doll "$DOLL" &
CHILD=$!
wait "$CHILD"; RC=$?
if [ "$STOPPED" = 1 ]; then wait "$CHILD" 2>/dev/null; "$HOME_DIR/mpolog" --source "doll$DOLL" --note "mpodoll: stopped (the manager or the program)"; exit 0; fi
exit "$RC"
