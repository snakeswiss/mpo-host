# SPDX-License-Identifier: GPL-2.0-or-later
"""Run one doll (or the host bot) with the MPO brain on the harness runtime, without changing the harness:

  python3 -B -m brain.run --name brd1 --number 34 --boot GAME.iso --scenario JOIN.json --net-ini INI \
      --account BRDOLLA [--level 7 | --auto] [--graphics software] [--no-play] [--read-conns 4]

The menu path is a screen-gated script (harness ScriptBrain, the project's notes); once the doll is in the match the
brain plays. Logs: <run>/<name>/brain/decisions.jsonl (one record a second and every event), pictures <run>/<name>/shots.
"""
import argparse
import os
import sys

from harness import doll as D
from harness import instance as inst

from hostnet.names import DEFAULT_PREFIX
from .mpo_brain import MpoBrain


def main(argv=None):
    ap = argparse.ArgumentParser(prog='brain.run')
    ap.add_argument('--name', required=True)
    ap.add_argument('--number', type=int, required=True, help='MPO_INSTANCE (BRAIN part: 33..40)')
    ap.add_argument('--boot', default='/opt/mpohost/dev/games/ULUS10290.iso')
    ap.add_argument('--disc', default='ULUS10290')
    ap.add_argument('--run-root', default='/opt/mpohost/dev/brain/run')
    ap.add_argument('--binary', default=inst.DEFAULT_BINARY)
    ap.add_argument('--net-ini', default='/opt/mpohost/dev/harness/stack/mpo_net_brain.ini')
    ap.add_argument('--fixture', default='/opt/mpohost/dev/harness/fixtures/ULUS10290_after_mission1')
    ap.add_argument('--maps', default='', help='a set of custom maps (host/mpohostlib/stages.py fetch): laid on the memory stick; '
                    'the brain takes each map\'s mesh by the checksum of its file there')
    ap.add_argument('--graphics', default='software')
    ap.add_argument('--nice', type=int, default=15)
    ap.add_argument('--scenario', help='menu script (gated) to the match')
    ap.add_argument('--account', help='the PC keyboard answers every on-screen keyboard with this (ID = password = room name)')
    ap.add_argument('--level', type=int, default=7)
    ap.add_argument('--auto', action='store_true')
    ap.add_argument('--lo', type=int, default=1)
    ap.add_argument('--hi', type=int, default=10)
    ap.add_argument('--no-play', action='store_true', help='menus only, then stand still (a target)')
    ap.add_argument('--roam-only', action='store_true')
    ap.add_argument('--read-conns', type=int, default=4)
    ap.add_argument('--shot-every', type=float, default=0.5)
    ap.add_argument('--max-shots', type=int, default=3000)
    ap.add_argument('--stop-after', type=float, default=0.0)
    ap.add_argument('--doll-names', default=DEFAULT_PREFIX.rstrip('_') + ',BOT BRDOLL', help='name prefixes of dolls (the AUTO level weighs real players)')
    ap.add_argument('--seed', type=int)
    ap.add_argument('--team', default='auto', choices=['auto', 'red', 'blue'], help='team rules: the in-stage team menu row')
    ap.add_argument('--unit-size', type=int, default=3, help='soldiers in the unit (the white flag before the last)')
    ap.add_argument('--leave-after', type=float, default=0.0, help='the "leave" order after this many seconds (white flag first)')
    ap.add_argument('--test-no-fulton', action='store_true', help='test only: never fulton (proves the white flag path)')
    ap.add_argument('--test-no-flag', action='store_true', help='test only: never raise the white flag (out-of-soldiers path)')
    ap.add_argument('--test-rpgsaa', action='store_true', help='test only: RPG-7 then SAA whenever the range allows')
    ap.add_argument('--test-grenade', action='store_true',
                    help='test only: no gunfight; walks near an enemy and throws grenades at the places it saw him')
    ap.add_argument('--probe-items', action='store_true', help='RE only: log the Kerotan place candidates (R7)')
    ap.add_argument('--test-member-change', action='store_true',
                    help='test: member change every 45 s outside a fight, once while dead, twice 3 s apart')
    ap.add_argument('--no-social', action='store_true',
                    help='no messages, radio, "0", salutes, emotes or T-bag (REQUIREMENTS A15.2 / A15.3 / A16)')
    ap.add_argument('--test-social', action='store_true',
                    help='test: a HELLO preset 20 s into the first round, an emote and a salute when safe')
    ap.add_argument('--channel', action='store_true',
                    help='mpo-host and the shared-memory channel (brain/channel.py, the build part\'s) instead of '
                         'the WebSocket debugger')
    ap.add_argument('--seat-file', help='the proxy\'s seat signal of this doll (HOSTNET 15): S/seats/doll<N>.json')
    ap.add_argument('--names-file', help='the dolls\' names (HOSTNET 15: S/doll_names.json): real players = the others')
    ap.add_argument('--room-file', help='the lobby proxy\'s file of the real players in the room by user id (HOSTNET 15.1: '
                    '<seat dir>/room.json); the lists go by it, and their names are written to players.json beside it')
    ap.add_argument('--lists-file', help='the host bot\'s black / white lists: {"mode": "off|black|white", "black": [names], '
                    '"white": [names]} (re-read on change; a listed / unlisted real player is ejected when it joins)')
    ap.add_argument('--log', choices=['full', 'lean'], default='full', help='decisions.jsonl: full = one record a second '
                    'and every event (tests: the judge and the audits need it), lean = every event and a short record '
                    'every 10 s (a server that runs for weeks)')
    ap.add_argument('--log-mb', type=float, default=0, help='decisions.jsonl is turned over at this size, two old files '
                    'are kept (default 64 for full, 16 for lean)')
    ap.add_argument('--test-item', help='test only: stands still with these items in hand in turn, 40 s each (20,0,11)')
    ap.add_argument('--log-others', action='store_true', help='test only: logs this game\'s copies of the other players')
    ap.add_argument('--stay-aims', type=int, default=0, metavar='N',
                    help='test only: after a shot in first person N more aims from the eye before the gun goes down')
    ap.add_argument('--fight-ticks', metavar='FILE', help='test only: every tick of a fight, one JSON row each')
    ap.add_argument('--host-late', type=int, metavar='TICKS',
                    help='ticks (0.05 s) a hosting doll that plays answers later than its level, for the advantage the game gives a host (default 3, 0 = off)')
    ap.add_argument('--muzzle-right', type=float, metavar='MM', help='test only: how far beside the eye the muzzle is taken to be (0: the aim of before 22/12)')
    ap.add_argument('--allow-kick', action='store_true',
                    help='test only: let `kick NAME` and the lists eject players (off by default, brain/kick.py)')
    ap.add_argument('--test-kick-hold', type=int, default=0, help='test only: EJECT PLAYER list left open this many ticks')
    ap.add_argument('--host', choices=['auto', 'yes', 'no'], default='auto',
                    help='host bot rules (never leaves; ends a stalled battle); auto: the scenario file is host_*')
    a = ap.parse_args(argv)
    env = {'MPO_NATIVEUI': '1'}
    if a.account:
        env['MPO_NATIVEUI_OSK'] = a.account
    spec = inst.InstanceSpec(name=a.name, number=a.number, boot=a.boot, run_root=a.run_root, binary=a.binary,
                             net_ini=a.net_ini, cpu='recomp', graphics=a.graphics, nice=a.nice, fixture=a.fixture, maps=a.maps, env=env)
    run_dir = os.path.join(a.run_root, a.name)
    brain = MpoBrain(scenario=a.scenario, level=a.level, auto=a.auto, lo=a.lo, hi=a.hi, number=a.number - 32,
                     disc=a.disc, log_dir=os.path.join(run_dir, 'brain'), shot_dir=os.path.join(run_dir, 'shots'),
                     shot_every=a.shot_every, play=not a.no_play, doll_names=a.doll_names, seed=a.seed,
                     max_shots=a.max_shots, roam_only=a.roam_only, test_no_fulton=a.test_no_fulton,
                     unit_size=a.unit_size, team=a.team, test_no_flag=a.test_no_flag, test_rpgsaa=a.test_rpgsaa,
                     probe_items=a.probe_items, test_member_change=a.test_member_change,
                     host=None if a.host == 'auto' else a.host == 'yes', social=not a.no_social,
                     test_grenade=a.test_grenade)
    brain.social.test = a.test_social
    brain.game_stick = os.path.join(run_dir, 'memstick')
    if a.leave_after:
        import time
        brain.leave_at = time.monotonic() + a.leave_after
    if a.seat_file:
        brain.seat_file = a.seat_file
    if a.names_file:
        brain.names_file = a.names_file
        brain._is_real('')                       # read once now: a rename before the first question is seen as one
    if a.lists_file:
        brain.lists_file = a.lists_file
    brain.room_file = a.room_file
    brain.kick.allow = a.allow_kick
    brain.kick.test_hold = a.test_kick_hold
    brain.log_others = a.log_others
    brain.stay_aims = a.stay_aims
    if a.fight_ticks:
        brain.fight_ticks = open(a.fight_ticks, 'w', buffering=1)
    brain.host_late = brain.host_late if a.host_late is None else a.host_late
    brain.muzzle_right = a.muzzle_right
    brain.log_level, brain.log_mb = a.log, a.log_mb
    if a.test_item:
        brain.items.test = [int(x, 0) for x in a.test_item.split(',')]
    Doll = D.Doll
    if a.channel:
        from .channel import ChannelDoll as Doll
    d = Doll(spec, brain, pace=1.0, read_conns=a.read_conns, stop_after_s=a.stop_after, hang_s=30.0)
    try:
        os.setpriority(os.PRIO_PROCESS, 0, a.nice)
    except OSError:
        pass
    code = d.run()
    if brain.nav:
        brain.nav.close()
    if code == 3 and brain.exit_code is not None:
        code = brain.exit_code                 # 4 ejected (not to be started again), 5 instance restarted
    return code


if __name__ == '__main__':
    sys.exit(main())
