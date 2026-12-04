#!/usr/bin/env python3
"""
DEPTHS OF THE DEAD — a single-file terminal roguelike.

Run:            python3 game.py
Run self-tests: python3 game.py --test

Controls:
  h/j/k/l or arrow keys (plus y/u/b/n diagonals) : move / bump-attack
  . or space                                      : wait a turn
  q                                               : quit
  Stepping onto '>' takes stairs to the next depth. Permadeath applies.

Architecture:
  - Pure rules (Game): dungeon generation, movement, combat, FOV, XP.
    No I/O anywhere in this class; fully testable headless.
  - Terminal I/O lives in the Terminal class and main(), guarded by os checks.
"""

import os
import sys
import math
import random
import time

# ----------------------------------------------------------------------------
# Pure rules layer (no terminal I/O in here)
# ----------------------------------------------------------------------------

W = 64            # map width
H = 22            # map height
FOV_RADIUS = 8

MONSTER_TYPES = {
    # kind:      glyph  hp  dmg  xp  wake  flee?  fast-chance
    'rat':       dict(glyph='r', hp=6,  dmg=2, xp=5,  wake=4, flee=True,  fast=0.0),
    'orc':       dict(glyph='o', hp=14, dmg=4, xp=12, wake=6, flee=False, fast=0.0),
    'wraith':    dict(glyph='W', hp=9,  dmg=6, xp=18, wake=8, flee=False, fast=0.25),
}

ITEM_TYPES = {
    # kind:       glyph
    'potion':    '!',
    'whetstone': '/',
    'charm':     '*',
}


def sign(v):
    return (v > 0) - (v < 0)


class Game:
    """All game rules. Deterministic given a seed. Contains zero I/O."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.depth = 1
        self.level = 1
        self.xp = 0
        self.xp_next = 12
        self.max_hp = 24
        self.hp = 24
        self.p_dmg = 3
        self.score = 0
        self.kills = 0
        self.msgs = []
        self.px = self.py = 0
        self.spawn = (0, 0)
        self.stairs = (0, 0)
        self.tiles = []
        self.monsters = []
        self.items = []
        self.visible = set()
        self.seen = set()
        self._gen_level()
        self.say("Arrows or hjkl/yubn to move. q quits. Find the stairs '> '.")

    # ---- dungeon generation --------------------------------------------

    def _gen_level(self):
        rng = self.rng
        self.tiles = [['#'] * W for _ in range(H)]
        self.visible = set()
        self.seen = set()
        self.monsters = []
        self.items = []

        # Rooms. Each new room is tunnelled from the previous one, so the
        # room chain is connected by construction.
        rooms = []
        attempts = 0
        while len(rooms) < 12 and attempts < 400:
            attempts += 1
            w = rng.randint(4, 9)
            h = rng.randint(3, 6)
            x = rng.randint(1, W - 2 - w)
            y = rng.randint(1, H - 2 - h)
            if self._overlaps(x, y, w, h, rooms):
                continue
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    self.tiles[yy][xx] = '.'
            rooms.append((x, y, w, h))
            if len(rooms) > 1:
                px0, py0, pw0, ph0 = rooms[-2]
                self._tunnel(px0 + pw0 // 2, py0 + ph0 // 2,
                             x + w // 2, y + h // 2)

        if not rooms:  # paranoid fallback; cannot normally trigger
            x, y, w, h = (W // 2 - 4, H // 2 - 2, 8, 4)
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    self.tiles[yy][xx] = '.'
            rooms.append((x, y, w, h))

        sx, sy, sw, sh = rooms[0]
        self.spawn = (sx + sw // 2, sy + sh // 2)
        gx, gy, gw, gh = rooms[-1]
        self.stairs = (gx + gw // 2, gy + gh // 2)
        self.px, self.py = self.spawn
        self.tiles[self.stairs[1]][self.stairs[0]] = '>'

        occupied = {self.spawn, self.stairs}

        n_mon = min(3 + self.depth, 9)
        n_items = self.rng.randint(3, 5)
        floor_tiles = [(x, y) for y in range(H) for x in range(W)
                       if self.tiles[y][x] == '.' and (x, y) not in occupied]

        placed = 0
        tries = 0
        while placed < n_mon and tries < 400 and floor_tiles:
            tries += 1
            x, y = self.rng.choice(floor_tiles)
            if (x, y) in occupied:
                continue
            if abs(x - self.px) + abs(y - self.py) < 3:
                continue
            occupied.add((x, y))
            self.monsters.append(self._make_monster(self._pick_kind(), x, y))
            placed += 1

        placed = 0
        tries = 0
        while placed < n_items and tries < 400 and floor_tiles:
            tries += 1
            x, y = self.rng.choice(floor_tiles)
            if (x, y) in occupied:
                continue
            occupied.add((x, y))
            kind = self.rng.choice(list(ITEM_TYPES.keys()))
            self.items.append({'kind': kind, 'x': x, 'y': y})
            placed += 1

        self.compute_fov()

    def _overlaps(self, x, y, w, h, rooms):
        for (x2, y2, w2, h2) in rooms:
            if x < x2 + w2 + 1 and x2 < x + w + 1 and \
               y < y2 + h2 + 1 and y2 < y + h + 1:
                return True
        return False

    def _tunnel(self, x1, y1, x2, y2):
        x, y = x1, y1
        self.tiles[y][x] = '.'
        while x != x2:
            x += sign(x2 - x)
            self.tiles[y][x] = '.'
        while y != y2:
            y += sign(y2 - y)
            self.tiles[y][x] = '.'

    def _pick_kind(self):
        d = self.depth
        kinds = ['rat']
        if d >= 2:
            kinds += ['orc']
        if d >= 3:
            kinds += ['orc', 'wraith']
        if d >= 5:
            kinds += ['wraith']
        return self.rng.choice(kinds)

    def _make_monster(self, kind, x, y):
        base = MONSTER_TYPES[kind]
        hp = base['hp'] + 2 * (self.depth - 1)
        dmg = base['dmg'] + (self.depth - 1) // 2
        return {'kind': kind, 'glyph': base['glyph'], 'x': x, 'y': y,
                'hp': hp, 'max_hp': hp, 'dmg': dmg, 'xp': base['xp'],
                'wake': base['wake'], 'flee': base['flee'],
                'fast': base['fast'], 'awake': False}

    # ---- queries ---------------------------------------------------------

    def monster_at(self, x, y):
        for m in self.monsters:
            if m['x'] == x and m['y'] == y:
                return m
        return None

    def item_at(self, x, y):
        for it in self.items:
            if it['x'] == x and it['y'] == y:
                return it
        return None

    def flood_reachable(self, sx=None, sy=None):
        """BFS over non-wall tiles from spawn (or given point). Pure rules."""
        if sx is None:
            sx, sy = self.spawn
        start = (sx, sy)
        if self.tiles[sy][sx] == '#':
            return set()
        seen = set()
        stack = [start]
        while stack:
            x, y = stack.pop()
            if (x, y) in seen:
                continue
            seen.add((x, y))
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < W and 0 <= ny < H and self.tiles[ny][nx] != '#':
                    stack.append((nx, ny))
        return seen

    # ---- field of view ----------------------------------------------------

    def _los(self, x0, y0, x1, y1):
        """Bresenham line of sight; False if a wall blocks before endpoint."""
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = sign(x1 - x0)
        sy = sign(y1 - y0)
        err = dx - dy
        x, y = x0, y0
        while (x, y) != (x1, y1):
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x += sx
            if e2 < dx:
                err += dx
                y += sy
            if (x, y) == (x1, y1):
                break
            if self.tiles[y][x] == '#':
                return False
        return True

    def compute_fov(self):
        self.visible = set()
        r = FOV_RADIUS
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                x, y = self.px + dx, self.py + dy
                if not (0 <= x < W and 0 <= y < H):
                    continue
                if dx * dx + dy * dy > r * r:
                    continue
                if self._los(self.px, self.py, x, y):
                    self.visible.add((x, y))
                    self.seen.add((x, y))

    # ---- actions -----------------------------------------------------------

    def say(self, text):
        self.msgs.append(text)
        if len(self.msgs) > 4:
            self.msgs = self.msgs[-4:]

    def gain_xp(self, amount):
        self.xp += amount
        self.score += amount
        while self.xp >= self.xp_next:
            self.xp -= self.xp_next
            self.level += 1
            self.max_hp += 4
            self.p_dmg += 1
            self.hp = min(self.max_hp, self.hp + 10)
            self.xp_next = self.level * 12
            self.say("You feel stronger! Level %d." % self.level)

    def check_pickup(self):
        it = self.item_at(self.px, self.py)
        if it is None:
            return
        self.items.remove(it)
        self.score += 3
        if it['kind'] == 'potion':
            heal = max(self.max_hp // 2, 8)
            self.hp = min(self.max_hp, self.hp + heal)
            self.say("You quaff a potion. +%d HP." % heal)
        elif it['kind'] == 'whetstone':
            self.p_dmg += 1
            self.say("You sharpen your blade. +1 damage.")
        elif it['kind'] == 'charm':
            self.max_hp += 2
            self.hp += 2
            self.say("A vital charm. +2 max HP.")

    def try_move(self, dx, dy):
        """Move or bump-attack. Returns True if the player did something."""
        nx, ny = self.px + dx, self.py + dy
        if not (0 <= nx < W and 0 <= ny < H):
            return False
        if self.tiles[ny][nx] == '#':
            return False
        m = self.monster_at(nx, ny)
        if m is not None:
            m['hp'] -= self.p_dmg
            if m['hp'] <= 0:
                self.monsters.remove(m)
                self.kills += 1
                self.say("You kill the %s! +%d xp" % (m['kind'], m['xp']))
                self.gain_xp(m['xp'])
            else:
                self.say("You hit the %s for %d." % (m['kind'], self.p_dmg))
            return True
        self.px, self.py = nx, ny
        self.check_pickup()
        if self.tiles[ny][nx] == '>':
            self.depth += 1
            self.score += 25
            self.say("You descend to depth %d." % self.depth)
            self._gen_level()
        return True

    def _can_walk_to(self, m, dx, dy):
        nx, ny = m['x'] + dx, m['y'] + dy
        if not (0 <= nx < W and 0 <= ny < H):
            return False
        if self.tiles[ny][nx] == '#':
            return False
        if (nx, ny) == (self.px, self.py):
            return False
        other = self.monster_at(nx, ny)
        return other is None

    def _monster_step(self, m, dx, dy, allow_attack):
        nx, ny = m['x'] + dx, m['y'] + dy
        if (nx, ny) == (self.px, self.py):
            if allow_attack:
                self.hp -= m['dmg']
                self.say("The %s hits you for %d." % (m['kind'], m['dmg']))
            return True
        if self._can_walk_to(m, dx, dy):
            m['x'], m['y'] = nx, ny
        return False

    def _chase_step(self, m, allow_attack):
        """One step toward the player, or an attack if adjacent.

        Returns True as soon as the monster attacks or moves, so it never
        takes more than one step per call.
        """
        px, py = self.px, self.py
        adx, ady = abs(px - m['x']), abs(py - m['y'])
        sx, sy = sign(px - m['x']), sign(py - m['y'])
        order = []
        if adx >= ady:
            if sx:
                order.append((sx, 0))
            if sy:
                order.append((0, sy))
        else:
            if sy:
                order.append((0, sy))
            if sx:
                order.append((sx, 0))
        for dx, dy in order:
            before = (m['x'], m['y'])
            if self._monster_step(m, dx, dy, allow_attack):
                return True
            if (m['x'], m['y']) != before:
                return True
        return False

    def _monster_act(self, m, allow_attack=True):
        px, py = self.px, self.py

        if m['flee'] and m['hp'] <= 3:
            # Wounded rats try to increase distance; cornered, they fight.
            cands = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                     if (dx, dy) != (0, 0)]
            cands.sort(key=lambda d: -(abs(px - (m['x'] + d[0])) +
                                       abs(py - (m['y'] + d[1]))))
            for d in cands:
                if self._can_walk_to(m, d[0], d[1]):
                    m['x'] += d[0]
                    m['y'] += d[1]
                    return
            # cornered: fall through and behave normally

        before = (m['x'], m['y'])
        self._chase_step(m, allow_attack)
        moved = (m['x'], m['y']) != before
        # Fast monsters sometimes get a bonus step after a normal move.
        # The bonus step can close distance but never attacks.
        if moved and m['fast'] and self.rng.random() < m['fast']:
            self._chase_step(m, allow_attack=False)

    def monsters_turn(self):
        for m in list(self.monsters):
            if m not in self.monsters:
                continue
            if not m['awake']:
                if abs(self.px - m['x']) + abs(self.py - m['y']) <= m['wake']:
                    m['awake'] = True
                else:
                    continue
            self._monster_act(m)

    def end_turn(self):
        """Everything that happens after the player's action."""
        self.monsters_turn()
        self.compute_fov()


# ----------------------------------------------------------------------------
# Terminal I/O layer (all curses-free, ANSI only)
# ----------------------------------------------------------------------------

MOVES = {
    'h': (-1, 0), 'left': (-1, 0),
    'j': (0, 1), 'down': (0, 1),
    'k': (0, -1), 'up': (0, -1),
    'l': (1, 0), 'right': (1, 0),
    'y': (-1, -1), 'u': (1, -1),
    'b': (-1, 1), 'n': (1, 1),
}
WAIT_KEYS = {'.', ' ', '5'}

COL_FLOOR_VIS = 243
COL_FLOOR_MEM = 237
COL_WALL_VIS = 145
COL_WALL_MEM = 238
COL_STAIR_VIS = 226
COL_STAIR_MEM = 100
COL_PLAYER = 230
COL_MON = {'rat': 173, 'orc': 208, 'wraith': 51}
COL_ITEM = {'potion': 196, 'whetstone': 250, 'charm': 201}


def fg(code):
    return '\x1b[38;5;%dm' % code


class Terminal:
    """Owns every byte written to / read from the terminal."""

    def __init__(self):
        self.nt = (sys.platform.startswith('win'))
        if self.nt:
            self._enable_vt()
            import msvcrt
            self.msvcrt = msvcrt
        else:
            import termios
            import tty
            self.termios = termios
            self.tty = tty
            self.fd = sys.stdin.fileno()
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)

    def _enable_vt(self):
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)

    def close(self):
        if not self.nt:
            self.termios.tcsetattr(self.fd, self.termios.TCSADRAIN, self.old)
        sys.stdout.write('\x1b[0m\x1b[?25h\n')
        sys.stdout.flush()

    def get_key(self):
        if self.nt:
            if not self.msvcrt.kbhit():
                return None
            ch = self.msvcrt.getwch()
            if ch in ('\x00', '\xe0'):
                ch2 = self.msvcrt.getwch()
                return {'H': 'up', 'P': 'down', 'K': 'left',
                        'M': 'right'}.get(ch2)
            return ch
        # Read the raw fd, not sys.stdin: sys.stdin's text buffer can hold
        # bytes that select() can't see, which drops arrow keys and makes
        # fast keypresses wait until the next key arrives.
        import select
        if not select.select([self.fd], [], [], 0.03)[0]:
            return None
        ch = os.read(self.fd, 1).decode(errors='ignore')
        if ch == '\x1b':
            if select.select([self.fd], [], [], 0.01)[0]:
                seq = os.read(self.fd, 2).decode(errors='ignore')
                if seq[:1] == '[':
                    return {'A': 'up', 'B': 'down', 'C': 'right',
                            'D': 'left'}.get(seq[1:2])
            return None
        return ch

    def render(self, g, dead=False):
        out = ['\x1b[H']
        for y in range(H):
            row = []
            for x in range(W):
                vis = (x, y) in g.visible
                mem = (x, y) in g.seen
                ch, col = ' ', 250
                t = g.tiles[y][x]
                if t == '#':
                    ch, col = '#', COL_WALL_VIS if vis else COL_WALL_MEM
                elif t == '>':
                    if vis:
                        ch, col = '>', COL_STAIR_VIS
                    elif mem:
                        ch, col = '>', COL_STAIR_MEM
                elif vis or mem:
                    ch, col = '.', COL_FLOOR_VIS if vis else COL_FLOOR_MEM
                if vis:
                    it = g.item_at(x, y)
                    if it is not None:
                        ch = ITEM_TYPES[it['kind']]
                        col = COL_ITEM[it['kind']]
                    m = g.monster_at(x, y)
                    if m is not None:
                        ch, col = m['glyph'], COL_MON[m['kind']]
                if vis and (x, y) == (g.px, g.py):
                    ch, col = '@', COL_PLAYER
                row.append('%s%s' % (fg(col), ch))
            out.append(''.join(row) + '\x1b[0m\n')

        out.append('\n')
        for line in g.msgs[-2:]:
            out.append(line[:W - 1] + '\n')

        bar_len = 12
        filled = max(0, min(bar_len, g.hp * bar_len // g.max_hp))
        bar = '#' * filled + '-' * (bar_len - filled)
        out.append('\n Depth %d  HP [%s] %d/%d  Lvl %d  XP %d/%d  Score %d'
                   '\n' % (g.depth, bar, g.hp, g.max_hp, g.level, g.xp,
                           g.xp_next, g.score))

        if dead:
            msg = ' *** YOU DIED — depth %d, score %d — press q to quit *** '
            out.append('\n' + msg % (g.depth, g.score) + '\n')

        sys.stdout.write(''.join(out) + '\x1b[J')
        sys.stdout.flush()


# ----------------------------------------------------------------------------
# Tests (pure rules; no TTY required)
# ----------------------------------------------------------------------------

def _blank_game():
    g = Game(1)
    g.tiles = [['#'] * W for _ in range(H)]
    g.monsters = []   # drop the generated level's monsters and items too
    g.items = []
    g.msgs = []
    return g


def _carve_row(g, y, x0, x1):
    for x in range(x0, x1 + 1):
        g.tiles[y][x] = '.'


def test_reachability_30_seeds():
    failures = []
    for seed in range(1, 31):
        g = Game(seed)
        reach = g.flood_reachable()
        if g.spawn not in reach:
            failures.append('seed %d: spawn unreachable' % seed)
        if g.stairs not in reach:
            failures.append('seed %d: stairs %s unreachable' % (seed, g.stairs))
        for m in g.monsters:
            if (m['x'], m['y']) not in reach:
                failures.append('seed %d: monster %s unreachable'
                                % (seed, (m['x'], m['y'])))
        for it in g.items:
            if (it['x'], it['y']) not in reach:
                failures.append('seed %d: item %s unreachable'
                                % (seed, (it['x'], it['y'])))
        if g.tiles[g.stairs[1]][g.stairs[0]] != '>':
            failures.append('seed %d: no stairs glyph placed' % seed)
    assert not failures, 'reachability failed:\n' + '\n'.join(failures[:10])
    assert g.monsters and g.items, 'generator placed nothing'


def test_wall_blocking():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 1, 10
    g.tiles[3][3] = '#'
    g.tiles[10][2] = '#'
    assert g.try_move(1, 0) is False, 'player walked into a wall'
    assert (g.px, g.py) == (1, 10), 'player position changed into wall'


def test_los_and_fov():
    g = _blank_game()
    _carve_row(g, 10, 1, 40)
    g.px, g.py = 1, 10
    g.compute_fov()
    assert (1, 10) in g.visible, 'own tile not visible'
    assert (4, 10) in g.visible, 'nearby floor not visible'
    g.tiles[10][6] = '#'
    g.compute_fov()
    assert (6, 10) in g.visible, 'wall itself should be visible'
    assert (7, 10) not in g.visible, 'tile behind wall is visible'
    assert (10, 10) not in g.visible, 'tile behind wall is visible'
    # remembered layer: tile seen earlier stays in seen after we leave
    assert (4, 10) in g.seen, 'seen layer not populated'
    g.px = 1
    g.tiles[10][6] = '.'
    g.compute_fov()
    assert (4, 10) in g.seen and (4, 10) in g.visible


def test_combat_xp_and_leveling():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 1, 10
    m = g._make_monster('orc', 2, 10)
    m['awake'] = True
    g.monsters.append(m)
    hp0, dmg0 = g.hp, g.p_dmg
    g.try_move(1, 0)
    assert m['hp'] == m['max_hp'] - dmg0, 'bump attack did wrong damage'
    assert (g.px, g.py) == (1, 10), 'player moved onto monster without kill'
    g.monsters_turn()
    assert g.hp == hp0 - m['dmg'], 'monster did not counterattack'
    lvl0, dmg_l, hp_l = g.level, g.p_dmg, g.max_hp
    g.gain_xp(1000)
    assert g.level > lvl0, 'no level up from 1000 xp'
    assert g.p_dmg > dmg_l and g.max_hp > hp_l, 'stats did not improve'
    # kill path grants xp
    g2 = _blank_game()
    _carve_row(g2, 10, 1, 20)
    g2.px, g2.py = 1, 10
    m2 = g2._make_monster('rat', 2, 10)
    m2['hp'] = 1
    g2.monsters.append(m2)
    g2.try_move(1, 0)
    assert g2.kills == 1 and g2.xp > 0 and not g2.monsters, 'kill/xp broken'


def test_monster_wake_and_flee():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 15, 10
    m = g._make_monster('rat', 2, 10)   # 13 tiles away, wake is 4
    g.monsters.append(m)
    g.monsters_turn()
    assert not m['awake'] and m['x'] == 2, 'sleeping rat acted'
    g.px, g.py = 6, 10
    g.monsters_turn()
    assert m['awake'], 'rat did not wake when player got close'
    # wounded rat flees: player adjacent, rat at hp<=3 should run away
    g2 = _blank_game()
    _carve_row(g2, 10, 1, 20)
    g2.px, g2.py = 5, 10
    r = g2._make_monster('rat', 3, 10)
    r['hp'] = 2
    r['awake'] = True
    g2.monsters.append(r)
    g2.monsters_turn()
    assert r['x'] == 2, 'wounded rat did not flee (x=%d)' % r['x']
    g2.monsters_turn()
    assert r['x'] == 1, 'wounded rat stopped fleeing (x=%d)' % r['x']


def test_monster_one_step_per_turn():
    # L-shaped corridor: row 10 (x 1..5), column x=5 (y 5..10), row 5 (x 5..10).
    # The orc steps right into the corner, where its next x-step is a wall.
    # The old code then took a second step up in the same turn.
    g = _blank_game()
    _carve_row(g, 10, 1, 5)
    _carve_row(g, 5, 5, 10)
    for y in range(5, 11):
        g.tiles[y][5] = '.'
    g.px, g.py = 10, 5
    m = g._make_monster('orc', 4, 10)
    m['awake'] = True
    g.monsters.append(m)
    g.monsters_turn()
    assert (m['x'], m['y']) == (5, 10), \
        'monster moved more than one tile: %s' % ((m['x'], m['y']),)


def test_descend_scales_and_regenerates():
    g = Game(7)
    g.monsters = []   # keep monsters from blocking the step onto the stairs
    sx, sy = g.stairs
    d0 = g.depth
    # stand on an open neighbour of the stairs, then step onto them
    nbrs = [(dx, dy) for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))
            if g.tiles[sy + dy][sx + dx] != '#']
    assert nbrs, 'stairs have no open neighbour'
    dx, dy = nbrs[0]
    g.px, g.py = sx + dx, sy + dy
    assert g.try_move(-dx, -dy), 'could not step onto stairs'
    assert g.depth == d0 + 1, 'stairs did not descend'
    reach = g.flood_reachable()
    assert g.stairs in reach and g.spawn in reach, 'new level malformed'


def run_tests():
    tests = [
        ('reachability across 30 seeds', test_reachability_30_seeds),
        ('wall blocks movement', test_wall_blocking),
        ('line of sight / FOV / memory', test_los_and_fov),
        ('bump combat, counterattack, XP, leveling', test_combat_xp_and_leveling),
        ('monster wake radius and flee behaviour', test_monster_wake_and_flee),
        ('monster takes one step per turn', test_monster_one_step_per_turn),
        ('descend regenerates a connected level', test_descend_scales_and_regenerates),
    ]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print('  ok   %s' % name)
        except AssertionError as e:
            failed += 1
            print('  FAIL %s\n       %s' % (name, e))
        except Exception as e:
            failed += 1
            print('  ERROR %s: %r' % (name, e))
    if failed:
        print('%d test(s) failed.' % failed)
        return False
    print('All tests passed.')
    return True


# ----------------------------------------------------------------------------
# Main game loop
# ----------------------------------------------------------------------------

# render() draws H map rows, a blank, 2 messages, a blank and the status bar,
# plus a blank and the death banner when dead. Its trailing newline leaves the
# cursor on row H + 8. With fewer rows the terminal scrolls and every
# home-cursor redraw lands in the wrong place.
NEED_COLS, NEED_ROWS = W, H + 8


def terminal_problem():
    """Return a reason the game can't draw here, or None if it can."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return 'needs an interactive terminal (stdin/stdout is not a TTY).'
    import shutil
    cols, rows = shutil.get_terminal_size()
    if cols < NEED_COLS or rows < NEED_ROWS:
        return ('terminal is %dx%d, needs at least %dx%d. Enlarge the window '
                'or shrink the font (Cmd/Ctrl -).'
                % (cols, rows, NEED_COLS, NEED_ROWS))
    return None


def main():
    if '--test' in sys.argv:
        sys.exit(0 if run_tests() else 1)

    problem = terminal_problem()
    if problem:
        sys.exit('Depths of the Dead ' + problem)

    seed = random.randrange(1, 10 ** 6)
    game = Game(seed)
    term = Terminal()
    try:
        sys.stdout.write('\x1b[?25l\x1b[2J')
        sys.stdout.flush()
        while True:
            dead = game.hp <= 0
            term.render(game, dead=dead)
            if dead:
                while True:
                    k = term.get_key()
                    if k is None:
                        time.sleep(0.03)
                        continue
                    if k == 'q':
                        return
                    break
                continue
            key = term.get_key()
            if key is None:
                time.sleep(0.03)
                continue
            if key == 'q':
                return
            if key in MOVES:
                dx, dy = MOVES[key]
                if game.try_move(dx, dy):
                    game.end_turn()
            elif key in WAIT_KEYS:
                game.end_turn()
    except KeyboardInterrupt:
        pass
    finally:
        term.close()


if __name__ == '__main__':
    main()
