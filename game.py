#!/usr/bin/env python3
"""
DEPTHS OF THE DEAD — a single-file terminal roguelike.

Run:            python3 game.py
Replay a map:   python3 game.py --seed 12345
Run self-tests: python3 game.py --test

Controls:
  h/j/k/l or arrow keys (plus y/u/b/n diagonals) : move / bump-attack
  . or space                                      : wait a turn
  d                                               : drink a potion
  t then a direction                              : throw a dagger
  x                                               : look around (no turn)
  o                                               : options (fog, difficulty...)
  e                                               : escape (needs an amulet)
  m                                               : map overview (no turn)
  q                                               : quit (the run is still scored)
  Stepping onto '>' takes stairs to the next depth. Permadeath applies.
  High scores are kept in ~/.depths_scores.json.

Architecture:
  - Pure rules (Game): dungeon generation, movement, combat, FOV, XP.
    No I/O anywhere in this class; fully testable headless.
  - Terminal I/O lives in the Terminal class and main(), guarded by os checks.
"""

import argparse
import json
import os
import sys
import math
import random
import time

# ----------------------------------------------------------------------------
# Pure rules layer (no terminal I/O in here)
# ----------------------------------------------------------------------------

W = 64            # map width (fits the 64-column screen as is)
H = 44            # map height; taller than the screen, so the view scrolls
VIEW_H = 22       # map rows drawn on screen
AREA_SCALE = H // VIEW_H   # rooms, monsters and items scale with map area
FOV_RADIUS = 8
MAX_POTIONS = 3
LOSE_TRACK_TURNS = 5   # turns out of sight before a monster gives up
REGEN_TURNS = 5        # you regain 1 HP every this many turns
BOSS_EVERY = 8         # every 8th depth: no stairs, an amulet and its lich
AMULET_BONUS = 250
SPLIT_MIN_HP = 4       # slimes left with less than this don't split
START_DAGGERS = 2
MAX_DAGGERS = 5
THROW_RANGE = 6

MONSTER_TYPES = {
    # fast: chance of a bonus step after moving.
    # slow: moves only every other turn (still attacks every turn).
    'rat':    dict(glyph='r', hp=6,  dmg=2, xp=5,  wake=4, flee=True,
                   fast=0.0,  slow=False),
    'orc':    dict(glyph='o', hp=14, dmg=4, xp=12, wake=6, flee=False,
                   fast=0.0,  slow=True),
    'wraith': dict(glyph='W', hp=9,  dmg=6, xp=18, wake=8, flee=False,
                   fast=0.25, slow=False),
    # splits: a hit that leaves >= SPLIT_MIN_HP splits off a copy.
    'slime':  dict(glyph='s', hp=12, dmg=2, xp=4,  wake=4, flee=False,
                   fast=0.0,  slow=False, splits=True),
    # ranged: shoots you from up to this many tiles when it can see you.
    'archer': dict(glyph='a', hp=8,  dmg=3, xp=14, wake=7, flee=False,
                   fast=0.0,  slow=False, ranged=5),
    # hidden: you only see it when it's next to you, or just after a hit.
    'shade':  dict(glyph='S', hp=10, dmg=5, xp=16, wake=5, flee=False,
                   fast=0.0,  slow=False, hidden=True),
    # drain: each bite heals it by half the damage dealt (up to max HP).
    'vampire': dict(glyph='V', hp=16, dmg=5, xp=30, wake=8, flee=False,
                    fast=0.0,  slow=False, drain=True),
    # boss: never in the random spawn pool; placed only on boss depths.
    'lich':   dict(glyph='L', hp=30, dmg=5, xp=100, wake=10, flee=False,
                   fast=0.0,  slow=False, boss=True),
}

ITEM_TYPES = {
    # kind:       glyph
    'potion':    '!',
    'whetstone': '/',
    'charm':     '*',
    'amulet':    '"',
    'dagger':    ')',
    'scroll':    '?',
}
# Random floor items; repeats weight the odds. Never the amulet.
RANDOM_ITEMS = ['potion'] * 3 + ['whetstone'] * 2 + ['charm'] * 2 + \
    ['dagger'] * 2 + ['scroll']

# Settings. Defaults keep every feature on; see options_menu() for the screen.
DEFAULT_SETTINGS = {'fog': True, 'difficulty': 'normal',
                    'slow_orcs': True, 'regen': True}
SETTING_CHOICES = {'fog': [True, False],
                   'difficulty': ['easy', 'normal', 'hard'],
                   'slow_orcs': [True, False],
                   'regen': [True, False]}
DIFFICULTY_SCALE = {'easy': 0.75, 'normal': 1.0, 'hard': 1.25}


def sign(v):
    return (v > 0) - (v < 0)


def valid_setting(key, value):
    """value is one of the choices for key, with the same type (so JSON 1
    isn't taken for True)."""
    return any(type(value) is type(c) and value == c
               for c in SETTING_CHOICES.get(key, ()))


def kinds_at(depth):
    """Spawn pool for a depth. Repeats weight the odds."""
    kinds = ['rat']
    if depth >= 2:
        kinds += ['orc', 'slime']
    if depth >= 3:
        kinds += ['orc', 'wraith', 'archer']
    if depth >= 4:
        kinds += ['shade']
    if depth >= 5:
        kinds += ['wraith', 'archer', 'shade']
    if depth > BOSS_EVERY:   # below the first lich
        kinds += ['vampire', 'vampire']
    return kinds


def monster_stats(kind, depth, scale=1.0):
    """(hp, dmg) for a monster kind at a depth, times the difficulty scale
    (rounded half up, at least 1). The single scaling rule."""
    base = MONSTER_TYPES[kind]
    hp = base['hp'] + 2 * (depth - 1)
    dmg = base['dmg'] + (depth - 1) // 2
    return max(1, int(hp * scale + 0.5)), max(1, int(dmg * scale + 0.5))


def is_boss_depth(depth):
    return depth % BOSS_EVERY == 0


def next_boss_depth(depth):
    """The boss depth at or below this one (8 for depths 1-8, 16 for 9-16)."""
    return ((depth - 1) // BOSS_EVERY + 1) * BOSS_EVERY


def potion_heal(max_hp):
    return max(max_hp // 2, 8)


class Game:
    """All game rules. Deterministic given a seed. Contains zero I/O."""

    def __init__(self, seed, settings=None):
        self.settings = dict(DEFAULT_SETTINGS)
        for k, v in (settings or {}).items():
            if valid_setting(k, v):
                self.settings[k] = v
        # Any non-default setting during the run marks its score entry.
        self.custom = self.settings != DEFAULT_SETTINGS
        self.seed = seed
        self.rng = random.Random(seed)
        self.depth = 1
        self.level = 1
        self.xp = 0
        self.xp_next = 10
        self.max_hp = 24
        self.hp = 24
        self.p_dmg = 4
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
        self.rooms = []
        self.links = []      # (room index, room index) pairs joined by tunnels
        self.potions = 0
        self.daggers = START_DAGGERS
        self.turns = 0       # player turns taken; drives HP regen
        self.flash = set()   # tiles hit this turn; the renderer highlights them
        self.killer = None   # kind of the last monster that hit the player
        self.amulets = 0
        self.escaped = False   # the run ended by escaping (a win)
        self._gen_level()
        self.say("Find the stairs '>'. Press ? for help, items and foes.")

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
        while len(rooms) < 12 * AREA_SCALE and attempts < 400 * AREA_SCALE:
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

        # The chain above is a single path. Join a few non-consecutive rooms
        # too, so levels have loops to circle round and escape through.
        self.rooms = rooms
        self.links = [(i - 1, i) for i in range(1, len(rooms))]
        extra = [(a, b) for a in range(len(rooms))
                 for b in range(a + 2, len(rooms))]
        n_extra = rng.randint(2 * AREA_SCALE, 3 * AREA_SCALE)
        for a, b in rng.sample(extra, min(len(extra), n_extra)):
            ax, ay, aw, ah = rooms[a]
            bx, by, bw, bh = rooms[b]
            self._tunnel(ax + aw // 2, ay + ah // 2, bx + bw // 2, by + bh // 2)
            self.links.append((a, b))

        sx, sy, sw, sh = rooms[0]
        self.spawn = (sx + sw // 2, sy + sh // 2)
        gx, gy, gw, gh = rooms[-1]
        goal = (gx + gw // 2, gy + gh // 2)
        self.px, self.py = self.spawn
        occupied = {self.spawn, goal}
        if not is_boss_depth(self.depth):
            self.stairs = goal
            self.tiles[goal[1]][goal[0]] = '>'
        else:
            # Boss depth: no stairs until the amulet is taken. The amulet
            # sits in the last room with the lich beside it.
            self.stairs = None
            self.items.append({'kind': 'amulet', 'x': goal[0], 'y': goal[1]})
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1),
                           (1, 1), (-1, -1), (1, -1), (-1, 1)):
                lx, ly = goal[0] + dx, goal[1] + dy
                if self.tiles[ly][lx] == '.' and (lx, ly) not in occupied:
                    self.monsters.append(self._make_monster('lich', lx, ly))
                    occupied.add((lx, ly))
                    break

        n_mon = min(3 + self.depth, 9) * AREA_SCALE
        n_items = self.rng.randint(3 * AREA_SCALE, 5 * AREA_SCALE)
        floor_tiles = [(x, y) for y in range(H) for x in range(W)
                       if self.tiles[y][x] == '.' and (x, y) not in occupied]

        placed = 0
        tries = 0
        while placed < n_mon and tries < 400 * AREA_SCALE and floor_tiles:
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
        while placed < n_items and tries < 400 * AREA_SCALE and floor_tiles:
            tries += 1
            x, y = self.rng.choice(floor_tiles)
            if (x, y) in occupied:
                continue
            occupied.add((x, y))
            kind = self.rng.choice(RANDOM_ITEMS)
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
        return self.rng.choice(kinds_at(self.depth))

    def _make_monster(self, kind, x, y):
        base = MONSTER_TYPES[kind]
        hp, dmg = monster_stats(kind, self.depth,
                                DIFFICULTY_SCALE[self.settings['difficulty']])
        return {'kind': kind, 'glyph': base['glyph'], 'x': x, 'y': y,
                'hp': hp, 'max_hp': hp, 'dmg': dmg, 'xp': base['xp'],
                'wake': base['wake'], 'flee': base['flee'],
                'fast': base['fast'], 'tick': False,
                'slow': base['slow'] and self.settings['slow_orcs'],
                'awake': False,
                'tx': x, 'ty': y,   # where it last saw the player
                'lost': 0,          # turns since it last saw the player
                'splits': base.get('splits', False),
                'ranged': base.get('ranged', 0),
                'hidden': base.get('hidden', False),
                'revealed_until': -1}   # hidden monsters show up to this turn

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

    def set_setting(self, key, value):
        self.settings[key] = value
        if self.settings != DEFAULT_SETTINGS:
            self.custom = True
        self.compute_fov()   # fog may have changed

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

    def say(self, text, kind='info'):
        """Queue a message. kind (info/hurt/kill/good) picks its colour."""
        self.msgs.append((text, kind))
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
            self.xp_next = self.level * 10
            self.say("You feel stronger! Level %d." % self.level, 'good')

    def check_pickup(self):
        here = [it for it in self.items
                if (it['x'], it['y']) == (self.px, self.py)]
        for it in here:
            self._pickup(it)

    def boss_alive(self):
        return any(MONSTER_TYPES[m['kind']].get('boss') for m in self.monsters)

    def _pickup(self, it):
        if it['kind'] == 'amulet' and self.boss_alive():
            self.say("The amulet is bound by the lich's will. Destroy it!",
                     'warn')
            return
        if it['kind'] == 'potion' and self.potions >= MAX_POTIONS:
            self.say("A potion. Your pack is full.")
            return   # stays on the floor to come back for
        if it['kind'] == 'dagger' and self.daggers >= MAX_DAGGERS:
            self.say("A dagger. You can't carry more.")
            return
        self.items.remove(it)
        if it['kind'] == 'dagger':   # no score: thrown daggers come back
            self.daggers += 1
            self.say("You pick up a dagger (%d/%d)."
                     % (self.daggers, MAX_DAGGERS), 'good')
            return
        self.score += 3
        if it['kind'] == 'potion':
            self.potions += 1
            self.say("You pack a potion (%d/%d). d drinks."
                     % (self.potions, MAX_POTIONS), 'good')
        elif it['kind'] == 'whetstone':
            self.p_dmg += 1
            self.say("You sharpen your blade. +1 damage.", 'good')
        elif it['kind'] == 'charm':
            self.max_hp += 2
            self.hp += 2
            self.say("A vital charm. +2 max HP.", 'good')
        elif it['kind'] == 'scroll':
            self._reveal_layout()
            self.say("The scroll reveals this level's layout.", 'good')
        elif it['kind'] == 'amulet':
            self.amulets += 1
            self.score += AMULET_BONUS
            self.stairs = (it['x'], it['y'])        # the way on opens here
            self.tiles[it['y']][it['x']] = '>'
            self.say("You take the Amulet! Stairs open below.", 'kill')
            self.say("e escapes (score x%d), or go deeper." % self.amulets,
                     'good')

    def escape(self):
        """End the run as a win, score times amulets held. Returns True if
        allowed (you need at least one amulet)."""
        if self.amulets == 0:
            self.say("You need an amulet to escape.")
            return False
        self.score *= self.amulets
        self.escaped = True
        return True

    def _reveal_layout(self):
        """Mark every open tile, and every wall touching one, as seen."""
        for y in range(H):
            for x in range(W):
                if self.tiles[y][x] != '#':
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if 0 <= x + dx < W and 0 <= y + dy < H:
                                self.seen.add((x + dx, y + dy))

    def drink(self):
        """Drink a potion from the pack. Returns True if it used a turn."""
        self.flash = set()
        if self.potions == 0:
            self.say("You have no potions.")
            return False
        if self.hp >= self.max_hp:
            self.say("You're already at full health.")
            return False
        self.potions -= 1
        before = self.hp
        self.hp = min(self.max_hp, self.hp + potion_heal(self.max_hp))
        self.say("You drink a potion. +%d HP." % (self.hp - before), 'good')
        self.check_pickup()   # a slot just freed: grab a potion underfoot
        return True

    def throw(self, dx, dy):
        """Throw a dagger up to THROW_RANGE tiles. It hits the first monster
        in line, or stops before a wall, and lands where it stopped.
        Returns True if it used a turn."""
        self.flash = set()
        if self.daggers == 0:
            self.say("You have no daggers.")
            return False
        x, y = self.px, self.py
        target = None
        for _ in range(THROW_RANGE):
            nx, ny = x + dx, y + dy
            if not (0 <= nx < W and 0 <= ny < H) or self.tiles[ny][nx] == '#':
                break
            x, y = nx, ny
            target = self.monster_at(x, y)
            if target is not None:
                break
        if (x, y) == (self.px, self.py):
            self.say("There's a wall right there.")
            return False
        self.daggers -= 1
        self.items.append({'kind': 'dagger', 'x': x, 'y': y})
        if target is not None:
            self._hit_monster(target, self.p_dmg, 'Your dagger hits')
        else:
            self.say("Your dagger clatters to the floor.")
        return True

    def describe(self, x, y):
        """One line about a tile, for look mode. Only says what you know."""
        if (x, y) == (self.px, self.py):
            return "You. HP %d/%d, Dmg %d." % (self.hp, self.max_hp, self.p_dmg)
        if (x, y) not in self.seen:
            if not self.settings['fog'] and self.tiles[y][x] == '#':
                return "A wall (remembered)."
            return "Unexplored."
        if (x, y) in self.visible:
            m = self.monster_at(x, y)
            if m is not None and self.can_see_monster(m):
                return "%s, %d/%d HP, hits for %d, %s." % (
                    with_article(m['kind']).capitalize(), m['hp'],
                    m['max_hp'], m['dmg'],
                    'awake' if m['awake'] else 'asleep')
            it = self.item_at(x, y)
            if it is not None:
                on = ' (on the stairs)' if self.tiles[y][x] == '>' else ''
                return {
                    'potion': "A potion: heals %d HP." % potion_heal(self.max_hp),
                    'whetstone': "A whetstone: +1 Dmg, permanent.",
                    'charm': "A charm: +2 max HP, permanent.",
                    'dagger': "A dagger: t throws it.",
                    'scroll': "A map scroll: reveals this level.",
                    'amulet': "The Amulet! Take it, then e escapes or go deeper.",
                }[it['kind']][:-1] + on + '.'
        t = self.tiles[y][x]
        what = {'#': "A wall.", '>': "Stairs down."}.get(t, "Floor.")
        return what if (x, y) in self.visible else what[:-1] + " (remembered)."

    def wait(self):
        """Skip a turn. Returns True (waiting always uses the turn)."""
        self.flash = set()
        return True

    def try_move(self, dx, dy):
        """Move or bump-attack. Returns True if the player did something."""
        self.flash = set()
        nx, ny = self.px + dx, self.py + dy
        if not (0 <= nx < W and 0 <= ny < H):
            return False
        if self.tiles[ny][nx] == '#':
            return False
        m = self.monster_at(nx, ny)
        if m is not None:
            self._hit_monster(m, self.p_dmg)
            return True
        self.px, self.py = nx, ny
        # Check for stairs *before* the pickup: taking an amulet turns its
        # tile into stairs, and that must not drop you a depth at once.
        was_stairs = self.tiles[ny][nx] == '>'
        self.check_pickup()
        if was_stairs:
            self.depth += 1
            self.score += 25
            self.say("You descend to depth %d." % self.depth)
            self._gen_level()
        return True

    def _hit_monster(self, m, dmg, who='You hit'):
        """Player damage to m: flash, reveal, kill + XP, or a slime split."""
        m['hp'] -= dmg
        self.flash.add((m['x'], m['y']))
        m['revealed_until'] = self.turns + 1   # a hit shade shows this turn
        if m['hp'] <= 0:
            self.monsters.remove(m)
            self.kills += 1
            self.say("You kill the %s! +%d xp" % (m['kind'], m['xp']), 'kill')
            self.gain_xp(m['xp'])
            if MONSTER_TYPES[m['kind']].get('boss'):
                self.say("The lich's hold on the amulet breaks!", 'good')
                for it in list(self.items):   # already standing on it?
                    if it['kind'] == 'amulet' and \
                            (it['x'], it['y']) == (self.px, self.py):
                        self._pickup(it)
            return
        # Getting hit wakes anything up, even from beyond its wake radius.
        m['awake'], m['tx'], m['ty'], m['lost'] = True, self.px, self.py, 0
        self.say("%s the %s for %d (%d/%d left)."
                 % (who, m['kind'], dmg, m['hp'], m['max_hp']))
        if m['splits'] and m['hp'] >= SPLIT_MIN_HP:
            self._split(m)

    def _split(self, m):
        """Move half of m's HP into a copy on a free neighbouring tile."""
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1),
                       (1, 1), (-1, -1), (1, -1), (-1, 1)):
            if self._can_walk_to(m, dx, dy):
                half = m['hp'] // 2
                m['hp'] -= half
                c = self._make_monster(m['kind'], m['x'] + dx, m['y'] + dy)
                c['hp'], c['max_hp'] = half, m['max_hp']
                c['awake'], c['tx'], c['ty'] = True, self.px, self.py
                self.monsters.append(c)
                self.say("The %s splits in two!" % m['kind'], 'warn')
                return

    def can_see_monster(self, m):
        """In your field of view, and for hidden kinds also next to you or
        just hit."""
        if (m['x'], m['y']) not in self.visible:
            return False
        if not m['hidden']:
            return True
        near = max(abs(self.px - m['x']), abs(self.py - m['y'])) <= 1
        return near or self.turns <= m['revealed_until']

    def _hurt_player(self, m, verb):
        self.hp -= m['dmg']
        self.killer = m['kind']
        self.flash.add((self.px, self.py))
        self.say("The %s %s you for %d." % (m['kind'], verb, m['dmg']), 'hurt')
        if (MONSTER_TYPES[m['kind']].get('drain') and self.hp > 0
                and m['hp'] < m['max_hp']):
            # Half the bite: out-hit that and you win the exchange.
            healed = min(m['dmg'] // 2, m['max_hp'] - m['hp'])
            m['hp'] += healed
            self.say("The %s drinks your blood (+%d HP)." % (m['kind'], healed),
                     'warn')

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
                self._hurt_player(m, 'hits')
            return True
        if self._can_walk_to(m, dx, dy):
            m['x'], m['y'] = nx, ny
        return False

    def _chase_step(self, m, allow_attack):
        """One step toward the monster's target (tx, ty), or an attack if the
        step lands on the player.

        Returns True as soon as the monster attacks or moves, so it never
        takes more than one step per call.
        """
        px, py = m['tx'], m['ty']
        adx, ady = abs(px - m['x']), abs(py - m['y'])
        sx, sy = sign(px - m['x']), sign(py - m['y'])
        # Diagonal first (it closes both gaps), then straight steps, longer
        # axis first. Stepping onto the player is an attack, so monsters get
        # the same 8-way reach as the player.
        order = [(sx, sy)] if sx and sy else []
        if adx >= ady:
            order += [(sx, 0), (0, sy)]
        else:
            order += [(0, sy), (sx, 0)]
        order = [d for d in order if d != (0, 0)]
        for dx, dy in order:
            before = (m['x'], m['y'])
            if self._monster_step(m, dx, dy, allow_attack):
                return True
            if (m['x'], m['y']) != before:
                return True
        return False

    def _monster_act(self, m, allow_attack=True):
        px, py = m['tx'], m['ty']   # where it thinks you are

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

        if m['ranged'] and self._sees_player(m, m['ranged']):
            if max(abs(self.px - m['x']), abs(self.py - m['y'])) > 1:
                self._hurt_player(m, 'shoots')
                return   # shooting is its whole turn; adjacent, it melees

        if m['slow']:
            m['tick'] = not m['tick']
            adjacent = max(abs(self.px - m['x']), abs(self.py - m['y'])) <= 1
            if m['tick'] and not adjacent:
                return   # resting this turn: you can outrun it

        before = (m['x'], m['y'])
        self._chase_step(m, allow_attack)
        moved = (m['x'], m['y']) != before
        # Fast monsters sometimes get a bonus step after a normal move.
        # The bonus step can close distance but never attacks.
        if moved and m['fast'] and self.rng.random() < m['fast']:
            self._chase_step(m, allow_attack=False)

    def _sees_player(self, m, radius):
        """Within radius and in line of sight. The line is traced from the
        player, like FOV, so if you can see it, it can see you."""
        dx, dy = self.px - m['x'], self.py - m['y']
        return (dx * dx + dy * dy <= radius * radius
                and self._los(self.px, self.py, m['x'], m['y']))

    def monsters_turn(self):
        for m in list(self.monsters):
            if m not in self.monsters:
                continue
            if not m['awake']:
                # Asleep: wakes only on *seeing* you within its wake radius.
                if not self._sees_player(m, m['wake']):
                    continue
                m['awake'] = True
                m['lost'] = 0
                if m['hidden']:
                    self.say("You feel watched...", 'warn')
                else:
                    self.say("The %s notices you!" % m['kind'], 'warn')
            # Awake: chases what it can see (FOV range), else your last
            # known spot; gives up after LOSE_TRACK_TURNS out of sight.
            if self._sees_player(m, max(FOV_RADIUS, m['wake'])):
                m['tx'], m['ty'], m['lost'] = self.px, self.py, 0
            else:
                m['lost'] += 1
                if m['lost'] > LOSE_TRACK_TURNS:
                    m['awake'] = False
                    continue
            self._monster_act(m)

    def end_turn(self):
        """Everything that happens after the player's action."""
        self.monsters_turn()
        self.turns += 1
        if (self.settings['regen'] and self.turns % REGEN_TURNS == 0
                and 0 < self.hp < self.max_hp):
            self.hp += 1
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
COL_MON = {'rat': 173, 'orc': 208, 'wraith': 51, 'lich': 135,
           'slime': 70, 'archer': 179, 'shade': 99, 'vampire': 125}
COL_ITEM = {'potion': 196, 'whetstone': 250, 'charm': 201, 'amulet': 226,
            'dagger': 252, 'scroll': 229}
COL_HP_OK = 71
COL_HP_LOW = 178
COL_HP_CRIT = 160
COL_MSG = {'info': 250, 'hurt': 203, 'kill': 220, 'good': 114, 'warn': 208}
COL_MON_ASLEEP = 242
COL_HIGHLIGHT = 220


def fg(code):
    return '\x1b[38;5;%dm' % code


def hp_color(hp, max_hp):
    """Green above half health, yellow above a quarter, red at or below."""
    if hp * 2 > max_hp:
        return COL_HP_OK
    if hp * 4 > max_hp:
        return COL_HP_LOW
    return COL_HP_CRIT


def camera_top(focus_y):
    """First map row on screen: the view centred on focus_y, clamped so it
    never shows rows outside the map."""
    return max(0, min(H - VIEW_H, focus_y - VIEW_H // 2))


def overview_lines(g):
    """The whole map squeezed into VIEW_H rows, two map rows per line.
    Shows what tile_glyph would (seen tiles, or walls with fog off), with
    priority @ > stairs > floor > wall. Pure, so tested."""
    rank = {'@': 4, '>': 3, '.': 2, '#': 1, ' ': 0}
    lines = []
    for sy in range(VIEW_H):
        row = []
        for x in range(W):
            best = ' '
            for y in (2 * sy, 2 * sy + 1):
                if y >= H:
                    continue
                ch = tile_glyph(g, x, y)[0]
                ch = ch if ch in rank else '.'   # items/monsters: show floor
                if (x, y) == (g.px, g.py):
                    ch = '@'
                if rank[ch] > rank[best]:
                    best = ch
            row.append(best)
        lines.append(''.join(row))
    return lines


def tile_glyph(g, x, y):
    """(char, colour) to draw at (x, y). Pure, so the fog rules are tested.

    Never-seen tiles are blank, walls included (fog of war). With fog off,
    every wall is drawn, so you see the layout, but floor, items and
    monsters still need your light. Seen-but-not-visible tiles are drawn
    dim from memory, without monsters or items.
    """
    vis = (x, y) in g.visible
    mem = (x, y) in g.seen
    if not (vis or mem):
        if not g.settings['fog'] and g.tiles[y][x] == '#':
            return '#', COL_WALL_MEM
        return ' ', 250
    t = g.tiles[y][x]
    if t == '#':
        ch, col = '#', COL_WALL_VIS if vis else COL_WALL_MEM
    elif t == '>':
        ch, col = '>', COL_STAIR_VIS if vis else COL_STAIR_MEM
    else:
        ch, col = '.', COL_FLOOR_VIS if vis else COL_FLOOR_MEM
    if vis:
        it = g.item_at(x, y)
        if it is not None and t != '>':   # stairs stay visible under items
            ch, col = ITEM_TYPES[it['kind']], COL_ITEM[it['kind']]
        m = g.monster_at(x, y)
        if m is not None and g.can_see_monster(m):
            ch = m['glyph']
            col = COL_MON[m['kind']] if m['awake'] else COL_MON_ASLEEP
        if (x, y) == (g.px, g.py):
            ch, col = '@', COL_PLAYER
    return ch, col


def help_pages(g):
    """The ? screens as lists of plain lines, all under W. Pure, so tested."""
    page1 = [
        'DEPTHS OF THE DEAD: how to play (1/2)         any key: next',
        '',
        'Goal    Depth %d: kill the lich and take its Amulet ("). Then e'
        % BOSS_EVERY,
        '        escapes (score x amulets) or go deeper: a lich every %d.'
        % BOSS_EVERY,
        'Move    hjkl or arrows, yubn diagonals. Walk into a foe to',
        '        attack it. Step onto > to go one depth deeper.',
        'Keys    . wait   d drink   t throw   x look   e escape',
        '        m map overview   o options   ? help   q quit',
        '',
        'You     HP %d/%d   Dmg %d   Level %d   XP %d/%d'
        % (g.hp, g.max_hp, g.p_dmg, g.level, g.xp, g.xp_next),
        '        Every hit you land does Dmg damage. Kills give XP.',
        '        Level up: +4 max HP, +1 Dmg and heals 10 HP.',
        ('        You regain 1 HP every %d turns.' % REGEN_TURNS
         if g.settings['regen'] else '        HP regen is off (o: options).'),
        'Pack    Potions %d/%d, daggers %d/%d (status bar: !%d )%d).'
        % (g.potions, MAX_POTIONS, g.daggers, MAX_DAGGERS, g.potions,
           g.daggers),
        '',
        'Items   !  potion     goes in your pack; d heals %d HP'
        % potion_heal(g.max_hp),
        '        /  whetstone  +1 Dmg, permanent',
        '        *  charm      +2 max HP, permanent',
        '        )  dagger     t + direction throws it %d tiles for'
        % THROW_RANGE,
        '                      your Dmg; walk over it to pick it up',
        '        ?  map scroll reveals the layout of this level',
        '        "  amulet     every %d depths; take it, then e escapes'
        % BOSS_EVERY,
        '',
        'Seed    %d  (replay this dungeon with --seed %d)' % (g.seed, g.seed),
    ]
    page2 = [
        'DEPTHS OF THE DEAD: foes (2/2)               any key: back',
        '',
        'Foes    stats at depth %d, %s. They grow 2 HP per depth and'
        % (g.depth, g.settings['difficulty']),
        '        1 Dmg every 2 depths. Dim = asleep. They wake if they',
        '        see you nearby, give up after %d turns out of sight.'
        % LOSE_TRACK_TURNS,
        '',
        '        %s  %-8s %3s  %3s  %s' % (' ', '', 'HP', 'Dmg', ''),
    ]
    scale = DIFFICULTY_SCALE[g.settings['difficulty']]
    for kind, base in MONSTER_TYPES.items():
        notes = []
        if base.get('boss'):
            boss_at = next_boss_depth(g.depth)
            hp, dmg = monster_stats(kind, boss_at, scale)
            notes.append('every %d depths; next on %d' % (BOSS_EVERY, boss_at))
        else:
            hp, dmg = monster_stats(kind, g.depth, scale)
            first = next(d for d in range(1, 100) if kind in kinds_at(d))
            if g.depth < first:
                notes.append('depth %d+' % first)
        if base['flee']:
            notes.append('flees when hurt')
        if base['fast']:
            notes.append('sometimes moves twice')
        if base['slow'] and g.settings['slow_orcs']:
            notes.append('slow, can be outrun')
        if base.get('splits'):
            notes.append('splits when hit')
        if base.get('ranged'):
            notes.append('shoots up to %d tiles' % base['ranged'])
        if base.get('hidden'):
            notes.append('unseen until adjacent')
        if base.get('drain'):
            notes.append('heals half of each bite')
        page2.append('        %s  %-8s %3d  %3d  %s'
                     % (base['glyph'], kind, hp, dmg, ', '.join(notes)))
    in_view = ['%s %d/%d' % (m['kind'], m['hp'], m['max_hp'])
               for m in g.monsters if g.can_see_monster(m)]
    page2.append('')
    page2.append(('In view ' + (', '.join(in_view) or 'no foes'))[:W - 1])
    return [page1, page2]


OPTIONS = [   # (setting key, label, what it does)
    ('fog', 'Fog of war', 'off: show every wall (the layout)'),
    ('difficulty', 'Difficulty', 'monster HP and Dmg x0.75/1/1.25'),
    ('slow_orcs', 'Slow orcs', 'orcs move every other turn'),
    ('regen', 'HP regen', '1 HP every %d turns' % REGEN_TURNS),
]


def options_lines(settings, cursor):
    """The options screen as plain lines, all under W. Pure, so tested."""
    def show(v):
        return {True: 'on', False: 'off'}.get(v, v)
    lines = ['DEPTHS OF THE DEAD: options            o, q or Esc: back', '']
    for i, (key, label, what) in enumerate(OPTIONS):
        mark = '>' if i == cursor else ' '
        default = '' if settings[key] == DEFAULT_SETTINGS[key] else '*'
        lines.append('%s %-11s %-7s %-1s %s'
                     % (mark, label, show(settings[key]), default, what))
    lines += [
        '',
        'j/k or up/down: choose.  h/l, left/right, space, Enter: change.',
        '',
        'Settings are saved for future runs. Difficulty and slow orcs',
        'apply to monsters from the next depth on. * = not the default;',
        'a run that uses any non-default setting is marked + in the',
        'high scores.',
    ]
    return lines


def status_lines(g):
    """The two status-bar lines (with colour codes). Pure, so widths are
    tested at late-game numbers."""
    bar_len = 12
    filled = max(0, min(bar_len, g.hp * bar_len // g.max_hp))
    bar = '#' * filled + '-' * (bar_len - filled)
    return [
        ' Depth %d/%d   HP [%s%s\x1b[0m] %d/%d   Dmg %d'
        % (g.depth, next_boss_depth(g.depth), fg(hp_color(g.hp, g.max_hp)),
           bar, g.hp,
           g.max_hp, g.p_dmg),
        ' Level %d   XP %d/%d   Pack %s!%d %s)%d%s\x1b[0m   Score %d   ? help'
        % (g.level, g.xp, g.xp_next, fg(COL_ITEM['potion']), g.potions,
           fg(COL_ITEM['dagger']), g.daggers,
           ' %s"%d' % (fg(COL_ITEM['amulet']), g.amulets) if g.amulets else '',
           g.score),
    ]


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
            return 'esc' if ch == '\x1b' else ch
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
            return 'esc'   # a bare Esc, nothing following it
        return ch

    def render(self, g, look=None):
        """Draw the map, messages and status. With look=(x, y), show the
        look cursor there and describe the tile instead of the messages."""
        out = ['\x1b[H']
        top = camera_top(look[1] if look is not None else g.py)
        for y in range(top, top + VIEW_H):
            row = []
            for x in range(W):
                ch, col = tile_glyph(g, x, y)
                if (x, y) == look or (
                        (x, y) in g.visible and (x, y) in g.flash):  # reverse
                    row.append('%s\x1b[7m%s\x1b[27m' % (fg(col), ch))
                else:
                    row.append('%s%s' % (fg(col), ch))
            out.append(''.join(row) + '\x1b[0m\n')

        # \x1b[K clears the rest of each line, so a shorter line never shows
        # leftovers of the longer one drawn there last frame.
        out.append('\x1b[K\n')
        if look is not None:
            msgs = [('Look: direction keys move; x, Enter or Esc exits.', 'info'),
                    (g.describe(*look), 'good')]
        else:
            msgs = ([('', 'info')] * 2 + g.msgs)[-2:]
        for text, kind in msgs:
            out.append('%s%s\x1b[0m\x1b[K\n' % (fg(COL_MSG[kind]), text[:W - 1]))

        out.append('\x1b[K\n')
        for line in status_lines(g):
            out.append(line + '\x1b[K\n')

        sys.stdout.write(''.join(out) + '\x1b[J')
        sys.stdout.flush()

    def render_help(self, lines):
        out = ['\x1b[H\x1b[2J\n']
        for line in lines:
            out.append(' ' + line + '\n')
        sys.stdout.write(''.join(out))
        sys.stdout.flush()

    def render_overview(self, g):
        out = ['\x1b[H']
        for line in overview_lines(g):
            out.append(line.replace('@', fg(COL_PLAYER) + '@\x1b[0m')
                       + '\x1b[K\n')
        out.append('\x1b[K\n%sOverview of depth %d: the whole map, half height.'
                   '\x1b[0m\x1b[K\nAny key returns.\x1b[K\n'
                   % (fg(COL_MSG['info']), g.depth))
        sys.stdout.write(''.join(out) + '\x1b[J')
        sys.stdout.flush()

    def render_options(self, lines):
        self.render_help(lines)

    def render_summary(self, entry, table, rank, error):
        """Game-over screen: this run, then the top-10 table."""
        out = ['\x1b[H\x1b[2J\n']
        if entry['cause'] == 'quit':
            col = COL_MSG['info']
        elif entry['cause'].startswith('escaped'):
            col = COL_HIGHLIGHT
        else:
            col = COL_MSG['hurt']
        out.append('  %sDEPTHS OF THE DEAD: %s on depth %d\x1b[0m\n\n'
                   % (fg(col), entry['cause'], entry['depth']))
        marks = ('*' if entry['seeded'] else '') + \
            ('+' if entry.get('custom') else '')
        out.append('  Score %d   Level %d   Kills %d   Seed %d %s\n\n'
                   % (entry['score'], entry['level'], entry['kills'],
                      entry['seed'], marks))
        out.append('  Best runs\n')
        fmt = '  %2s  %5s  %5s  %3s  %-18s  %s'
        out.append(fmt % ('#', 'Score', 'Depth', 'Lvl', 'Cause', 'Date') + '\n')
        for i, e in enumerate(table):
            line = fmt % (i + 1, e['score'], e['depth'], e['level'],
                          str(e.get('cause', ''))[:18], e.get('date', ''))
            marks = ('*' if e.get('seeded') else '') + \
                ('+' if e.get('custom') else '')
            if marks:
                line += ' ' + marks
            if i == rank:   # mark with '>' in the margin; keeps it 64 wide
                line = fg(COL_HIGHLIGHT) + '>' + line[1:] + '\x1b[0m'
            out.append(line + '\n')
        if rank is None:
            out.append("  This run didn't make the top %d.\n" % MAX_SCORES)
        if error:
            out.append('  Could not save scores: %s\n' % error[:48])
        out.append('\n  * seeded  + custom settings    r  play again   q  quit\n')
        sys.stdout.write(''.join(out))
        sys.stdout.flush()

    def drain(self):
        """Discard keys still queued, e.g. moves mashed as you died."""
        while self.get_key() is not None:
            pass

    def wait_key(self, allowed=None):
        """Block until a key (one of `allowed`, if given) is pressed."""
        while True:
            k = self.get_key()
            if k is None:
                time.sleep(0.03)
            elif allowed is None or k in allowed:
                return k


# ----------------------------------------------------------------------------
# High scores (file I/O lives here, never in Game)
# ----------------------------------------------------------------------------

SCORE_FILE = os.path.join(os.path.expanduser('~'), '.depths_scores.json')
MAX_SCORES = 10
_ENTRY_INTS = ('score', 'depth', 'level', 'kills', 'seed')


def with_article(noun):
    return ('an ' if noun[:1] in 'aeiou' else 'a ') + noun


def make_entry(game, cause, seeded):
    return {'score': game.score, 'depth': game.depth, 'level': game.level,
            'kills': game.kills, 'cause': cause, 'seed': game.seed,
            'seeded': seeded, 'custom': game.custom,
            'date': time.strftime('%Y-%m-%d')}


def insert_score(table, entry):
    """Return (top-10 table with entry added, entry's 0-based rank or None).

    Ties rank below older runs, since sorted() is stable and the new entry
    goes in last.
    """
    new = sorted(table + [entry], key=lambda e: e['score'],
                 reverse=True)[:MAX_SCORES]
    for i, e in enumerate(new):
        if e is entry:
            return new, i
    return new, None


def load_scores(path=SCORE_FILE):
    """Read the table. Missing file: empty. Corrupt file: moved to .bak.

    Any other OSError (e.g. no permission) propagates: the file may be fine,
    so it must not be renamed or overwritten.
    """
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError('score file is not a list')
    except FileNotFoundError:
        return []
    except ValueError:   # bad JSON or bad UTF-8: the file really is corrupt
        try:
            os.replace(path, path + '.bak')
        except OSError:
            pass
        return []
    return [e for e in data if isinstance(e, dict)
            and all(isinstance(e.get(k), int) for k in _ENTRY_INTS)]


def save_scores(table, path=SCORE_FILE):
    """Write via a temp file + os.replace, so a crash can't leave half a file."""
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(table, f, indent=1)
    os.replace(tmp, path)


SETTINGS_FILE = os.path.join(os.path.expanduser('~'), '.depths_settings.json')


def load_settings(path=SETTINGS_FILE):
    """Saved settings over the defaults. Unknown keys and bad values are
    ignored; a missing, unreadable or corrupt file gives the defaults."""
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(data, dict):
        for k, v in data.items():
            if valid_setting(k, v):
                settings[k] = v
    return settings


def save_settings(settings, path=SETTINGS_FILE):
    """Atomic write, like save_scores. Returns an error message or None."""
    try:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=1)
        os.replace(tmp, path)
    except OSError as e:
        return str(e)
    return None


def record_run(entry, path=SCORE_FILE):
    """Load, insert, save. Returns (table, rank, error message or None).

    If the file can't be read, nothing is saved, so it can't be clobbered.
    """
    try:
        old = load_scores(path)
    except OSError as e:
        table, rank = insert_score([], entry)
        return table, rank, 'could not read: %s' % e
    table, rank = insert_score(old, entry)
    try:
        save_scores(table, path)
    except OSError as e:
        return table, rank, str(e)
    return table, rank, None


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
    m = g._make_monster('rat', 4, 10)   # rats: neither slow nor fast
    m['awake'] = True
    # round the corner it can't see you; give it your last known spot
    m['tx'], m['ty'] = g.px, g.py
    g.monsters.append(m)
    g.monsters_turn()
    # With diagonal moves the single legal step is the diagonal (5, 9).
    # (The old double-move bug reached the same tile in two straight steps;
    # the one-step guarantee is now structural in _chase_step.)
    assert (m['x'], m['y']) == (5, 9), \
        'monster did not take one diagonal step: %s' % ((m['x'], m['y']),)


def test_monster_one_step_walled_diagonal():
    # Same L-corridor, but the orc starts one tile further left, so its
    # diagonal (4, 9) is wall. It must take exactly the straight step.
    g = _blank_game()
    _carve_row(g, 10, 1, 5)
    _carve_row(g, 5, 5, 10)
    for y in range(5, 11):
        g.tiles[y][5] = '.'
    g.px, g.py = 10, 5
    m = g._make_monster('rat', 3, 10)
    m['awake'] = True
    # round the corner it can't see you; give it your last known spot
    m['tx'], m['ty'] = g.px, g.py
    g.monsters.append(m)
    g.monsters_turn()
    assert (m['x'], m['y']) == (4, 10), \
        'expected one straight step to (4, 10): %s' % ((m['x'], m['y']),)


def test_fog_of_war():
    g = _blank_game()
    _carve_row(g, 10, 1, 5)
    g.px, g.py = 1, 10
    g.seen, g.visible = set(), set()
    assert tile_glyph(g, 30, 3)[0] == ' ', 'unseen wall was drawn'
    g.compute_fov()
    assert tile_glyph(g, 3, 9)[0] == '#', 'visible wall not drawn'
    assert tile_glyph(g, 1, 10)[0] == '@'
    g.items.append({'kind': 'potion', 'x': 4, 'y': 10})
    g.visible = set()   # walked away: remembered, but items hidden
    assert tile_glyph(g, 4, 10)[0] == '.', 'remembered tile showed an item'


def test_stealth_wake_and_lose_track():
    g = _blank_game()
    _carve_row(g, 10, 1, 30)
    g.tiles[10][5] = '#'                 # wall between player and orc
    g.px, g.py = 3, 10
    m = g._make_monster('orc', 7, 10)    # 4 away, wake radius 6
    g.monsters.append(m)
    g.monsters_turn()
    assert not m['awake'], 'orc woke through a wall'
    g.tiles[10][5] = '.'
    g.monsters_turn()
    assert m['awake'], 'orc in plain sight did not wake'
    assert g.msgs[-1] == ('The orc notices you!', 'warn')
    assert (m['tx'], m['ty']) == (3, 10)
    # break line of sight; it walks to the last known spot, then gives up
    g.tiles[10][5] = '#'
    g.px, g.py = 1, 10
    for _ in range(LOSE_TRACK_TURNS):
        g.monsters_turn()
        assert m['awake'], 'gave up too early'
    assert (m['x'], m['y']) == (6, 10), 'did not head for last known spot'
    g.monsters_turn()
    assert not m['awake'], 'never lost track of the player'


def test_slow_orc():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 1, 10
    m = g._make_monster('orc', 5, 10)
    m['awake'] = True
    g.monsters.append(m)
    xs = []
    for _ in range(4):
        g.monsters_turn()
        xs.append(m['x'])
    assert xs == [5, 4, 4, 3], 'slow orc should move every other turn: %s' % xs
    g.px = 2                      # now adjacent: attacks every turn
    hp0 = g.hp
    g.monsters_turn()
    g.monsters_turn()
    assert g.hp == hp0 - 2 * m['dmg'], 'slow orc skipped an attack'


def test_slime_splits():
    g = _blank_game()
    for y in range(8, 13):
        _carve_row(g, y, 1, 20)
    g.px, g.py = 5, 10
    m = g._make_monster('slime', 6, 10)
    m['hp'] = 10
    g.monsters.append(m)
    g.try_move(1, 0)                     # 4 dmg leaves 6: splits 3 + 3
    assert len(g.monsters) == 2, 'slime did not split'
    assert sorted(x['hp'] for x in g.monsters) == [3, 3]
    g.try_move(1, 0)                     # 3 - 4: dies, no split
    assert len(g.monsters) == 1, 'small slime split or survived'
    small = g.monsters[0]
    small['hp'] = SPLIT_MIN_HP + g.p_dmg - 1   # left with 3 after a hit
    g.px, g.py = small['x'] - 1, small['y']
    g.try_move(1, 0)
    assert len(g.monsters) == 1, 'slime under SPLIT_MIN_HP split'


def test_archer_shoots_with_line_of_sight():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    a = g._make_monster('archer', 6, 10)  # 4 away, range 5
    a['awake'] = True
    g.monsters.append(a)
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 - a['dmg'] and a['x'] == 6, 'archer did not shoot'
    assert g.killer == 'archer'
    g.tiles[10][4] = '#'                 # block the line
    g.hp = hp0
    g.monsters_turn()
    assert g.hp == hp0, 'archer shot through a wall'


def test_shade_hidden_until_adjacent():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    s = g._make_monster('shade', 5, 10)
    g.monsters.append(s)
    g.compute_fov()
    assert not g.can_see_monster(s), 'shade visible at range'
    assert tile_glyph(g, 5, 10)[0] == '.', 'shade drawn at range'
    s['x'] = 3
    assert g.can_see_monster(s) and tile_glyph(g, 3, 10)[0] == 'S'
    g.try_move(1, 0)                     # hit it
    s['x'] = 6                           # it slips away, same turn
    assert g.can_see_monster(s), 'hit shade should show this turn'
    g.turns += 2
    assert not g.can_see_monster(s), 'shade stayed revealed'


def test_throw_dagger():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    near = g._make_monster('rat', 5, 10)
    far = g._make_monster('rat', 7, 10)
    g.monsters += [near, far]
    d0 = g.daggers
    assert g.throw(1, 0) is True
    assert near['hp'] == near['max_hp'] - g.p_dmg, 'dagger missed'
    assert far['hp'] == far['max_hp'], 'dagger flew past the first monster'
    assert g.daggers == d0 - 1
    assert g.item_at(5, 10)['kind'] == 'dagger', 'dagger not on the floor'
    g.monsters = []
    g.tiles[10][6] = '#'
    assert g.throw(1, 0) is True
    assert g.item_at(5, 10) is not None and g.item_at(6, 10) is None
    g.tiles[10][3] = '#'                 # wall right next to you
    n = g.daggers
    assert g.throw(1, 0) is False and g.daggers == n, 'wasted a throw'
    g.daggers = 0
    assert g.throw(-1, 0) is False, 'threw with no daggers'
    # picking daggers back up refills the pack but scores nothing
    g.tiles[10][3] = '.'
    score0 = g.score
    g.try_move(1, 0)
    g.try_move(1, 0)
    g.try_move(1, 0)
    # both throws ended on (5, 10); both daggers come back, no score
    assert g.daggers == 2, 'daggers not recovered: %d' % g.daggers
    assert g.score == score0, 'dagger pickup scored'


def test_describe():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.seen = set()
    m = g._make_monster('orc', 4, 10)
    g.monsters.append(m)
    g.items.append({'kind': 'charm', 'x': 6, 'y': 10})
    assert g.describe(30, 3) == 'Unexplored.'
    g.compute_fov()
    assert g.describe(2, 10).startswith('You.')
    assert g.describe(4, 10) == 'An orc, %d/%d HP, hits for %d, asleep.' % (
        m['hp'], m['max_hp'], m['dmg']), g.describe(4, 10)
    assert g.describe(6, 10).startswith('A charm')
    assert g.describe(3, 9) == 'A wall.'
    g.visible = set()
    assert g.describe(3, 10) == 'Floor (remembered).'


def test_hit_wakes_monster():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    r = g._make_monster('rat', 8, 10)    # 6 away; wake radius 4
    r['hp'] = 20                         # survive the hit
    g.monsters.append(r)
    g.throw(1, 0)
    assert r['awake'] and (r['tx'], r['ty']) == (2, 10), 'hit did not wake'


def test_big_wake_radius_stays_awake():
    g = _blank_game()
    _carve_row(g, 10, 1, 30)
    g.px, g.py = 2, 10
    lich = g._make_monster('lich', 11, 10)   # 9 away: past FOV, in wake
    g.monsters.append(lich)
    notices = 0
    for _ in range(10):
        n = len(g.msgs)
        g.monsters_turn()
        notices += sum(1 for t, _ in g.msgs[n:] if 'notices' in t)
        g.msgs = g.msgs[-4:]
    assert lich['awake'] and notices == 1, 'lich flip-flopped (%d)' % notices


def test_archer_range_and_melee():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    a = g._make_monster('archer', 8, 10)     # 6 away, range 5
    a['awake'], a['tx'], a['ty'] = True, 2, 10
    g.monsters.append(a)
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 and a['x'] == 7, 'archer shot beyond its range'
    a['x'] = 3                               # adjacent: melee
    g.monsters_turn()
    assert g.hp == hp0 - a['dmg'] and g.msgs[-1][0].startswith('The archer hits')


def test_amulet_bound_until_lich_dies():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.items.append({'kind': 'amulet', 'x': 3, 'y': 10})
    lich = g._make_monster('lich', 4, 10)
    g.monsters.append(lich)
    g.try_move(1, 0)
    assert g.amulets == 0 and g.item_at(3, 10), 'took the amulet past the lich'
    lich['hp'] = 1
    g.try_move(1, 0)                         # kill it while standing on it
    assert g.amulets == 1, 'killing the lich did not release the amulet'


def test_walk_onto_amulet_stays():
    g = Game(4)
    g.depth = BOSS_EVERY
    g._gen_level()
    g.monsters = [m for m in g.monsters if m['kind'] != 'lich']   # slain
    a = [it for it in g.items if it['kind'] == 'amulet'][0]
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if g.tiles[a['y'] + dy][a['x'] + dx] == '.':
            break
    g.monsters = []
    g.px, g.py = a['x'] + dx, a['y'] + dy
    g.try_move(-dx, -dy)                     # walk onto the amulet
    assert g.depth == BOSS_EVERY and g.amulets == 1, \
        'walking onto the amulet dropped you a depth (now %d)' % g.depth
    assert g.tiles[a['y']][a['x']] == '>'


def test_two_items_one_tile():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.potions = MAX_POTIONS
    g.items += [{'kind': 'potion', 'x': 3, 'y': 10},
                {'kind': 'dagger', 'x': 3, 'y': 10}]
    d0 = g.daggers
    g.try_move(1, 0)
    assert g.daggers == d0 + 1, 'dagger under a potion was not picked up'
    assert g.item_at(3, 10)['kind'] == 'potion'
    g.tiles[10][5] = '>'
    g.items.append({'kind': 'dagger', 'x': 5, 'y': 10})
    g.compute_fov()
    assert tile_glyph(g, 5, 10)[0] == '>', 'item hid the stairs'
    assert g.describe(5, 10) == 'A dagger: t throws it (on the stairs).'


def test_settings_defaults_and_custom():
    g = Game(1)
    assert g.settings == DEFAULT_SETTINGS and not g.custom
    g = Game(1, {'difficulty': 'insane', 'bogus': 1})   # ignored
    assert g.settings == DEFAULT_SETTINGS and not g.custom
    g.set_setting('regen', False)
    g.set_setting('regen', True)                       # back to default
    assert g.custom, 'run used a non-default setting but is not marked'


def test_fog_off_shows_walls_only():
    g = Game(3, {'fog': False})
    assert g.custom
    assert tile_glyph(g, 0, 0)[0] == '#', 'unseen wall hidden with fog off'
    dark_floor = [(x, y) for y in range(H) for x in range(W)
                  if g.tiles[y][x] == '.' and (x, y) not in g.seen]
    assert dark_floor and all(tile_glyph(g, x, y)[0] == ' '
                              for x, y in dark_floor), 'unlit floor drawn'
    far = [m for m in g.monsters if (m['x'], m['y']) not in g.visible]
    assert far and not any(g.can_see_monster(m) for m in far), \
        'monster outside your light is visible'


def test_difficulty_slow_regen_settings():
    assert monster_stats('orc', 1, 0.75) == (11, 3)    # 10.5 -> 11, 3.0
    assert monster_stats('orc', 1, 1.25) == (18, 5)    # 17.5 -> 18, 5.0
    assert monster_stats('rat', 1, 0.1) == (1, 1), 'stats can hit zero'
    easy = Game(1, {'difficulty': 'easy', 'slow_orcs': False})
    o = easy._make_monster('orc', 1, 1)
    assert (o['max_hp'], o['dmg']) == (11, 3) and not o['slow']
    g = Game(1, {'regen': False})
    g.tiles = [['#'] * W for _ in range(H)]
    g.monsters = []
    g.hp = 10
    for _ in range(REGEN_TURNS * 2):
        g.end_turn()
    assert g.hp == 10, 'regen happened with regen off'


def test_map_scroll():
    g = Game(5)
    g.monsters = []
    g.items = [{'kind': 'scroll', 'x': g.px, 'y': g.py}]
    sx, sy = g.stairs
    g.check_pickup()
    assert (sx, sy) in g.seen, 'scroll did not reveal the stairs'
    deep_rock = [(x, y) for y in range(1, H - 1) for x in range(1, W - 1)
                 if all(g.tiles[y + dy][x + dx] == '#'
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1))]
    assert deep_rock and not any(t in g.seen for t in deep_rock), \
        'scroll revealed solid rock'


def test_options_screen_fits():
    for cursor in range(len(OPTIONS)):
        st = dict(DEFAULT_SETTINGS, difficulty='normal', fog=False)
        lines = options_lines(st, cursor)
        assert len(lines) + 1 <= NEED_ROWS
        for line in lines:
            assert len(line) + 1 <= W, 'options line too wide: %r' % line


def test_settings_file_io():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'settings.json')
        assert load_settings(p) == DEFAULT_SETTINGS
        st = dict(DEFAULT_SETTINGS, fog=False, difficulty='hard')
        assert save_settings(st, p) is None
        assert load_settings(p) == st, 'settings round trip failed'
        with open(p, 'w') as f:
            f.write('{"fog": "maybe", "difficulty": "easy"')   # corrupt
        assert load_settings(p) == DEFAULT_SETTINGS
        with open(p, 'w') as f:
            f.write('{"fog": "maybe", "difficulty": "easy"}')  # one bad value
        assert load_settings(p) == dict(DEFAULT_SETTINGS, difficulty='easy')


def test_fog_toggle_no_free_reveal():
    g = Game(3)
    seen0 = set(g.seen)
    g.set_setting('fog', False)
    g.set_setting('fog', True)
    assert g.seen == seen0, 'toggling fog revealed the map'


def test_setting_types_strict():
    assert valid_setting('fog', False) and not valid_setting('fog', 0)
    assert not valid_setting('regen', 1)
    assert Game(1, {'fog': 0}).settings['fog'] is True


def test_camera_top():
    assert camera_top(0) == 0 and camera_top(5) == 0, 'top not clamped'
    assert camera_top(H - 1) == H - VIEW_H, 'bottom not clamped'
    mid = H // 2
    top = camera_top(mid)
    assert top <= mid < top + VIEW_H and top == mid - VIEW_H // 2
    for y in range(H):
        t = camera_top(y)
        assert 0 <= t and t + VIEW_H <= H and t <= y < t + VIEW_H


def test_overview():
    g = Game(6)
    lines = overview_lines(g)
    assert len(lines) == VIEW_H and all(len(l) <= W for l in lines)
    assert sum(l.count('@') for l in lines) == 1, 'player not shown once'
    assert lines[g.py // 2][g.px] == '@'
    blank_rows = 0
    for sy, line in enumerate(lines):
        if not any((x, y) in g.seen for x in range(W) for y in (2 * sy, 2 * sy + 1)):
            assert line.strip() == '', 'unexplored rows drawn: %r' % line
            blank_rows += 1
    assert blank_rows, 'test needs some unexplored rows'
    g2 = Game(6, {'fog': False})
    assert sum(l.count('#') for l in overview_lines(g2)) > \
        sum(l.count('#') for l in lines), 'fog off overview shows no walls'


def test_bigger_levels_scale():
    rooms = [len(Game(seed).rooms) for seed in range(1, 21)]
    assert sum(r > 12 for r in rooms) >= 15, 'map not using the space: %s' % rooms
    g = Game(2)
    assert len(g.monsters) == min(3 + 1, 9) * AREA_SCALE, len(g.monsters)


def test_vampire():
    assert all('vampire' not in kinds_at(d) for d in range(1, BOSS_EVERY + 1))
    assert 'vampire' in kinds_at(BOSS_EVERY + 1)
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    v = g._make_monster('vampire', 3, 10)
    v['awake'] = True
    g.monsters.append(v)
    v['hp'] = v['max_hp'] - 1
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 - v['dmg'], 'vampire did not bite'
    assert v['hp'] == v['max_hp'], 'drain should heal, capped at max HP'
    v['hp'] = 1
    g.monsters_turn()
    assert v['hp'] == 1 + v['dmg'] // 2, 'drain should heal half the bite'
    g.hp = 1                      # a fatal bite: no drain after it
    v['hp'] = 1
    g.monsters_turn()
    assert g.hp <= 0 and v['hp'] == 1, 'drained after a fatal bite'


def test_regen():
    g = _blank_game()
    _carve_row(g, 10, 1, 5)
    g.px, g.py = 1, 10
    g.hp = 10
    for _ in range(REGEN_TURNS - 1):
        g.end_turn()
    assert g.hp == 10, 'regenerated too early'
    g.end_turn()
    assert g.hp == 11, 'no regen after %d turns' % REGEN_TURNS
    g.hp = g.max_hp
    for _ in range(REGEN_TURNS):
        g.end_turn()
    assert g.hp == g.max_hp, 'regen went past max HP'


def test_monster_diagonal_attack_and_move():
    g = _blank_game()
    for y in range(5, 12):
        _carve_row(g, y, 1, 20)
    g.px, g.py = 10, 8
    m = g._make_monster('orc', 11, 9)
    m['awake'] = True
    g.monsters.append(m)
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 - m['dmg'], 'diagonal neighbour did not attack'
    assert (m['x'], m['y']) == (11, 9), 'attacker moved'
    assert g.killer == 'orc' and (10, 8) in g.flash, 'killer/flash not set'
    g.monsters.remove(m)
    m2 = g._make_monster('rat', 13, 11)
    m2['awake'] = True
    g.monsters.append(m2)
    g.monsters_turn()
    assert (m2['x'], m2['y']) == (12, 10), 'did not step diagonally'


def test_levels_have_loops():
    for seed in range(1, 31):
        g = Game(seed)
        n = len(g.rooms)
        if n >= 3:
            assert len(g.links) > n - 1, 'seed %d: no extra links' % seed


def test_potion_pack():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 1, 10
    for x in (2, 3, 4, 5):
        g.items.append({'kind': 'potion', 'x': x, 'y': 10})
    for _ in range(4):
        g.try_move(1, 0)
    assert g.potions == MAX_POTIONS, 'potions not packed'
    assert g.item_at(5, 10) is not None, 'full pack should leave the potion'
    g.hp = 5
    assert g.drink() is True and g.hp > 5, 'drink did not heal'
    # we're standing on the potion the full pack left: drinking frees a slot
    assert g.potions == MAX_POTIONS, 'potion underfoot not picked up'
    assert g.item_at(5, 10) is None
    g.hp = g.max_hp
    assert g.drink() is False and g.potions == MAX_POTIONS, \
        'drank at full health'
    g.potions = 0
    hp = g.hp
    assert g.drink() is False and g.hp == hp, 'drank from an empty pack'


def test_hp_color():
    assert hp_color(24, 24) == COL_HP_OK
    assert hp_color(13, 24) == COL_HP_OK
    assert hp_color(12, 24) == COL_HP_LOW
    assert hp_color(6, 24) == COL_HP_CRIT
    assert hp_color(-3, 24) == COL_HP_CRIT


def test_help_fits_screen():
    for depth in (1, 3, 9):
        g = Game(depth)
        g.depth = depth
        g.monsters = [g._make_monster('wraith', 1, 1) for _ in range(9)]
        g.visible = {(1, 1)}
        for lines in help_pages(g):
            assert len(lines) + 1 <= NEED_ROWS, \
                'help page too tall: %d' % len(lines)
            for line in lines:
                # render_help indents each line by one space
                assert len(line) + 1 <= W, 'help line too wide: %r' % line


def test_status_fits_late_game():
    import re
    g = Game(1)
    g.depth, g.hp, g.max_hp, g.p_dmg = 23, 120, 120, 20
    g.level, g.xp, g.xp_next, g.score = 12, 300, 360, 99999
    g.potions, g.daggers, g.amulets = MAX_POTIONS, MAX_DAGGERS, 3
    for line in status_lines(g):
        plain = re.sub(r'\x1b\[[0-9;]*m', '', line)
        assert len(plain) <= W, 'status too wide (%d): %r' % (len(plain), plain)


def test_boss_depths():
    for seed in range(1, 31):
        g = Game(seed)
        assert not any(it['kind'] == 'amulet' for it in g.items), \
            'seed %d: amulet rolled as a random item' % seed
        for depth in (BOSS_EVERY, 2 * BOSS_EVERY):
            g.depth = depth
            g._gen_level()
            assert g.stairs is None and not any('>' in r for r in g.tiles), \
                'seed %d depth %d: boss depth has stairs' % (seed, depth)
            amulets = [it for it in g.items if it['kind'] == 'amulet']
            assert len(amulets) == 1, 'seed %d: %d amulets' % (seed, len(amulets))
            a = amulets[0]
            liches = [m for m in g.monsters if m['kind'] == 'lich']
            assert len(liches) == 1, 'seed %d: no lich' % seed
            lich = liches[0]
            assert max(abs(lich['x'] - a['x']), abs(lich['y'] - a['y'])) == 1, \
                'seed %d: lich not beside the amulet' % seed
            assert (a['x'], a['y']) in g.flood_reachable(), \
                'seed %d: amulet unreachable' % seed
    for depth in (BOSS_EVERY + 1, 2 * BOSS_EVERY - 1):
        g.depth = depth
        g._gen_level()
        assert g.stairs and not any(it['kind'] == 'amulet' for it in g.items), \
            'depth %d should be a normal level' % depth
    assert next_boss_depth(1) == next_boss_depth(8) == 8
    assert next_boss_depth(9) == 16


def test_amulet_opens_stairs_and_escape():
    g = Game(4)
    g.depth = BOSS_EVERY
    g._gen_level()
    g.monsters = [m for m in g.monsters if m['kind'] != 'lich']   # slain
    a = [it for it in g.items if it['kind'] == 'amulet'][0]
    assert g.escape() is False and not g.escaped, 'escaped with no amulet'
    score0 = g.score
    g.px, g.py = a['x'], a['y']
    g.check_pickup()
    assert g.amulets == 1 and not g.escaped, 'amulet ended the run'
    assert g.score == score0 + 3 + AMULET_BONUS
    assert g.tiles[a['y']][a['x']] == '>' and g.stairs == (a['x'], a['y'])
    # step off and back on: down to the next depth
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if g.tiles[a['y'] + dy][a['x'] + dx] == '.':
            break
    g.monsters = []
    g.try_move(dx, dy)
    g.try_move(-dx, -dy)
    assert g.depth == BOSS_EVERY + 1 and g.amulets == 1, 'did not go deeper'
    g.amulets = 2
    s0 = g.score
    assert g.escape() and g.escaped and g.score == 2 * s0, 'no multiplier'


def test_score_table():
    t = []
    for s in (50, 10, 30):
        t, _ = insert_score(t, {'score': s})
    assert [e['score'] for e in t] == [50, 30, 10]
    t, rank = insert_score(t, {'score': 40})
    assert rank == 1, 'rank %r' % rank
    big = [{'score': 100 + i} for i in range(10)]
    t, rank = insert_score(big, {'score': 1})
    assert rank is None and len(t) == MAX_SCORES


def test_same_seed_same_map():
    assert Game(42).tiles == Game(42).tiles, 'seed not deterministic'
    assert Game(42).tiles != Game(43).tiles, 'seeds give the same map'


def test_score_file_io():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'scores.json')
        assert load_scores(p) == [], 'missing file should be empty'
        entry = {'score': 5, 'depth': 1, 'level': 1, 'kills': 0, 'seed': 7,
                 'cause': 'quit', 'seeded': False, 'date': '2026-12-04'}
        table, rank, err = record_run(entry, p)
        assert err is None and rank == 0
        assert load_scores(p) == [entry], 'round trip failed'
        with open(p, 'w') as f:
            f.write('{not json')
        assert load_scores(p) == [], 'corrupt file should load empty'
        assert os.path.exists(p + '.bak'), 'corrupt file not backed up'
        # unreadable (here: a directory) must be left alone, not .bak'd
        q = os.path.join(d, 'locked')
        os.mkdir(q)
        table, rank, err = record_run(entry, q)
        assert err and rank == 0, 'unreadable file should report an error'
        assert os.path.isdir(q) and not os.path.exists(q + '.bak'), \
            'unreadable score file was moved or overwritten'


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
        ('monster one step, diagonal walled off',
         test_monster_one_step_walled_diagonal),
        ('fog of war hides unseen tiles', test_fog_of_war),
        ('stealth: wake on sight, lose track',
         test_stealth_wake_and_lose_track),
        ('HP regen', test_regen),
        ('camera follows and clamps', test_camera_top),
        ('map overview', test_overview),
        ('levels scale with the bigger map', test_bigger_levels_scale),
        ('vampires: depth 9+, life drain', test_vampire),
        ('slow orcs move every other turn', test_slow_orc),
        ('slimes split on non-lethal hits', test_slime_splits),
        ('archers shoot only with line of sight',
         test_archer_shoots_with_line_of_sight),
        ('shades hidden until adjacent', test_shade_hidden_until_adjacent),
        ('throwing daggers', test_throw_dagger),
        ('look mode descriptions', test_describe),
        ('a hit wakes a sleeping monster', test_hit_wakes_monster),
        ('wake radius past FOV: no flip-flop',
         test_big_wake_radius_stays_awake),
        ('archer range limit and melee', test_archer_range_and_melee),
        ('amulet bound until the lich dies',
         test_amulet_bound_until_lich_dies),
        ('two items on one tile; stairs under items', test_two_items_one_tile),
        ('walking onto the amulet keeps you on the level',
         test_walk_onto_amulet_stays),
        ('settings: defaults, invalid, custom marking',
         test_settings_defaults_and_custom),
        ('fog off shows walls only', test_fog_off_shows_walls_only),
        ('difficulty, slow orcs and regen settings',
         test_difficulty_slow_regen_settings),
        ('map scroll reveals the layout', test_map_scroll),
        ('options screen fits', test_options_screen_fits),
        ('settings file load/save/corrupt', test_settings_file_io),
        ('fog off and on: no free map', test_fog_toggle_no_free_reveal),
        ('settings: JSON 1/0 are not on/off', test_setting_types_strict),
        ('monster attacks and moves diagonally',
         test_monster_diagonal_attack_and_move),
        ('levels have extra loop tunnels', test_levels_have_loops),
        ('potion pack, full pack, drinking', test_potion_pack),
        ('HP bar colour thresholds', test_hp_color),
        ('help screen fits the terminal', test_help_fits_screen),
        ('status bar fits at late-game numbers', test_status_fits_late_game),
        ('boss depths: amulet, lich, no stairs', test_boss_depths),
        ('amulet opens stairs; escape multiplies',
         test_amulet_opens_stairs_and_escape),
        ('high score table ordering and trim', test_score_table),
        ('same seed gives the same map', test_same_seed_same_map),
        ('score file load/save/corrupt', test_score_file_io),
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

# render() draws VIEW_H map rows, a blank, 2 messages, a blank and 2 status
# lines; its trailing newline leaves the cursor on row VIEW_H + 7. One spare.
# With fewer rows the terminal scrolls and every home-cursor redraw lands in
# the wrong place. The help and game-over screens fit in the same space.
NEED_COLS, NEED_ROWS = W, VIEW_H + 8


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


def play(game, term):
    """Run turns until the run ends. Returns 'won', 'died' or 'quit'."""
    while True:
        term.render(game)
        if game.escaped:
            return 'won'
        if game.hp <= 0:
            return 'died'
        key = term.get_key()
        if key is None:
            time.sleep(0.03)
            continue
        if key == 'q':
            return 'quit'
        if key == '?':
            for page in help_pages(game):
                term.render_help(page)
                term.wait_key()
            sys.stdout.write('\x1b[2J')
            continue
        if key == 'x':
            look_mode(game, term)
            continue
        if key == 'm':
            term.render_overview(game)
            term.wait_key()
            continue
        if key == 'e':
            escape_prompt(game, term)
            continue
        if key == 'o':
            options_menu(game, term)
            sys.stdout.write('\x1b[2J')
            continue
        acted = False
        if key == 't':
            acted = throw_prompt(game, term)
        elif key in MOVES:
            acted = game.try_move(*MOVES[key])
        elif key == 'd':
            acted = game.drink()
        elif key in WAIT_KEYS:
            acted = game.wait()
        if acted:
            game.end_turn()


def escape_prompt(game, term):
    """Confirm, then escape. A stray e can't end a run."""
    if game.amulets == 0:
        game.escape()   # says you need an amulet
        return
    game.say("Escape with %d amulet%s? Score x%d (y/n)"
             % (game.amulets, '' if game.amulets == 1 else 's', game.amulets),
             'warn')
    term.render(game)
    if term.wait_key() in ('y', 'Y'):
        game.escape()
    else:
        game.say("You stay in the depths.")


def throw_prompt(game, term):
    """Ask for a direction and throw. Returns True if a turn was used."""
    if game.daggers == 0:
        game.say("You have no daggers.")
        return False
    game.say("Throw which way? Direction key, or any other key to cancel.")
    term.render(game)
    k = term.wait_key()
    if k in MOVES:
        return game.throw(*MOVES[k])
    game.say("Never mind.")
    return False


def options_menu(game, term):
    """Change settings; each change applies now and is saved."""
    cursor = 0
    while True:
        term.render_options(options_lines(game.settings, cursor))
        k = term.wait_key()
        if k in ('o', 'q', 'esc'):
            return
        if k in ('j', 'down'):
            cursor = (cursor + 1) % len(OPTIONS)
        elif k in ('k', 'up'):
            cursor = (cursor - 1) % len(OPTIONS)
        elif k in ('h', 'left', 'l', 'right', ' ', '\n', '\r'):
            key = OPTIONS[cursor][0]
            choices = SETTING_CHOICES[key]
            step = -1 if k in ('h', 'left') else 1
            i = choices.index(game.settings[key])
            game.set_setting(key, choices[(i + step) % len(choices)])
            save_settings(game.settings)


def look_mode(game, term):
    """Move a cursor over the map and describe tiles. Uses no turn."""
    x, y = game.px, game.py
    while True:
        term.render(game, look=(x, y))
        k = term.wait_key()
        if k in MOVES:
            dx, dy = MOVES[k]
            x = min(W - 1, max(0, x + dx))
            y = min(H - 1, max(0, y + dy))   # the view follows the cursor
        elif k in ('x', '\n', '\r', 'q', 'esc'):
            return


def game_over(game, term, outcome, seeded):
    """Record the run, show the summary. Returns True to play again."""
    if outcome == 'won':
        cause = 'escaped, %d amulet%s' % (
            game.amulets, '' if game.amulets == 1 else 's')
        time.sleep(0.8)
    elif outcome == 'died':
        cause = 'killed by ' + with_article(game.killer or 'monster')
        time.sleep(0.8)   # let the final blow show before the screen changes
    elif game.score > 0:
        cause = 'quit'
    else:
        return False      # quit before scoring anything: not worth a record
    entry = make_entry(game, cause, seeded)
    table, rank, error = record_run(entry)
    term.drain()
    term.render_summary(entry, table, rank, error)
    return term.wait_key(allowed={'r', 'q'}) == 'r'


def seed_arg(text):
    """argparse type: random seeds are 1..999999, and the status line is
    sized for that, so --seed is held to the same range."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('not a number: %r' % text)
    if not 1 <= n < 10 ** 6:
        raise argparse.ArgumentTypeError('seed must be 1 to 999999')
    return n


def main():
    ap = argparse.ArgumentParser(
        description='Depths of the Dead, a terminal roguelike.')
    ap.add_argument('--test', action='store_true',
                    help='run the self-tests and exit')
    ap.add_argument('--seed', type=seed_arg, metavar='1-999999',
                    help='play a specific dungeon (scored as a seeded run)')
    args = ap.parse_args()
    if args.test:
        sys.exit(0 if run_tests() else 1)

    problem = terminal_problem()
    if problem:
        sys.exit('Depths of the Dead ' + problem)

    seeded = args.seed is not None
    settings = load_settings()
    term = Terminal()
    try:
        while True:
            seed = args.seed if seeded else random.randrange(1, 10 ** 6)
            game = Game(seed, settings)
            settings = game.settings   # options changed in-game carry over
            sys.stdout.write('\x1b[?25l\x1b[2J')
            sys.stdout.flush()
            outcome = play(game, term)
            if not game_over(game, term, outcome, seeded):
                return
    except KeyboardInterrupt:
        pass
    finally:
        term.close()


if __name__ == '__main__':
    main()
