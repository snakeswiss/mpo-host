#!/usr/bin/env bash
# A test server for the program's --quick and --live, without a game: this repository's server side installed by the
# program itself into a folder (MPOHOST_ROOT), behind an sshd of its own (root, a key made here), systemctl and the room
# replaced by room_systemctl. QUICK SETUP goes through all its steps to ONLINE; no lobby, no emulator, no disc.
#   quick_server.sh start FOLDER [PORT, 2226] [LISTEN ADDRESS, 127.0.0.1]   as root; needs openssh-server and python3
#   quick_server.sh stop FOLDER
# USERS=1 (setup_test.sh): the server is a small world of its own (a private mount namespace: this machine's accounts are
# not touched) with the users a rented server may give, password Srv-Pass1: root, ubuntu (sudo without a password), debian
# (sudo asks for it), nosudo (may not use sudo), fresh (its password must be changed at the first sign-in); their start-up
# files print a line, their homes are under FOLDER/home.
# FOLDER gets owner_key (the program's --key), test.iso (--qs-disc), sshd.log and root/ (the server's files). Then:
#   MPO-Host --shots OUT/quick --quick root@127.0.0.1:2226 --key FOLDER/owner_key --trust --qs-account ID
#            --qs-password-env VAR --qs-disc FOLDER/test.iso          (quick_report.txt: "result: ONLINE", exit 0)
#   MPO-Host --shots OUT/live --live root@127.0.0.1:2226 --key FOLDER/owner_key --trust
#   python3 check_report.py --zip OUT/live/MPO_Host_report_*.zip ID PASSWORD REALPLAYER_X GONEPLAYER_Y 70517 70518 60423
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DO=${1:?start or stop}
mkdir -p "${2:?folder}"
W=$(cd "$2" && pwd)
PORT=${3:-2226} LISTEN=${4:-127.0.0.1}
if [ "$DO" = stop ]; then
    [ -f "$W/sshd.pid" ] && kill "$(cat "$W/sshd.pid")" 2>/dev/null || true
    exit 0
fi
if [ "${USERS:-0}" = 1 ] && [ -z "${IN_NS:-}" ]; then IN_NS=1 exec unshare -m --propagation private "$0" "$@"; fi
# (a command of the server before may still write for a moment)
for i in $(seq 40); do rm -rf "$W/root" "$W/systemd" "$W/tools" "$W/home" "$W/etc" 2>/dev/null && break; [ "$i" = 40 ] && { echo "$W/root is still in use"; exit 1; }; sleep 0.5; done
mkdir -p "$W/root/var/lib/mpohost/saves/ULUS10290" "$W/root/opt/mpohost/bin" "$W/tools" /run/sshd
cp "$HERE/room_systemctl" "$HERE/../hostops/fake_systemctl" "$W/tools/"
# (GXX_ONCE, or the file .gxx_once beside this script: a folder that keeps what the installation compiles from one server to the next)
G=${GXX_ONCE:-$(cat "$HERE/.gxx_once" 2>/dev/null || true)}
if [ -n "$G" ]; then mkdir -p "$G"; cp "$HERE/gxx_once" "$W/tools/g++"; echo "$G" > "$W/tools/gxx_once.dir"; fi
chmod +x "$W"/tools/*
# the server "has" the owner's save already (the test has no save of the game), and navserve (else g++ builds it here)
[ "${NO_SAVE:-0}" = 1 ] || echo '{"disc": "ULUS10290", "game": "plus", "teams": {"1": 4}, "max_team": 4, "template": "0000000000000000", "t": 0}' > "$W/root/var/lib/mpohost/saves/ULUS10290/template.json"
printf '#!/bin/sh\nexit 0\n' > "$W/root/opt/mpohost/bin/navserve"
chmod +x "$W/root/opt/mpohost/bin/navserve"
python3 "$HERE/test_image.py" ULUS10290 "$W/test.iso" "${IMAGE_MB:-8}"
rm -f "$W"/host_key* "$W"/owner_key*
ssh-keygen -q -t ed25519 -N '' -C test -f "$W/host_key"
ssh-keygen -q -t ed25519 -N '' -C test -f "$W/owner_key"
cat > "$W/sshd_config" <<EOF
Port $PORT
ListenAddress $LISTEN
HostKey $W/host_key
PidFile $W/sshd.pid
AuthorizedKeysFile $W/owner_key.pub
StrictModes no
PermitRootLogin $([ "${USERS:-0}" = 1 ] && echo yes || echo prohibit-password)
PasswordAuthentication $([ "${USERS:-0}" = 1 ] && echo yes || echo no)
KbdInteractiveAuthentication no
UsePAM no
Subsystem sftp internal-sftp
SetEnv MPOHOST_ROOT=$W/root MPOHOST_BUILD=0 MPOHOST_TEST_PARTS=1 MPOHOST_SYSTEMCTL=$W/tools/room_systemctl FAKE_SYSTEMD_STATE=$W/systemd MPOHOST_SYSTEMD_DIR=$W/root/etc/systemd/system PATH=$W/tools:$W/root/usr/local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
EOF
if [ "${USERS:-0}" = 1 ]; then
    # (a copy of /etc whole, in place of it for this server alone: `passwd` renames its new files into it)
    cp -a /etc "$W/etc"
    rm -f "$W"/etc/sudoers.d/* "$W/etc/nologin"
    mkdir -p "$W/etc/sudoers.d" "$W/home/root"
    hash=$(openssl passwd -6 Srv-Pass1)
    sed -E "s|^(root:[^:]*:0:0:[^:]*:)[^:]*:|\\1$W/home/root:|" /etc/passwd > "$W/etc/passwd"
    sed -E "s|^root:[^:]*:|root:$hash:|" /etc/shadow > "$W/etc/shadow"
    id=1790
    for u in ubuntu debian nosudo fresh; do
        sed -i "/^$u:/d" "$W/etc/passwd" "$W/etc/shadow" "$W/etc/group"
        echo "$u:x:$id:$id::$W/home/$u:/bin/bash" >> "$W/etc/passwd"
        # (fresh: a new server's user, whose password must be changed at the first sign-in)
        echo "$u:$hash:$([ $u = fresh ] && echo 0 || echo 19000):0:99999:7:::" >> "$W/etc/shadow"
        echo "$u:x:$id:" >> "$W/etc/group"
        mkdir -p "$W/home/$u"
        id=$((id + 1))
    done
    for u in root ubuntu debian nosudo fresh; do
        echo 'echo "Welcome to this server {not JSON}"' > "$W/home/$u/.bashrc"
        chown -R "$(awk -F: -v u=$u '$1 == u {print $3 ":" $4}' "$W/etc/passwd")" "$W/home/$u"
        chmod 750 "$W/home/$u"
    done
    chmod 640 "$W/etc/shadow"
    cat > "$W/etc/sudoers" <<EOF
Defaults env_reset, secure_path="$W/tools:$W/root/usr/local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
Defaults env_keep += "MPOHOST_ROOT MPOHOST_BUILD MPOHOST_TEST_PARTS MPOHOST_SYSTEMCTL FAKE_SYSTEMD_STATE MPOHOST_SYSTEMD_DIR"
root ALL=(ALL:ALL) ALL
ubuntu ALL=(ALL) NOPASSWD:ALL
fresh ALL=(ALL) NOPASSWD:ALL
debian ALL=(ALL) ALL
EOF
    chmod 440 "$W/etc/sudoers"
    if [ -n "${OTHER_OS:-}" ]; then           # "debian 12": what /etc/os-release says there
        printf 'ID=%s\nVERSION_ID="%s"\nPRETTY_NAME="%s"\n' "${OTHER_OS% *}" "${OTHER_OS#* }" "$OTHER_OS" > "$W/etc/os-release.new"
        mv -f "$W/etc/os-release.new" "$W/etc/os-release"          # (in place of the link)
    fi
    mount --bind "$W/etc" /etc
fi
rm -f "$W/sshd.pid"
"$(command -v sshd || echo /usr/sbin/sshd)" -f "$W/sshd_config" -E "$W/sshd.log" || true
# (the port may be another's: the program would then knock at a stranger's server and the test would blame the program)
for _ in $(seq 50); do [ -s "$W/sshd.pid" ] && break; grep -q "Address already in use" "$W/sshd.log" 2>/dev/null && break; sleep 0.1; done
[ -s "$W/sshd.pid" ] && kill -0 "$(cat "$W/sshd.pid")" 2>/dev/null || { echo "no test server: port $PORT is in use, or sshd did not start:"; tail -n 2 "$W/sshd.log"; exit 1; }
echo "test server: root@$LISTEN:$PORT, key $W/owner_key"
