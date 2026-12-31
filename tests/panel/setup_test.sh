#!/usr/bin/env bash
# QUICK SETUP as an owner meets it, by the program itself (--quick) against quick_server.sh's server with its users (USERS=1):
# the faults of the project's notes M5, M6, M7 and what was found beside them. As root; needs openssh-server, sudo,
# python3, xvfb. No game, no lobby, nothing outside FOLDER (a private mount namespace holds the test's accounts).
#   setup_test.sh PROGRAM_FOLDER FOLDER [PORT, 2227]
# PROGRAM_FOLDER: the unpacked package (MPO-Host with server.tar.gz beside it).
set -uo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PC=$(cd "${1:?the unpacked program}" && pwd); mkdir -p "${2:?folder}"; W=$(cd "$2" && pwd); PORT=${3:-2227}
S=$W/server R=$S/root FAILS=0 N=0
export HOME=$W/home; mkdir -p "$HOME"
export RPW=Srv-Pass1 APW=RightPw1 APW2=RightPw2 BAD=WrongPw9 LOCK=ROOMLOCK5
check() { N=$((N + 1)); if eval "$2"; then echo "ok    $1"; else echo "FAIL  $1"; FAILS=$((FAILS + 1)); [ -f "${REP:-}" ] && sed "s/^/      | /" "$REP"; fi; }
server() { bash "$HERE/quick_server.sh" stop "$S"; sleep 0.5; env USERS=1 "$@" bash "$HERE/quick_server.sh" start "$S" "$PORT" > "$W/server.log" 2>&1 || { cat "$W/server.log"; echo "no test server"; exit 2; }; }
trap 'bash "$HERE/quick_server.sh" stop "$S"' EXIT
go() {      # name, user, then the program's options: runs GO; its report in $W/<name>/quick_report.txt
    local name=$1 user=$2; shift 2
    rm -rf "${W:?}/$name"
    xvfb-run -a -s "-screen 0 1280x720x24" "$PC/MPO-Host" --size 1280x720 --shots "$W/$name" --quick "$user@127.0.0.1:$PORT" --trust \
        --qs-disc "${DISC:-$S/test.iso}" "$@" > "$W/$name.log" 2>&1
    echo "$?" > "$W/$name.rc"
    REP=$W/$name/quick_report.txt
}
said() { grep -qF -- "$1" "$REP"; }
online() { said "result: ONLINE" && [ "$(cat "$W/$1.rc")" = 0 ]; }
restarts() { grep -cE '^(restart|start)( --[a-z-]+)* mpohost@1' "$S/systemd/asked.log" 2>/dev/null || true; }
agent() { env MPOHOST_ROOT="$R" MPOHOST_SYSTEMCTL="$S/tools/room_systemctl" FAKE_SYSTEMD_STATE="$S/systemd" MPOHOST_SYSTEMD_DIR="$R/etc/systemd/system" "$R/opt/mpohost/mpohost-agent" "$@"; }
account() { sed -n "s/^HOST_ACCOUNT_$1=//p" "$R/etc/mpohost/bot1.env"; }
KEY=$S/owner_key

echo "== every file of the server package arrives, with its mode (a folder with deep files; then server.tar.gz)"
rm -rf "$W/pkg" "$W/unpacked" "$W/plain"; mkdir -p "$W/pkg" "$W/unpacked"
tar -xzf "$PC/server.tar.gz" -C "$W/pkg"
deep=private/nav/stages/mpop/t01a/one/two/three/four/five
mkdir -p "$W/pkg/$deep" "$W/pkg/private/nav/stages/mpop/t01a/tests" "$W/pkg/$(printf 'long%.0s' $(seq 30))"
echo deep > "$W/pkg/$deep/stage.txt"; echo tests > "$W/pkg/private/nav/stages/mpop/t01a/tests/x.txt"
echo long > "$W/pkg/$(printf 'long%.0s' $(seq 30))/a file with spaces and accents é.txt"; : > "$W/pkg/empty"; printf '#!/bin/sh\n' > "$W/pkg/run.me.now"; chmod 755 "$W/pkg/run.me.now"
"$PC/MPO-Host" --pack "$W/pkg" "$W/pkg.tar" && tar -xpf "$W/pkg.tar" -C "$W/unpacked"
modes() { (cd "$1" && find . -type f -printf '%m %s %p\n' | sort -k3); }
check "the stream holds every file, same bytes" "diff -r '$W/pkg' '$W/unpacked'"
check "the same modes" "diff <(modes '$W/pkg') <(modes '$W/unpacked') > '$W/modes.diff' 2>&1"

echo "== root, by key, a start-up file that prints a line; the package folder with deep files (M7, scp, depth)"
# (its install.sh also says what the game program's build says: tools/build/build_host.sh's marks)
{ echo '#!/bin/bash'; echo 'for m in "build|deps" "build_pct|3" "build|compile" "build_pct|42" "built|build 1.00 test" "build|done"; do echo "@mh_$m"; sleep 1; done'
  tail -n +2 "$W/pkg/install.sh"; } > "$W/install.new" && cat "$W/install.new" > "$W/pkg/install.sh"
# (install.sh checks the package against its list, make_package.sh's: written again for the files added here)
(cd "$W/pkg" && find . -type f ! -path ./VERSION ! -path ./MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum) > "$W/manifest" && cat "$W/manifest" > "$W/pkg/MANIFEST.sha256"
server
export MPOHOST_SERVER_DIR=$W/pkg
go root root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
unset MPOHOST_SERVER_DIR
check "ONLINE" "online root"
check "a file 9 folders down is on the server" "[ -f '$R/var/lib/mpohost/nav/stages/mpop/t01a/one/two/three/four/five/stage.txt' ]"
check "a file under a folder named tests too" "[ -f '$R/var/lib/mpohost/nav/stages/mpop/t01a/tests/x.txt' ]"
check "the upload folder is gone" "[ ! -e '$S/home/root/mpohost-install' ]"
check "the build's steps are said in words" "said 'install| Compiling (the longest part).' && said 'install| The game program is ready: build 1.00 test.' && ! grep -q 'mh_' '$REP'"

echo "== the same server again, the same account: its settings and dolls kept, nobody thrown out (M5)"
agent --host 1 settings-set > /dev/null <<< '{"settings": {"name": "MY OWN ROOM", "values": {"dm_time": 15}}}'
agent --host 1 dolls-set > /dev/null <<< '{"count": 2}'
before=$(restarts)
check "(its first start was counted)" "[ '$before' -ge 1 ]"
hosts() { ls "$R"/etc/mpohost/bot*.env | wc -l; }
go same root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online same"
check "not restarted" "[ '$(restarts)' = '$before' ]"
check "no second host made" "[ '$(hosts)' = 1 ]"
check "its room name kept" "agent --host 1 settings-get | grep -q 'MY OWN ROOM'"
check "its 2 dolls kept" "agent --host 1 dolls-get | grep -q '\"count\":2'"

echo "== another account, a real player in the room, the owner says no (M5)"
go no root --key "$KEY" --qs-account GOODACC2 --qs-password-env APW2
check "the new account is on the server" "[ '$(account ID)/$(account PASSWORD)' = GOODACC2/RightPw2 ]"
check "not restarted" "[ '$(restarts)' = '$before' ]"
check "said so" "said 'Not restarted. It uses what you typed at its next start.'"

echo "== a password lock for that host, the owner says yes"
go yes root --key "$KEY" --qs-account GOODACC2 --qs-password-env APW2 --qs-room-password-env LOCK --qs-yes
check "ONLINE" "online yes"
check "the lock is in its settings" "grep -q 'ROOMLOCK5' '$R/etc/mpohost/bot1.game'"
check "restarted once" "[ '$(restarts)' = '$((before + 1))' ]"
check "still one host" "[ '$(hosts)' = 1 ]"
check "its room name still kept" "agent --host 1 settings-get | grep -q 'MY OWN ROOM'"

echo "== a password lock the game cannot take: refused before anything is sent"
LONG=ABCDEFGHIJKLMNOP go long root --key "$KEY" --qs-account GOODACC2 --qs-password-env APW2 --qs-room-password-env LONG
check "16 characters: refused, in words" "[ \"\$(cat '$W/long.rc')\" != 0 ] && grep -q 'qs-room-password-env: ' '$W/long.log'"
check "the server's lock is untouched" "grep -q 'ROOMLOCK5' '$R/etc/mpohost/bot1.game'"

echo "== a mistyped account on a new server, then GO AGAIN with the right one (M5): stopped at SaveMGO's first refusal"
server
go again root --key "$KEY" --qs-account WRONGACC1 --qs-password-env BAD --qs-online-wait 600 --qs-again 1 --qs-account2 GOODACC3 --qs-password2-env APW
check "the first GO stops at the last step, with SaveMGO's answer" "said 'online: FAILED  SaveMGO refused the host'"
# (the seconds are those of both GOs together, installation included: 177 on a loaded machine. The long wait alone would be 600)
check "not after its long wait" "[ \"\$(sed -n 's/^seconds: //p' '$REP' | tail -n 1)\" -lt 400 ]"
check "GO AGAIN: ONLINE (the old refusal, still shown for a moment, does not stop it)" "online again"
check "with the account typed again" "[ '$(account ID)/$(account PASSWORD)' = GOODACC3/RightPw1 ]"

echo "== the server runs an older package: asked with a player in the room, updated on yes, left alone once it is the same"
mine=$(cat "$PC/server.version")
check "the program knows its package, with a hash" "[ \"\$(tar -xzOf '$PC/server.tar.gz' ./VERSION | head -n 1)\" = '$mine' ] && grep -qE ' [0-9a-f]{12}$' '$PC/server.version'"
check "the server says the same one" "[ \"\$(cat '$R/opt/mpohost/PACKAGE')\" = '$mine' ]"
echo "build 1.00 source 000000000000" > "$R/opt/mpohost/PACKAGE"
restarts > /dev/null; systemctl_room() { env MPOHOST_ROOT="$R" FAKE_SYSTEMD_STATE="$S/systemd" MPOHOST_SYSTEMD_DIR="$R/etc/systemd/system" "$S/tools/room_systemctl" "$@"; }
systemctl_room restart mpohost@1        # (a real player is there from the second start on)
go oldno root --key "$KEY" --qs-account GOODACC3 --qs-password-env APW
check "no: not updated, and said" "said 'install: DONE  Already installed, an older one' && grep -q 000000000000 '$R/opt/mpohost/PACKAGE'"
go oldyes root --key "$KEY" --qs-account GOODACC3 --qs-password-env APW --qs-yes
check "yes: updated" "online oldyes && [ \"\$(cat '$R/opt/mpohost/PACKAGE')\" = '$mine' ]"
check "its account and its host kept" "[ '$(account ID)' = GOODACC3 ] && [ '$(hosts)' = 1 ]"
go oldsame root --key "$KEY" --qs-account GOODACC3 --qs-password-env APW --qs-yes
check "the same package: nothing sent" "online oldsame && said 'install: DONE  Already installed.' && ! grep -q '^install| ' '$REP'"

echo "== a step after the host fails, then GO AGAIN: it goes on with that host (it lost the host's number)"
server NO_SAVE=1
# (the save comes long after the save's step and before GO AGAIN, on a busy machine too: 20 s were too few there)
( while [ ! -f "$R/etc/mpohost/bot1.env" ]; do sleep 0.2; done; sleep 90; mkdir -p "$R/var/lib/mpohost/saves/ULUS10290"
  echo '{"disc": "ULUS10290", "game": "plus", "teams": {"1": 4}, "max_team": 4, "template": "0", "t": 0}' > "$R/var/lib/mpohost/saves/ULUS10290/template.json" ) &
go number root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW --qs-again 150
wait
check "the first GO fails at the save" "said 'save: FAILED'"
check "GO AGAIN: ONLINE" "online number"
DOLLS=$([ "$(nproc)" = 1 ] && echo 3 || echo 4)          # (quick.cpp, QS_DOLLS)
check "$DOLLS dolls on host 1" "agent --host 1 dolls-get | grep -q '\"count\":$DOLLS'"

echo "== the install fails (the program without its server.tar.gz), the file comes, GO AGAIN: it tries again (it showed the old failure for ever)"
server
rm -rf "$W/nopkg"; mkdir "$W/nopkg"; cp "$PC/MPO-Host" "$W/nopkg/"
( while ! grep -q Accepted "$S/sshd.log" 2>/dev/null; do sleep 0.2; done; sleep 10; cp "$PC"/server.tar.gz "$PC"/server.version "$W/nopkg/" ) &
PC=$W/nopkg go later root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW --qs-again 25
wait
check "the first GO fails at the install, in words" "said 'install: FAILED  The server program (server.tar.gz) is not next to MPO Host'"
check "GO AGAIN: ONLINE" "online later"

echo "== ubuntu, sudo without a password, by key; server.tar.gz (M6); a disc image in .cso"
server
python3 "$HERE/test_image.py" --cso "$S/test.iso" "$W/test.cso"
DISC=$W/test.cso go ubuntu ubuntu --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online ubuntu"
check "the .cso arrived as the plain .iso the server reads" "cmp '$S/test.iso' '$R/var/lib/mpohost/discs/ULUS10290.iso' && ! cmp -s '$S/test.iso' '$W/test.cso'"
check "installed by root" "[ \"\$(stat -c %u '$R/opt/mpohost/mpohost-agent')\" = 0 ] && [ \"\$(stat -c %a:%u '$R/etc/mpohost/bot1.env')\" = 600:0 ]"
check "the upload folder is gone" "[ ! -e '$S/home/ubuntu/mpohost-install' ]"

echo "== debian, sudo asks for the password, signed in with it (M6)"
server
go debian debian --password-env RPW --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online debian"
check "the password is in no file of the server" "! grep -rqF 'Srv-Pass1' '$R' '$S/home' '$S/systemd'"

echo "== debian by key: without its password, then with it"
server
go nopw debian --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "refused at the sign-in, in words" "said 'sign-in: FAILED  Signed in as debian, but sudo asks for this user'"
go keypw debian --key "$KEY" --password-env RPW --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online keypw"

echo "== a new server whose password must be changed at the first sign-in (Hetzner's e-mailed one): done by the program"
server
go fresh fresh --password-env RPW --qs-account GOODACC1 --qs-password-env APW --qs-again 2
check "the first GO says that a new password is wanted" "said 'sign-in: FAILED  The password is right, but the server wants a new one first'"
check "GO AGAIN, with the one proposed: ONLINE" "online fresh"
check "the server's password is another one now" "[ \"\$(awk -F: '\$1 == \"fresh\" {print (\$3 > 0)}' '$S/etc/shadow')\" = 1 ] && ! grep -qF \"\$(awk -F: '\$1 == \"debian\" {print \$2}' '$S/etc/shadow')\" <(grep '^fresh:' '$S/etc/shadow')"

echo "== a wrong password, a user without sudo"
go badpw debian --password-env BAD --qs-account GOODACC1 --qs-password-env APW
check "a wrong password: refused, as the sign-in's" "said 'sign-in: FAILED  The server refused the sign-in'"
go nosudo nosudo --password-env RPW --qs-account GOODACC1 --qs-password-env APW
check "no sudo: refused at the sign-in, in words" "said 'sign-in: FAILED  Signed in as nosudo, but sudo refuses'"

echo "== a port that answers but is not SSH: the setup ends, in words (it waited for ever)"
python3 -c '
import socket, sys
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(8)
while True:
    c, _ = s.accept(); c.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n"); c.close()' $((PORT + 1)) & web=$!
PORT=$((PORT + 1)) go notssh root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
kill $web
check "it fails at the connection or the sign-in" "grep -qE '^(connect|sign-in): FAILED  .' '$REP'"
check "within three minutes" "[ \"\$(sed -n 's/^seconds: //p' '$REP' | tail -n 1)\" -lt 180 ]"

echo "== a Linux the game program was not tested on: a word, and the installation goes on; one that is not supported: refused, nothing sent"
server OTHER_OS='debian 12'
go os root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online os"
check "said in the installation's lines" "said 'System debian 12: the game program was only tested on Ubuntu 24.04.'"
server OTHER_OS='fedora 41'
go refused root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "Fedora: refused in words" "said 'install: FAILED  This server runs fedora 41. MPO Host needs Ubuntu 24.04.'"
check "nothing sent, nothing installed" "! said 'Sending' && [ ! -e '$R/opt/mpohost/PACKAGE' ]"

echo "== SaveMGO does not answer at the last step (45 s, longer than the step's own wait): a wait, not a failed setup"
server
go away root --key "$KEY" --qs-account AWAYACC1 --qs-password-env APW --qs-online-wait 20
check "ONLINE once SaveMGO is back" "online away"

echo "== the server's settings table is of another version, a fixed row has another value: the settings are taken all the same"
rm -rf "$W/pkgt"; mkdir -p "$W/pkgt"; tar -xzf "$PC/server.tar.gz" -C "$W/pkgt"
sed -i '/key="host_only"/s/default=1/default=0/' "$W/pkgt/mpohostlib/settings_table.py"
(cd "$W/pkgt" && find . -type f ! -path ./VERSION ! -path ./MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum) > "$W/manifest" && cat "$W/manifest" > "$W/pkgt/MANIFEST.sha256"
check "(the row was changed)" "grep -q 'key=\"host_only\".*default=0' '$W/pkgt/mpohostlib/settings_table.py'"
server
MPOHOST_SERVER_DIR=$W/pkgt go table root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "ONLINE" "online table"

echo "== MGO1 Host runs on that server: the owner is asked before anything is sent"
rm -rf "$W/pkgm"; mkdir -p "$W/pkgm"; tar -xzf "$PC/server.tar.gz" -C "$W/pkgm"
printf '%s\n' '#!/bin/bash' '[ "$1" = look ] && echo "@mgo1|on|2|3|3|5730,5731|2310|build 1.02 test"; exit 0' > "$W/pkgm/mgo1.sh"      # (a stand-in: the look only)
(cd "$W/pkgm" && find . -type f ! -path ./VERSION ! -path ./MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum) > "$W/manifest" && cat "$W/manifest" > "$W/pkgm/MANIFEST.sha256"
server
MPOHOST_SERVER_DIR=$W/pkgm go mgo1no root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
check "no: it stops there, in words" "said 'install: FAILED  Nothing was sent: MGO1 Host goes on running on this server.'"
check "nothing sent" "! said 'Sending' && [ ! -e '$R/opt/mpohost/PACKAGE' ]"
MPOHOST_SERVER_DIR=$W/pkgm go mgo1yes root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW --qs-yes
check "yes: installed, ONLINE" "online mgo1yes"

echo "== a second game on a server with a host: its disc is not there yet, a player is in the room (A50)"
server
go game1 root --key "$KEY" --qs-account GOODACC1 --qs-password-env APW
python3 "$HERE/test_image.py" ULUS10202 "$W/mpo.iso" 8; mkdir -p "$R/var/lib/mpohost/saves/ULUS10202"
echo '{"disc": "ULUS10202", "game": "mpo", "teams": {"1": 4}, "max_team": 4, "template": "0", "t": 0}' > "$R/var/lib/mpohost/saves/ULUS10202/template.json"
systemctl_room restart mpohost@1        # (a real player is there from the second start on)
DISC=$W/mpo.iso go game2no root --key "$KEY" --qs-game mpo --qs-account GOODACC2 --qs-password-env APW2
check "no: it stops there, in words, and no host without a disc is made" "said 'install: FAILED  This game' && [ \"\$(hosts)\" = 1 ]"
DISC=$W/mpo.iso go game2yes root --key "$KEY" --qs-game mpo --qs-account GOODACC2 --qs-password-env APW2 --qs-yes
check "yes: the disc is sent, ONLINE" "online game2yes && said 'Sending discs/ULUS10202.iso'"
check "both discs, two hosts" "[ -f '$R/var/lib/mpohost/discs/ULUS10290.iso' ] && [ -f '$R/var/lib/mpohost/discs/ULUS10202.iso' ] && [ \"\$(hosts)\" = 2 ]"

echo "== no message of the server side is shown as a bare code"
check "every line of the installations has words" "! grep -hE 'install\| i[a-z]_[a-z_]+' '$W'/*/quick_report.txt"

echo "setup_test: $N checks, $FAILS failed"
[ "$FAILS" = 0 ]
