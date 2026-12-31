# SPDX-License-Identifier: GPL-2.0-or-later
"""The game layer: where the brain reads its state in guest RAM (the project's notes) and how it decodes one tick.

Only reads. Every fact about OTHER players decoded here goes through brain/perception.py before a decision uses
it (the project's notes: no information a player would not have). Addresses: MEMORY_MAP.md 10 (MPO+ US,
EU, JP [PORT]). Offsets of the player work: MEMORY_MAP.md 2.2.
"""
import json
import math
import os
import struct

from .geometry import TURN

# Guest RAM the game's pointers can hold: PSP user RAM from 0x08800000 to 0x08000000 + the instance's RAM size: 32 MB
# (0x0A000000), 64 MB (PSP-2000 model, 0x0C000000) or what a PPSSPP plugin asks for (Core/HLE/Plugins.cpp: g_MemorySize
# = plugin.memory MB). On stock PPSSPP with the SaveMGO plugin (custom maps from the server) the match manager and the
# players lie above 0x0A000000 (0x0D786E40, maps agent final3/proofs/plugin): real RAM there, not a mirror (PPSSPP
# MemMap.cpp maps the mirrors at 0x48.., 0x88.., 0xC8..), so no masking; up to 128 MB.
RAM_LO, RAM_HI = 0x08800000, 0x10000000
_HEAP_HI = [0x0A000000]            # the heap scans' end: grows past the 24 MB once a pointer above it is seen


def is_ram(p):
    return RAM_LO <= p < RAM_HI


def note_ptr(p):
    """A valid pointer seen: the heap scans then reach past it (to the next 16 MB, read chunk by chunk)."""
    if RAM_LO <= p < RAM_HI and p >= _HEAP_HI[0]:
        _HEAP_HI[0] = min(RAM_HI, (p + 0x01000000) & ~0x00FFFFFF)


def heap_hi():
    return _HEAP_HI[0]


def read_heap(ctx, chunk=0x00400000):
    """The game's heap for scans: RAM_LO up to heap_hi(), 4 MB at a time, stopping at the first chunk the instance
    does not map (its RAM may end before heap_hi())."""
    out = []
    a = RAM_LO
    while a < heap_hi():
        n = min(chunk, heap_hi() - a)
        try:
            b = ctx.read_big(a, n)
        except Exception:  # noqa: BLE001 (unmapped: the RAM ends here)
            break
        if not b or len(b) < n:
            if b:
                out.append(b)
            break
        out.append(b)
        a += n
    return b''.join(out)


# MPO+ main globals per disc. set22 = the PLUS set 22 data (US 0x089C4BB0;
# EU / JP = room + 0x1830 as on US).
DISCS = {
    'ULUS10290': dict(stage_name=0x0897464C, step=0x08976FF4, mode=0x08977004, gv=0x089771F0, tick=0x089A5770,
                      my_id=0x089C2358, room=0x089C3380, pset=0x089C3418, set22=0x089C4BB0, mm=0x089CA450,
                      work_pool=0x089CA538, holders=0x08A98310, char_list=0x08A98D00, screen=0x08A17A50,
                      status=0x089D9880),
    'ULES01003': dict(stage_name=0x0897AF0C, step=0x0897E4D4, mode=0x0897E4E4, gv=0x0897E6D0, tick=0x089ABFE0,
                      my_id=0x089C8BD8, room=0x089C9C00, pset=0x089C9C98, set22=0x089C9C00 + 0x1830, mm=0x089D0CD0,
                      work_pool=0x089D0DB8, holders=0x08A9CFE0, char_list=0x08A9D9D0, screen=0x08A1C720,
                      status=0x089E0300),
    'ULJM05261': dict(stage_name=0x0897470C, step=0x089770B4, mode=0x089770C4, gv=0x089772B0, tick=0x089A5E20,
                      my_id=0x089C2A18, room=0x089C3A40, pset=0x089C3AD8, set22=0x089C3A40 + 0x1830, mm=0x089CAB10,
                      work_pool=0x089CABF8, holders=0x08A993C0, char_list=0x08A99DB0, screen=0x08A18B00,
                      status=0x089D9F40),
}

WORK_SIZE = 0x1140
PSET_SIZE = 0x1C8
ROOM_SIZE = 0x98

ADDR_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 're', 'addr')


def _hex(v, default=None):
    return int(v, 16) if isinstance(v, str) else default


class DiscTable:
    """The disc's addresses, offsets and constants from the RE part's table tools/re/addr/<DISC>.json (schema
    mpo-host.addr.v1); without a table, MPO+ US's values (the brain's first disc). MPO classic: no set
    22 / work pool (the fulton and the white flag are always offered in Real Combat), 16 player sets, other work and
    match-manager offsets, other action states."""

    US_WORK = dict(act=0x60, body=0x100, facing=0x220, pos=0x230, held=0x724, stick=0x732, heading=0x734,
                   stick_mag=0x738, fpv_yaw=0x748, view=0xBB0, aim_a=0xBC8, id=0xBE8, life=0xBEC, stamina=0xBF0,
                   head_pt=0xF20, holder=0x1050, weapon=0x1054, lock_dir=0x960)
    # items: +0xEAC the item in hand (id << 8), +0xBC0 bit 0x200000 stealth camouflage on. MPO+ EU: the game's code
    # reads +0xEAC there as often as on US; JP and the bit on both by the same layout around it [PORT], no run yet. MPO
    # classic: the bit at +0xB94 on all three discs, the item by its instance (MpoBrain._item_in_hand)
    US_ITEM_FIELDS, CLASSIC_ITEM_FIELDS = dict(item_id=0xEAC, state_c0=0xBC0), dict(state_c0=0xB94)

    def __init__(self, disc='ULUS10290', path=None):
        self.disc = disc
        path = path or os.path.join(ADDR_DIR, disc + '.json')
        t = json.load(open(path)) if os.path.exists(path) else None
        self.source = path if t else 'built-in (MPO+ US)'
        if t is None:
            if disc not in DISCS:
                raise KeyError('no address table for disc %s' % disc)
            self.game = 'MPO+'
            self.a = dict(DISCS[disc])
            self.wf = dict(self.US_WORK, **self.US_ITEM_FIELDS)
            self.work_size = WORK_SIZE
            self.rf = dict(phase=0x0, weapon_bits=0x4, rotation=0x10, max_players=0x30, flags=0x40, entry=0x46,
                           secs_left=0x4C, teams=0x52, tickets=0x8A)
            self.pset_stride, self.pset_count = PSET_SIZE, 10
            self.mmo = dict(a4=0xA4, rule=0xE1, phase=0x30C, leave_reason=0x334)
            self.holder = dict(stride=0x110, instances_ptr=0x40, instance_stride=0x2C)
            self.act_stand, self.act_dead, self.act_unspawned = 0x1, 0x44, 0xFFFF
            self.act_down, self.act_fulton = (0x32, 0x3B, 0x3E), (0xA8, 0xA9)
            self.view_fpv = 0x80
            self.list_actor = dict(m04=0x088F8D4C, m14=0x088F8D94, m0c=0x78000006, d14=0x48, cursor=0xA0,
                                   scan=(0x09900000, 0x09C00000), scan_ext=(0x09C00000, 0x10000000))
            self.pause_actor = 0x09A57640
            self.stage_m04 = {}
            self.eject_list = dict(rows=0x089CA910, stride=0x18, header=0x0897F3E8)
            self.grenade_ids = (0x15,)
            self.guest_end_row, self.host_end_row = 7, 8
            self.team_rules, self.chat_rules = (1, 3, 4), (5, 6)
            self.member_change, self.squad_gv, self.squad_stride, self.squad_flags_off = True, 0x7E4, 0x20, 0x8
            self.squad_member, self.squad_lost = 0x100, 0x200
            self.mm_round_ok = 0x660
            self.member_table = dict(requested=0x0897859C)
            self.barred = dict(weapons=0x089CA2B8, weapon_count=0x089CA2B0, items=0x089CA360, item_count=0x089CA2B4)
            self._social({})
            return
        self.game = t.get('game', 'MPO+')
        g = t['globals']
        self.a = {k: _hex(v) for k, v in g.items() if v}
        w = t['work']
        self.work_size = _hex(w.get('size'), WORK_SIZE)
        self.wf = {k: _hex(v) for k, v in w['fields'].items()}
        self.wf = dict(self.CLASSIC_ITEM_FIELDS if self.game == 'MPO' else self.US_ITEM_FIELDS, **self.wf)
        r = t['room']
        self.rf = {k: _hex(v) for k, v in r['fields'].items()}
        self.pset_stride = _hex(t['pset']['stride'], PSET_SIZE)
        self.pset_count = int(t['pset']['count'])
        self.mmo = {k: _hex(v) for k, v in t['mm'].items()}
        if disc == 'ULUS10290':
            self.mmo.setdefault('leave_reason', 0x334)       # RE 21/12; the other discs from the table
        h = t['holder']
        self.holder = dict(stride=_hex(h['stride']), instances_ptr=_hex(h['instances_ptr']),
                           instance_stride=_hex(h['instance_stride']))
        c = t['consts']
        self.act_stand, self.act_dead = _hex(c['act_stand']), _hex(c['act_dead'])
        self.act_unspawned = _hex(c.get('act_unspawned'), 0xFFFF)
        self.act_down = tuple(_hex(x) for x in (c.get('act_down') or ()))
        self.act_fulton = tuple(_hex(x) for x in (c.get('act_fulton') or ()))
        self.view_fpv = _hex(c.get('view_fpv'), 0x80)
        m = t.get('menus', {})
        la = m.get('list_actor', {})
        self.list_actor = dict(m04=_hex(la.get('m04')), m14=_hex(la.get('m14')), m0c=_hex(la.get('m0c')),
                               d14=_hex(la.get('m14_minus_m04')), cursor=_hex(la.get('cursor'), 0xA0),
                               scan=tuple(_hex(x) for x in la.get('scan', ('0x09900000', '0x09C00000'))),
                               # a larger RAM (a PPSSPP plugin's memory size) can put the heap above 0x0A000000
                               scan_ext=tuple(_hex(x) for x in la.get('scan_ext', ('0x09C00000', '0x10000000'))))
        self.pause_actor = _hex(m.get('pause_actor_hint'))
        # the PSP's own message dialog (RE 22/12): a pointer to its block, in main (MPO+) or at an offset of the stage's module
        # (classic); + 0x40 state (1, 2 = up), the text's place by the table
        dl = (m.get('leave') or {}).get('dialog') or {}
        self.dialog = dict(ptr=_hex(dl.get('ptr')), stage={k: _hex(v) for k, v in (dl.get('ptr_stage') or {}).items()},
                           text=int((dl.get('text') or '+0xA4').split()[0], 16))
        # MPO classic: the list methods live in the loaded stage module: +0x04 = u32[globals.stage_base] + this
        # offset per stage name (RE session 10); the actors are reached by walking globals.rings
        self.stage_m04 = {k: _hex(v) for k, v in (la.get('stage_m04') or {}).items()}
        # HOST-ONLY MENU > EJECT PLAYER's rows (RE session 11)
        ej = m.get('eject_list') or {}
        self.eject_list = dict(rows=_hex(ej['rows']), stride=_hex(ej.get('row_stride'), 0x18),
                               header=_hex(ej['header'])) if ej.get('rows') and ej.get('header') else None
        gr = t.get('grenades') or {}
        self.grenade_ids = tuple(_hex(v) for k, v in (gr.get('ids') or {}).items() if k == 'grenade') or (0x15,)
        guest, host = m.get('pause_rows_guest') or [], m.get('pause_rows_host') or []
        self.guest_end_row = guest.index('END BATTLE') if 'END BATTLE' in guest else None
        self.host_end_row = host.index('END BATTLE') if 'END BATTLE' in host else None
        mc = t.get('member_change') or {}
        self.member_change = bool(mc) and 'allowed' in mc
        self.member_table = mc
        self.barred = {k: _hex(v) for k, v in ((t.get('restrictions') or {}).get('lists') or {}).items() if k != 'entry'}
        self.squad_gv, self.squad_stride, self.squad_flags_off = (_hex(mc.get('squad_list_gv')),
                                                                 _hex(mc.get('squad_entry_stride'), 0x20),
                                                                 _hex(mc.get('squad_entry_flags'), 0x8))
        # which of the squad's flags say: a member, lost in Real Combat. MPO classic keeps the same list at another place, with other
        # values
        self.squad_member, self.squad_lost = 0x100, 0x200
        if self.classic:
            self.squad_gv, self.squad_stride, self.squad_flags_off = 0x7100, 0x20, 0x8
            self.squad_member, self.squad_lost = 0x1, 0x2
        self.mm_round_ok = 0x660 if self.member_change else None      # the round runs
        ru = t.get('rules', {})
        self.team_rules = tuple(ru.get('team_rules', (1, 3, 4)))
        self.chat_rules = tuple(int(k) for k, v in ru.get('ids', {}).items() if 'CHAT' in v) or ()
        self._social(t)

    # MPO+ US when the disc has no table
    US_MSG = dict(handle=0x089CA460, slots=0x40, stride=0x12F0, count=8)
    US_PRESETS = [(0, 8, 0x0E), (1, 8, 0x16), (2, 8, 0x1E), (3, 8, 0x26), (4, 8, 0x2E), (5, 8, 0x36), (6, 36, 0x3E),
                  (7, 79, 0x66)]
    US_MOTIONS = dict(available_gv=0x2AF4, requested=0x089785A0)
    # MPO classic: the same slots, rows and codes, another stride, and the same radio on the command bar
    CLASSIC_MSG = dict(ULUS10202=0x08A50A90, ULES00645=0x08A45F98, ULJM05193=0x08A50B50)

    def _social(self, t):
        """Messages and motions (MEMORY_MAP 15, table sections `messages` / `motions`): the message system actor's
        slots (None: not readable on this disc, sends are not checked), the SHORT MESSAGES categories [(row, rows,
        first code)], the "0" code, whether the command bar's radio and motions exist (MPO+)."""
        if not t:
            self.msg, self.presets, self.zero_code = dict(self.US_MSG), list(self.US_PRESETS), 0x66
            self.radio, self.motions = True, dict(self.US_MOTIONS)
            self.motion_act = 0x16E
            return
        m = t.get('messages') or {}
        sa = m.get('system_actor') or {}
        self.msg = dict(handle=_hex(sa['handle']), slots=_hex(sa.get('slots'), 0x40),
                        stride=_hex(sa.get('slot_stride'), 0x12F0), count=int(sa.get('slot_count', 8))) \
            if sa.get('handle') else None
        classic = self.classic and self.CLASSIC_MSG.get(self.disc)
        if self.msg is None and classic:
            self.msg = dict(handle=classic, slots=0x40, stride=0x1290, count=8)
        pr = m.get('presets') or {}
        self.presets = [(int(c['row']), int(c['rows']), _hex(c['first_code'])) for c in pr.get('categories', ())]
        self.zero_code = _hex((pr.get('codes') or {}).get('ZERO'))
        self.radio = bool(m.get('radio')) or bool(classic)
        mo = t.get('motions') or {}
        self.motions = dict(available_gv=_hex(mo['available_gv']), requested=_hex(mo['requested'])) \
            if mo.get('available_gv') and mo.get('requested') else None
        self.motion_act = 0x16E if self.motions else None

    @property
    def classic(self):
        return self.game == 'MPO'

    def is_list_actor(self, b, off=0):
        """The list-menu actor signature at b[off:]: +0x0C, and +0x04 / +0x14 (MPO+) or their
        difference (MPO classic, methods in the loaded stage module)."""
        la = self.list_actor
        if len(b) < off + 0x18:
            return False
        w04, w0c, w14 = (struct.unpack_from('<I', b, off + k)[0] for k in (0x04, 0x0C, 0x14))
        if la['m0c'] is not None and w0c != la['m0c']:
            return False
        if la['m04'] is not None:
            return w04 == la['m04'] and w14 == la['m14']
        return (w14 - w04) & 0xFFFFFFFF == la['d14']

# rule ids (match manager +0xE1, the stage scripts' rule global; MEMORY_MAP 4.2)
DM, TDM, CM, TCM, SR, CHAT = 0, 1, 2, 3, 4, 5
TEAM_RULES = (TDM, TCM, SR)
RULE_NAMES = {0: 'DEATHMATCH', 1: 'TEAM DEATHMATCH', 2: 'CAPTURE MISSION', 3: 'TEAM CAPTURE MISSION', 4: 'SHOOTING RANGE',
              5: 'CHAT ROOM', 6: 'CHAT ROOM / CM+'}

# action state (work +0x60): 0x1 standing idle (RE session 7: 0x29 was not the idle state; the brain
# never decides on it), 0x44 dead; 50 / 59 / 62 lying, able to get
# up, getting up after a knock-down
ACT_STAND = 0x1
ACT_DEAD = 0x44
ACT_DOWN = (50, 59, 62)

# held action bits (work +0x724)
HELD_L = 0x400
HELD_R = 0x800
VIEW_FPV = 0x80                    # work +0xBB0


_TABLES = {}


def table(disc):
    """The disc's table, loaded once."""
    if disc not in _TABLES:
        _TABLES[disc] = DiscTable(disc)
    return _TABLES[disc]


def us_table():
    return table('ULUS10290')


def f3(b, o):
    return struct.unpack_from('<3f', b, o)


def stance_of(hips_y, body_y):
    """MEMORY_MAP 2.2: +0x234 - +0x104 about 230 standing, -260 crouched still, 0 crawling,
    -126 prone still."""
    d = hips_y - body_y
    if d > 100:
        return 'stand'
    if d < -200:
        return 'crouch'
    if d < -60:
        return 'prone'
    return 'crawl'


# The head of a player: the first of his 11 hit boxes. p = u32[work + 0xD0] + 0x70, its
# zone byte p + 0x90 = 4 (a hit there is the headshot), M = u32[p + 0x34] a 4 x 4 matrix in rows: the head's centre = row 1
# x 68 + row 3; half sizes 95 x 110 x 100.
BOX_PTR, BOX_MATRIX, BOX_ZONE, HEAD_ZONE = 0xD0, 0x70 + 0x34, 0x70 + 0x90, 4
# Without the box: (height over the feet, distance ahead of the body's centre along his facing), medians of three players
HEAD_STILL, HEAD_MOVING, HEAD_FPV = (1640.0, 98.0), (1508.0, 340.0), (1688.0, 16.0)
HEAD_CROUCH, HEAD_CROUCH_FPV, HEAD_PRONE, HEAD_CRAWL = (1112.0, 218.0), (1204.0, 12.0), (325.0, 568.0), (415.0, 570.0)
MOVING_ACTS = (0x5, 0x6)
# The first person eye (row 3 of the camera while R is held); before that where it will be: over the feet, and ahead
EYES = dict(stand=(1614.0, 0.0), crouch=(1125.0, 0.0))
EYE_LYING = (410.0, -250.0)


def ahead(feet, facing, height_ahead):
    h, k = height_ahead
    n = math.hypot(facing[0], facing[2]) or 1.0
    return feet[0] + k * facing[0] / n, feet[1] + h, feet[2] + k * facing[2] / n


class Work:
    """One player work (local or remote), decoded with the disc's offsets (DiscTable.wf)."""
    __slots__ = ('item', 'stealth', 'slot', 'addr', 'id', 'act', 'body', 'facing', 'pos', 'held', 'view', 'life', 'life_max', 'stamina',
                 'stance', 'feet', 'head', 'stick', 'heading', 'mag', 'fpv_yaw', 'weapon_ptr', 'item_ptr', 'holder',
                 'aim_bits', 'head_pt', 't', 'member', 'lock_dir', 'box_ptr', 'head_read')

    def __init__(self, slot, addr, b, t=None):
        t = t or us_table()
        wf = t.wf
        self.t = t
        self.slot, self.addr = slot, addr
        self.id = b[wf['id']]
        self.act = struct.unpack_from('<H', b, wf['act'])[0]
        self.body = f3(b, wf['body'])
        self.facing = f3(b, wf['facing'])
        self.pos = f3(b, wf['pos'])
        self.held = struct.unpack_from('<I', b, wf['held'])[0]
        self.stick = struct.unpack_from('<bb', b, wf['stick'])
        self.heading = struct.unpack_from('<H', b, wf['heading'])[0]
        self.mag = struct.unpack_from('<f', b, wf['stick_mag'])[0]
        self.fpv_yaw = struct.unpack_from('<h', b, wf['fpv_yaw'])[0]
        self.view = struct.unpack_from('<I', b, wf['view'])[0]
        self.aim_bits = struct.unpack_from('<II', b, wf['aim_a'])
        self.item = (struct.unpack_from('<I', b, wf['item_id'])[0] >> 8) & 0xFF if wf.get('item_id') else None
        self.stealth = bool(struct.unpack_from('<I', b, wf['state_c0'])[0] & 0x00200000) if wf.get('state_c0') else False
        self.life, self.life_max = struct.unpack_from('<hh', b, wf['life'])
        self.stamina = struct.unpack_from('<I', b, wf['stamina'])[0]
        self.holder = struct.unpack_from('<I', b, wf['holder'])[0]
        self.weapon_ptr, self.item_ptr = struct.unpack_from('<II', b, wf['weapon'])
        self.stance = stance_of(self.pos[1], self.body[1])
        off = 800.0 if self.stance in ('stand', 'crouch') else 300.0
        self.feet = (self.body[0], self.body[1] - off, self.body[2])
        # head: by his posture until the hit box is read (Layout.decode); (+0xF20 is the spawn place + 1,300: no head)
        self.head = ahead(self.feet, self.facing, self._head_by_posture())
        self.head_read = False
        self.box_ptr = struct.unpack_from('<I', b, BOX_PTR)[0]
        self.head_pt = f3(b, wf['head_pt']) if wf.get('head_pt') is not None else None    # logged to check
        # MPO+ member change: 0 -> 1 when a member change brought this soldier in
        self.member = b[wf['member']] if wf.get('member') is not None else None
        # lock-on: +0xBCC bit 0x8000 = locked on a player, +0x960 the unit direction to him
        self.lock_dir = f3(b, wf['lock_dir']) if wf.get('lock_dir') is not None else None

    def _head_by_posture(self):
        if self.stance == 'stand':
            return HEAD_FPV if self.fpv else HEAD_MOVING if self.act in MOVING_ACTS else HEAD_STILL
        if self.stance == 'crouch':
            return HEAD_CROUCH_FPV if self.fpv else HEAD_CROUCH
        return HEAD_PRONE if self.stance == 'prone' else HEAD_CRAWL

    def set_head(self, matrix):
        """The head's centre from its hit box's matrix (64 bytes); kept only within 2.5 m of the body."""
        m = struct.unpack('<16f', matrix)
        p = tuple(68.0 * m[4 + i] + m[12 + i] for i in range(3))
        if all(math.isfinite(v) for v in p) and math.dist(p, self.body) < 2500:
            self.head, self.head_read = p, True

    @property
    def locked(self):
        """Own soldier, L held: locked on somebody. The 0x8000 alone is also there in first person with a gun and nobody in
        sight."""
        return bool(self.held & 0x400 and self.aim_bits[0] & 0x500 == 0x500 and self.aim_bits[1] & 0x8000)

    @property
    def fpv(self):
        return bool(self.view & self.t.view_fpv)

    @property
    def dead(self):
        return self.act == self.t.act_dead or self.life <= 0

    @property
    def down(self):
        # (0x32, the fall by a blast, is also the walk with a FAMAS in hand, 0x31 and 0x33 its stand and run: his hips tell)
        return self.act in self.t.act_down and not (self.act == 0x32 and self.stance == 'stand')

    def yaw(self):
        """Facing yaw in radians (the matrix row 2 in X, Z)."""
        return math.atan2(self.facing[0], self.facing[2])

    def chest(self):
        return (self.body[0], self.body[1], self.body[2])


class Room:
    __slots__ = ('phase', 'flags', 'secs_left', 'tickets', 'rotation', 'entry', 'max_players', 'weapon_bits', 'teams',
                 'per_rule')

    def __init__(self, b, rf=None):
        rf = rf or us_table().rf
        self.phase = b[rf['phase']]
        self.weapon_bits = struct.unpack_from('<I', b, rf['weapon_bits'])[0]
        r = rf['rotation']
        self.rotation = [(b[r + 2 * i], b[r + 1 + 2 * i]) for i in range(16)]
        self.max_players = struct.unpack_from('<I', b, rf['max_players'])[0]
        self.flags = struct.unpack_from('<I', b, rf['flags'])[0]
        self.entry = b[rf['entry']]
        self.secs_left = struct.unpack_from('<I', b, rf['secs_left'])[0]
        self.teams = [struct.unpack_from('<BBH', b, rf['teams'] + 4 * t) for t in range(2)]
        self.tickets = b[rf['tickets']]
        self.per_rule = bytes(b[0x60:0x74])

    def rule_row(self, rule):
        """(tickets, win count, keep time in seconds) of a rule: u8[5] each at room +0x65, +0x6A, +0x6F (MEMORY_MAP 3.2,
         the same layout on MPO classic); None outside rules 0 to 4."""
        if not 0 <= rule < 5 or len(self.per_rule) < 20:
            return None
        return self.per_rule[5 + rule], self.per_rule[10 + rule], self.per_rule[15 + rule]

    @property
    def real_combat(self):
        return bool(self.flags & 0x10000)          # MEMORY_MAP 4.4

    @property
    def friendly_fire(self):
        return bool(self.flags & 0x1)

    @property
    def surround_indicator(self):
        return not (self.weapon_bits & 0x1000)    # SURROUND INDICATOR DISPLAY: DISPLAY OFF = set (MEMORY_MAP 4.4 row 8)

    @property
    def map_id(self):
        return self.rotation[self.entry % 16][0] if self.entry < 16 else 0


class PSet:
    __slots__ = ('id', 'team', 'name', 'round', 'total', 'soldier', 'soldier_life', 'uid')

    def __init__(self, pid, b):
        self.id = pid
        self.team = b[0x01]
        self.name = b[0x02:0x12].split(b'\0')[0].decode('latin-1', 'replace')
        # his user id in the lobby (a doll's: 0x6F000000 + n)
        self.uid = struct.unpack_from('<I', b, 0xC0)[0] if len(b) >= 0xC4 else 0
        self.round = struct.unpack_from('<40H', b, 0x14)
        self.total = struct.unpack_from('<40H', b, 0x64)
        # the soldier in play (name +0x100, life +0x114)
        self.soldier = b[0x100:0x110].split(b'\0')[0].decode('latin-1', 'replace') if len(b) >= 0x118 else ''
        self.soldier_life = struct.unpack_from('<hh', b, 0x114) if len(b) >= 0x118 else (0, 0)

    # counters: 0 kills, 1 deaths, suicides included; checked by the doll's own events (the project's notes)
    @property
    def kills(self):
        return self.round[0]

    @property
    def deaths(self):
        return self.round[1]


class Snapshot:
    """One tick of the game as read; the raw truth, not what the doll may know."""

    def __init__(self):
        self.ok = False
        self.stage = ''
        self.mode = 0
        self.my_id = 0xFF
        self.room = None
        self.psets = {}
        self.set22 = b''
        self.leave_reason = 0        # match manager: 0x1389 host lost, 0x138A kicked, 0x138B idle, 0x138C team kills
        self.mm_addr = 0
        self.works = []          # decoded Work for each non-null char_list slot
        self.me = None
        self.cam = None          # 16 floats of the DG screen camera matrix
        self.rule = -1
        self.pool = []
        self.status_flags = 0
        self.mm_a4 = 0
        self.mm_phase = 0
        self.clist = ()
        self.t = None            # the disc's table (DiscTable)
        self.mm_round_ok = False

    @property
    def in_match(self):
        return self.mode == 2 and self.me is not None and self.me.id != 0xFF and self.me.act != self.me.t.act_unspawned \
            and self.stage.startswith(('n', 's', 'w')) and self.stage not in ('ntmenu2',)

    @property
    def fulton_allowed(self):
        if not self.set22:
            # MPO classic: no host switch, always offered in Real Combat
            return bool(self.t and self.t.classic and self.room and self.room.real_combat)
        return len(self.set22) > 1 and self.set22[1] != 0

    @property
    def white_flag_allowed(self):
        if not self.set22:
            return bool(self.t and self.t.classic and self.room and self.room.real_combat)
        return len(self.set22) > 2 and self.set22[2] != 0

    @property
    def team_rules(self):
        return self.t.team_rules if self.t else TEAM_RULES

    @property
    def chat_rules(self):
        return self.t.chat_rules if self.t else (CHAT, 6)

    def team_of(self, pid):
        p = self.psets.get(pid)
        return p.team if p else 0xFF

    def is_enemy(self, pid):
        if pid == self.my_id or pid == 0xFF:
            return False
        mt, ot = self.team_of(self.my_id), self.team_of(pid)
        if self.rule in self.team_rules or (self.rule < 0 and mt in (0, 1) and ot in (0, 1)):
            # team rules (or the rule not read yet and both on a team): only the other team
            if mt in (0, 1) and ot in (0, 1):
                return mt != ot
            return False
        return self.rule not in self.chat_rules and self.rule >= 0

    def cam_forward(self):
        """Camera forward on the ground plane, unit (x, z): minus row 2 of the camera matrix (row 2 points backwards,
        the project's notes); None before a camera exists."""
        if not self.cam:
            return None
        x, z = -self.cam[8], -self.cam[10]
        n = math.hypot(x, z)
        return (x / n, z / n) if n > 1e-6 else None

    def cam_eye(self):
        return (self.cam[12], self.cam[13], self.cam[14]) if self.cam else None

    def fpv_eye(self):
        """The own first person eye: the camera's place while that view is on, else where it will be."""
        me = self.me
        c = self.cam_eye() if me.fpv else None
        if c is not None and math.hypot(c[0] - me.feet[0], c[2] - me.feet[2]) < 600 and 200 < c[1] - me.feet[1] < 2000:
            return c
        return ahead(me.feet, me.facing, EYES.get(me.stance, EYE_LYING))


class Layout:
    """The ranges the brain asks the runtime for each tick, and the decode of one tick. Small reads only: each request
    costs an emulator-thread round trip (about 2.1 ms while the game is stopped, the project's notes, served together
    on parallel connections) and every byte costs the runtime base64 and JSON (m2: 80 KB a tick cost the runtime 21 %
    of a core). Per tick: room set .. player sets .. set 22 (6.2 KB), the match manager and work pool pointers,
    the camera matrix, the char list, and only the works the char list points to. The stage name, the mode and my id
    change at a stage load or a join only: read every 20 ticks (slow ranges)."""

    def __init__(self, disc='ULUS10290'):
        self.disc = disc
        t = self.t = table(disc)
        a = self.a = t.a
        self.pset_end = a['pset'] + t.pset_stride * t.pset_count
        end = a['set22'] + 16 if 'set22' in a else self.pset_end
        self.room = (a['room'], end - a['room'])
        self.ptrs = (a['mm'], (a['work_pool'] + 28 - a['mm']) if 'work_pool' in a else 4)
        self.cam = (a['screen'], 64)
        self.clist = (a['char_list'], 64)
        self.slow = [('g1', a['stage_name'], 16), ('mode', a['mode'], 4), ('myid', a['my_id'], 1)]
        self.works = []          # [(slot, addr)] of the char list's works (last tick)
        self.boxes = {}          # slot -> (box pointer, the head matrix's address or None) of the other players
        self.mm_span = None
        self.mm_size = max(0x320, max(v for v in t.mmo.values() if v is not None) + 8,
                           (t.mm_round_ok + 4) if t.mm_round_ok else 0)
        self.cache = {}

    def fixed(self, tick=0):
        r = [('room',) + self.room, ('ptrs',) + self.ptrs, ('cam',) + self.cam, ('clist',) + self.clist]
        if tick % 20 == 0 or not self.cache:
            r += self.slow
        for slot, addr in self.works:
            r.append(('w%d' % slot, addr, self.t.work_size))
            if self.boxes.get(slot, (0, None))[1]:
                r.append(('h%d' % slot, self.boxes[slot][1], 64))
        if self.mm_span:
            r.append(('mm',) + self.mm_span)
        return r

    def _head(self, w, mem, read):
        was = self.boxes.get(w.slot)
        if was is None or was[0] != w.box_ptr:
            at = None
            if is_ram(w.box_ptr) and read:
                b = read(w.box_ptr + BOX_MATRIX, BOX_ZONE - BOX_MATRIX + 4)
                m = struct.unpack_from('<I', b, 0)[0] if len(b) >= 0x60 else 0
                at = m if is_ram(m) and b[BOX_ZONE - BOX_MATRIX] == HEAD_ZONE else None
            was = self.boxes[w.slot] = (w.box_ptr, at)
            raw = read(at, 64) if at else None
        else:
            raw = mem.get('h%d' % w.slot)
        if was[1] and raw and len(raw) == 64:
            w.set_head(raw)

    def decode(self, mem, read=None):
        """mem: {range name: bytes}; read(addr, size) for what this tick's ranges missed (a work the char list just
        started to point to)."""
        a = self.a
        s = Snapshot()
        for k in ('g1', 'mode', 'myid'):
            if mem.get(k):
                self.cache[k] = mem[k]
        g1, mode, myid = self.cache.get('g1'), self.cache.get('mode'), self.cache.get('myid')
        room, ptrs, cl = mem.get('room'), mem.get('ptrs'), mem.get('clist')
        if not g1 or not room or not ptrs or not cl or not mode:
            return s
        s.stage = g1.split(b'\0')[0].decode('latin-1', 'replace')
        s.mode = struct.unpack('<I', mode)[0]
        s.my_id = myid[0] if myid else 0xFF
        t = self.t
        s.t = t
        o = lambda addr: addr - a['room']
        s.room = Room(room[:ROOM_SIZE], t.rf)
        for p in range(t.pset_count):
            b = room[o(a['pset']) + t.pset_stride * p:o(a['pset']) + t.pset_stride * (p + 1)]
            if len(b) >= 0xB4:
                s.psets[p] = PSet(p, b)
        s.set22 = room[o(a['set22']):o(a['set22']) + 16] if 'set22' in a else b''
        s.mm_addr = struct.unpack_from('<I', ptrs, 0)[0]
        s.pool = list(struct.unpack_from('<7I', ptrs, a['work_pool'] - a['mm'])) if 'work_pool' in a else []
        s.cam = struct.unpack('<16f', mem['cam']) if mem.get('cam') and len(mem['cam']) == 64 else None
        clist = struct.unpack('<16I', cl)
        s.clist = clist
        mm = mem.get('mm')
        n = self.mm_size
        if is_ram(s.mm_addr):
            note_ptr(s.mm_addr)
            if not mm or not self.mm_span or self.mm_span[0] != s.mm_addr:
                self.mm_span = (s.mm_addr, n)
                mm = read(s.mm_addr, n) if read else None
        else:
            self.mm_span, mm = None, None
        if mm and len(mm) >= n:
            s.rule = mm[t.mmo['rule']]
            if t.mmo.get('leave_reason'):
                s.leave_reason = struct.unpack_from('<I', mm, t.mmo['leave_reason'])[0]
            s.mm_a4 = struct.unpack_from('<I', mm, t.mmo['a4'])[0]       # 0 start delay, 1 round running, 2 decided, 4 / 5 end, 6 ended by the host
            s.mm_phase = struct.unpack_from('<I', mm, t.mmo['phase'])[0]  # the timer runs while 2 <= phase < 4
            if t.mm_round_ok:
                s.mm_round_ok = mm[t.mm_round_ok] == 1                   # member change possible
        works = []
        for slot, ptr in enumerate(clist):
            if not is_ram(ptr):
                continue
            note_ptr(ptr)
            works.append((slot, ptr))
            b = mem.get('w%d' % slot)
            if not b or (slot, ptr) not in self.works:
                b = read(ptr, t.work_size) if read else None
            if not b:
                continue
            w = Work(slot, ptr, b, t)
            s.works.append(w)
            if slot == 0:
                s.me = w
            else:
                self._head(w, mem, read)
        self.works = works
        s.ok = True
        return s


def yaw_units(rad):
    return int(round(rad / (2 * math.pi) * TURN)) & 0xFFFF
