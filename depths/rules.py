"""Game rules: tables, dungeon generation, monsters, combat, FOV.

Pure: no terminal, file or network I/O anywhere in this module.
"""
from __future__ import annotations

import random

from . import progress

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
DAGGER_SHARE = 0.6     # a thrown dagger does this share of your Dmg
DETECT_TURNS = 20      # a map scroll shows monsters this many turns
ROOM_DOOR_CHANCE = 0.5 # chance a sealable room gets doors on every entrance
LOCKED_ROOM_CHANCE = 0.35  # chance a doored side room is locked (key needed)
MAX_LOCKED_ROOMS = 2
VAULT_CHANCE = 0.4     # rolled per level (depth 2+, not a boss depth);
                       # some carves fail, so about 1 level in 3 has one
GUARDIAN_HP = 1.5      # vault guardians have this much more HP than usual

FLARE_RADIUS = 14
BASH_DISTANCE = 2
BASH_WALL_DMG = 2
VANISH_TURNS = 3

# Classes. None is a plain baseline (used by tests); the game always asks you
# to pick one. ability: the `a` key; cooldown in turns.
BASELINE = dict(name='Adventurer', hp=24, dmg=4, daggers=START_DAGGERS,
                potions=0, fov=FOV_RADIUS, quiet=0, backstab=False,
                ability=None, cooldown=0)
CLASSES = {
    'warrior': dict(BASELINE, name='Warrior', hp=30, dmg=5, daggers=1,
                    potions=1, ability='bash', cooldown=8),
    'rogue': dict(BASELINE, name='Rogue', hp=20, dmg=4, daggers=5,
                  quiet=2, backstab=True, ability='vanish', cooldown=20),
    'scout': dict(BASELINE, name='Scout', hp=22, dmg=4, daggers=2,
                  fov=10, ability='flare', cooldown=15),
}
ABILITY_NAMES = {'bash': 'Shield Bash', 'vanish': 'Vanish', 'flare': 'Flare'}

# Door tiles. Closed and locked doors block sight and movement.
CLOSED, OPEN, LOCKED = '+', "'", '='

MONSTER_TYPES = {
    # fast: chance of a bonus step after moving.
    # slow: moves only every other turn (still attacks every turn).
    # no_doors: can't open closed doors.
    'rat':    dict(glyph='r', hp=6,  dmg=2, xp=5,  wake=4, flee=True,
                   fast=0.0,  slow=False, no_doors=True),
    'orc':    dict(glyph='o', hp=14, dmg=4, xp=12, wake=6, flee=False,
                   fast=0.0,  slow=True),
    'wraith': dict(glyph='W', hp=9,  dmg=6, xp=18, wake=8, flee=False,
                   fast=0.25, slow=False),
    # splits: a hit that leaves >= SPLIT_MIN_HP splits off a copy.
    'slime':  dict(glyph='s', hp=12, dmg=2, xp=4,  wake=4, flee=False,
                   fast=0.0,  slow=False, splits=True, no_doors=True),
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
    'key':       '-',
}
# Random floor items; repeats weight the odds. Never the amulet.
RANDOM_ITEMS = ['potion'] * 3 + ['whetstone'] * 2 + ['charm'] * 2 + \
    ['dagger'] * 2 + ['scroll']

# Settings. Defaults keep every feature on; see options_menu() for the screen.
DEFAULT_SETTINGS = {'fog': True, 'difficulty': 'normal',
                    'slow_orcs': True, 'regen': True, 'narrator': True,
                    'music': True, 'volume': 'medium'}
SETTING_CHOICES = {'fog': [True, False],
                   'difficulty': ['easy', 'normal', 'hard'],
                   'slow_orcs': [True, False],
                   'regen': [True, False],
                   'narrator': [True, False],
                   'music': [True, False],
                   'volume': ['low', 'medium', 'high']}
# Only these change the game itself, so only these mark a run as custom.
GAMEPLAY_SETTINGS = ('fog', 'difficulty', 'slow_orcs', 'regen')
DIFFICULTY_SCALE = {'easy': 0.75, 'normal': 1.0, 'hard': 1.25}

# What look mode says about each item.
ITEM_LOOK = {
    'potion': "A potion: heals %d HP.",
    'whetstone': "A whetstone: +1 Dmg, permanent.",
    'charm': "A charm: +2 max HP, permanent.",
    'dagger': "A dagger: t throws it for %d damage.",
    'scroll': "A map scroll: maps the walls, loot and monsters.",
    'key': "A key: opens a locked door on this level.",
    'amulet': "The Amulet! Take it, then e escapes or go deeper.",
}


def is_custom(settings):
    return any(settings.get(k, DEFAULT_SETTINGS[k]) != DEFAULT_SETTINGS[k]
               for k in GAMEPLAY_SETTINGS)


def blocks_sight(t):
    return t == '#' or t == CLOSED or t == LOCKED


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


def practice_levels(depth):
    """Level-ups a --depth start gets, to match a run that played down
    there: real runs reach about level 1.4 x depth (depth 8: level 11,
    depth 17: level 23)."""
    return round(1.4 * (depth - 1))


class Game:
    """All game rules. Deterministic given a seed. Contains zero I/O."""

    def __init__(self, seed, settings=None, cls=None, depth=1):
        self.cls = cls
        c = CLASSES[cls] if cls else BASELINE
        self.settings = dict(DEFAULT_SETTINGS)
        for k, v in (settings or {}).items():
            if valid_setting(k, v):
                self.settings[k] = v
        # Any non-default setting during the run marks its score entry.
        self.custom = is_custom(self.settings)
        self.seed = seed
        self.rng = random.Random(seed)
        self.depth = depth
        self.practice = depth > 1      # started deeper (--depth): no score
        self.level = 1
        self.xp = 0
        self.xp_next = 10
        self.max_hp = c['hp']
        self.hp = c['hp']
        self.p_dmg = c['dmg']
        self.fov_radius = c['fov']
        self.quiet = c['quiet']        # monsters notice you this much closer
        self.backstab = c['backstab']  # double damage to sleeping monsters
        self.ability = c['ability']
        self.ability_cooldown = c['cooldown']
        self.ability_ready = 0         # turn from which `a` works again
        self.hidden_until = 0          # Vanish: unseen while turns < this
        self.flare_turn = -1           # Flare: big light on this turn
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
        self.mapped = set()
        self.known_items = set()
        self.detect_until = -1
        self.rooms = []
        self.links = []      # (room index, room index) pairs joined by tunnels
        self.potions = c['potions']
        self.keys = 0
        self.vault = set()   # floor tiles of this level's vault, if any
        self.locked_areas = []   # tile sets behind locked doors (vault too)
        self.lock_doors = []     # (door (x, y), index into locked_areas)
        self.daggers = c['daggers']
        self.turns = 0       # player turns taken; drives HP regen
        self.log = []        # notable events, for the run recap (plain data)
        self.in_danger = False   # under 20% HP: a close call is being logged
        self.flash = set()   # tiles hit this turn; the renderer highlights them
        self.killer = None   # kind of the last monster that hit the player
        self.amulets = 0
        self.escaped = False   # the run ended by escaping (a win)
        self.max_potions = MAX_POTIONS
        self.max_daggers = MAX_DAGGERS
        self.dagger_share = DAGGER_SHARE
        self.kill_heal = 0     # HP healed per kill (Bloodstone)
        # The game show (depths/progress.py): achievement ids earned this
        # run, unopened box tiers, relics held / ever found this run, and
        # the last haul of opened boxes (for the box screen).
        self.achievements = []
        self.boxes = []
        self.relics = []
        self.relics_found = []
        self.opened = []
        self.hit_on_depth = False   # for Untouchable
        self.depth_turn0 = 0        # turn you arrived on this depth
        self.depth_kills0 = 0       # kills when you arrived on this depth
        self.perks = []             # perk ids taken, repeats included
        self.perk_picks = 0         # level-ups waiting for a perk pick
        self.perk_offer = []        # the perks on offer for the next pick
        for _ in range(practice_levels(depth)):   # --depth: catch up, with
            self._level_up()                      # random perks
            progress.apply_perk(self, self.rng.choice(progress.perk_pool(self)))
        self.hp = self.max_hp
        self._gen_level()
        if cls == 'scout':           # a scout knows the first level's layout
            self._reveal_layout()
        self.say("Find the stairs '>'. Press ? for help, items and foes.")

    # ---- dungeon generation --------------------------------------------

    def _gen_level(self):
        rng = self.rng
        if self.keys:
            self.keys = 0
            self.say("Your unused key crumbles to dust.")
        self.tiles = [['#'] * W for _ in range(H)]
        self.visible = set()
        self.seen = set()
        self.mapped = set()      # walls/doors/stairs shown by a map scroll
        self.known_items = set() # where a map scroll showed loot
        self.detect_until = -1   # a map scroll shows monsters until then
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

        self.vault = set()
        self.locked_areas, self.lock_doors = [], []
        if (self.depth >= 2 and not is_boss_depth(self.depth)
                and rng.random() < VAULT_CHANCE):
            self._carve_vault()
        doored = self._place_doors(rooms)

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
        if self.vault:
            self._stock_vault(occupied)
        self._lock_side_rooms(
            [d for d in doored if d[0] not in (rooms[0], rooms[-1])], occupied)
        self._place_keys(occupied)
        locked_tiles = set().union(*self.locked_areas)

        n_mon = min(3 + self.depth, 9) * AREA_SCALE
        n_items = self.rng.randint(3 * AREA_SCALE, 5 * AREA_SCALE)
        if 'scavenger' in self.perks:
            n_items += 2
        floor_tiles = [(x, y) for y in range(H) for x in range(W)
                       if self.tiles[y][x] == '.' and (x, y) not in occupied
                       and (x, y) not in locked_tiles]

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
            kind = self._random_item()
            self.items.append({'kind': kind, 'x': x, 'y': y})
            placed += 1

        self.compute_fov()

    def _carve_vault(self):
        """Carve a small room into solid rock, joined to the level by one
        tunnel, and lock its only entrance. Fills self.vault; leaves the map
        untouched if no spot works."""
        rng = self.rng
        for _ in range(300):
            w, h = rng.randint(4, 6), rng.randint(3, 4)
            x, y = rng.randint(3, W - 4 - w), rng.randint(3, H - 4 - h)
            # the room and the ring around it must be solid rock
            if any(self.tiles[yy][xx] != '#'
                   for yy in range(y - 1, y + h + 1)
                   for xx in range(x - 1, x + w + 1)):
                continue
            cx, cy = x + w // 2, y + h // 2
            floor = [(fx, fy) for fy in range(H) for fx in range(W)
                     if self.tiles[fy][fx] == '.']
            tx, ty = min(floor, key=lambda q: abs(q[0] - cx) + abs(q[1] - cy))
            saved = [row[:] for row in self.tiles]
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    self.tiles[yy][xx] = '.'
            self._tunnel(cx, cy, tx, ty)
            # Exactly one opening in the ring around the room (corners
            # count: you can move diagonally), and not on a corner.
            ring = [(xx, yy) for yy in range(y - 1, y + h + 1)
                    for xx in range(x - 1, x + w + 1)
                    if not (x <= xx < x + w and y <= yy < y + h)]
            corners = {(x - 1, y - 1), (x + w, y - 1),
                       (x - 1, y + h), (x + w, y + h)}
            gaps = [q for q in ring if self.tiles[q[1]][q[0]] != '#']
            if len(gaps) != 1 or gaps[0] in corners:
                self.tiles = saved
                continue
            self.tiles[gaps[0][1]][gaps[0][0]] = LOCKED
            self.vault = {(xx, yy) for yy in range(y, y + h)
                          for xx in range(x, x + w)}
            self.locked_areas.append(set(self.vault))
            self.lock_doors.append((gaps[0], len(self.locked_areas) - 1))
            return

    def _room_entrances(self, room):
        """Every tile you can walk into this room from, or None if the room
        can't be sealed with doors: an open corner (a diagonal way in) or an
        entrance wider than one tile."""
        x, y, w, h = room
        for cx, cy in ((x - 1, y - 1), (x + w, y - 1),
                       (x - 1, y + h), (x + w, y + h)):
            if 0 <= cx < W and 0 <= cy < H and self.tiles[cy][cx] != '#':
                return None
        edges = ([(xx, y - 1, 1, 0) for xx in range(x, x + w)]
                 + [(xx, y + h, 1, 0) for xx in range(x, x + w)]
                 + [(x - 1, yy, 0, 1) for yy in range(y, y + h)]
                 + [(x + w, yy, 0, 1) for yy in range(y, y + h)])
        entrances = []
        for ex, ey, ax, ay in edges:
            if not (0 < ex < W - 1 and 0 < ey < H - 1):
                continue
            t = self.tiles[ey][ex]
            if t == '#':
                continue
            if t != '.' or self.tiles[ey - ay][ex - ax] != '#' or \
                    self.tiles[ey + ay][ex + ax] != '#':
                return None              # a wide gap: can't be closed off
            entrances.append((ex, ey))
        return entrances

    def _place_doors(self, rooms):
        """All or nothing: a room gets a door on every entrance, or none, so
        closing its doors really seals it. Returns [(room, doors)]."""
        rng = self.rng
        doored = []
        for room in rooms:
            entrances = self._room_entrances(room)
            if not entrances or rng.random() >= ROOM_DOOR_CHANCE:
                continue
            for ex, ey in entrances:
                self.tiles[ey][ex] = CLOSED if rng.random() < 0.7 else OPEN
            doored.append((room, entrances))
        return doored

    def _lock_side_rooms(self, doored, occupied):
        """Lock up to MAX_LOCKED_ROOMS doored rooms, each holding 1-2 items,
        but only if everything outside them stays reachable without a key."""
        rng = self.rng
        candidates = list(doored)
        rng.shuffle(candidates)
        locked = 0
        for (x, y, w, h), doors in candidates:
            if locked >= MAX_LOCKED_ROOMS or rng.random() >= LOCKED_ROOM_CHANCE:
                continue
            inside = {(xx, yy) for yy in range(y, y + h) for xx in range(x, x + w)}
            if inside & occupied:
                continue
            before = {d: self.tiles[d[1]][d[0]] for d in doors}
            for dx, dy in doors:
                self.tiles[dy][dx] = LOCKED
            reach = self.flood_reachable(through_locked=False)
            behind_locks = set().union(inside, *self.locked_areas)
            outside = {(xx, yy) for yy in range(H) for xx in range(W)
                       if self.tiles[yy][xx] not in ('#', LOCKED)
                       and (xx, yy) not in behind_locks}
            if not outside <= reach:     # would cut something off: undo
                for (dx, dy), t in before.items():
                    self.tiles[dy][dx] = t
                continue
            self.locked_areas.append(inside)
            for d in doors:
                self.lock_doors.append((d, len(self.locked_areas) - 1))
            for lx, ly in rng.sample(sorted(inside), rng.randint(1, 2)):
                self.items.append({'kind': self._random_item(),
                                   'x': lx, 'y': ly})
                occupied.add((lx, ly))
            locked += 1

    def _place_keys(self, occupied):
        """One key per locked area, each where you can reach it without a
        key. Keys are generic: any key fits any lock on this level."""
        if not self.locked_areas:
            return
        reach = self.flood_reachable(through_locked=False)
        behind_locks = set().union(*self.locked_areas)
        spots = sorted(q for q in reach if self.tiles[q[1]][q[0]] == '.'
                       and q not in occupied and q not in behind_locks)
        for kx, ky in self.rng.sample(spots, len(self.locked_areas)):
            self.items.append({'kind': 'key', 'x': kx, 'y': ky})
            occupied.add((kx, ky))

    def _stock_vault(self, occupied):
        """Loot and sleeping guardians inside the vault."""
        rng = self.rng
        spots = rng.sample(sorted(self.vault), 7)
        n_items, n_guards = rng.randint(3, 4), rng.randint(2, 3)
        for i, (x, y) in enumerate(spots[:n_items]):
            kind = rng.choice(['whetstone', 'charm']) if i == 0 \
                else self._random_item()
            self.items.append({'kind': kind, 'x': x, 'y': y})
            occupied.add((x, y))
        for x, y in spots[n_items:n_items + n_guards]:
            m = self._make_monster(self._pick_kind(), x, y)
            m['hp'] = m['max_hp'] = int(m['max_hp'] * GUARDIAN_HP)
            m['guardian'] = True
            self.monsters.append(m)
            occupied.add((x, y))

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

    def _random_item(self):
        """A random floor item. At most one map scroll per level: once one
        is on the floor, a scroll roll is rerolled."""
        pool = RANDOM_ITEMS
        if any(it['kind'] == 'scroll' for it in self.items):
            pool = [k for k in RANDOM_ITEMS if k != 'scroll']
        return self.rng.choice(pool)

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
                'revealed_until': -1,   # hidden monsters show up to this turn
                'aim': None}         # archers: the line they'll fire along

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

    def flood_reachable(self, sx=None, sy=None, through_locked=True):
        """Tiles reachable from spawn (or a given point). Doors count as
        passable; locked ones only if through_locked."""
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
                if not (0 <= nx < W and 0 <= ny < H):
                    continue
                t = self.tiles[ny][nx]
                if t != '#' and (through_locked or t != LOCKED):
                    stack.append((nx, ny))
        return seen

    # ---- field of view ----------------------------------------------------

    def _los(self, x0, y0, x1, y1):
        """Bresenham line of sight; False if a wall blocks before endpoint.
        A diagonal step through a gap where two blocking tiles only touch
        at their corners is blocked too, so light can't squeeze past a
        corner. (The tile right next to you is always visible.)"""
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = sign(x1 - x0)
        sy = sign(y1 - y0)
        err = dx - dy
        x, y = x0, y0
        first = True
        while (x, y) != (x1, y1):
            e2 = 2 * err
            px, py = x, y
            if e2 > -dy:
                err -= dy
                x += sx
            if e2 < dx:
                err += dx
                y += sy
            if x != px and y != py and not first and \
                    blocks_sight(self.tiles[py][x]) and \
                    blocks_sight(self.tiles[y][px]):
                return False
            first = False
            if (x, y) == (x1, y1):
                break
            if blocks_sight(self.tiles[y][x]):
                return False
        return True

    def set_setting(self, key, value):
        self.settings[key] = value
        if is_custom(self.settings):
            self.custom = True
        self.compute_fov()   # fog may have changed

    def compute_fov(self):
        self.visible = set()
        r = FLARE_RADIUS if self.turns == self.flare_turn else self.fov_radius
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
            self._level_up()
            self.say("You feel stronger! Level %d: pick a perk." % self.level,
                     'good')
            self.log_event('level', level=self.level)

    def _level_up(self):
        """+2 max HP and heal 10, and a perk to pick before your next turn."""
        self.level += 1
        self.max_hp += 2
        self.hp = min(self.max_hp, self.hp + 10)
        self.xp_next = self.level * 10
        self.perk_picks += 1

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
        if it['kind'] == 'potion' and self.potions >= self.max_potions:
            self.say("A potion. Your pack is full.")
            return   # stays on the floor to come back for
        if it['kind'] == 'dagger' and self.daggers >= self.max_daggers:
            self.say("A dagger. You can't carry more.")
            return
        self.items.remove(it)
        if it['kind'] == 'key':
            self.keys += 1
            self.say("You pick up a key. It opens a locked door on this level.",
                     'good')
            return
        if it['kind'] == 'dagger':   # no score: thrown daggers come back
            self.daggers += 1
            self.say("You pick up a dagger (%d/%d)."
                     % (self.daggers, self.max_daggers), 'good')
            return
        self.score += 3
        if it['kind'] == 'potion':
            self.potions += 1
            self.say("You pack a potion (%d/%d). d drinks."
                     % (self.potions, self.max_potions), 'good')
        elif it['kind'] == 'whetstone':
            self.p_dmg += 1
            self.say("You sharpen your blade. +1 damage.", 'good')
            self.log_event('pickup', kind='whetstone')
        elif it['kind'] == 'charm':
            self.max_hp += 2
            self.hp += 2
            self.say("A vital charm. +2 max HP.", 'good')
            self.log_event('pickup', kind='charm')
        elif it['kind'] == 'scroll':
            self._reveal_layout(detect=True)
            self.say("The scroll maps this level: walls, loot and, for a "
                     "while, every monster.", 'good')
        elif it['kind'] == 'amulet':
            self.amulets += 1
            self.log_event('amulet', count=self.amulets)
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

    def _reveal_layout(self, detect=False):
        """Map the level: every wall touching open ground, every door and the
        stairs go into `mapped`. Floor is NOT marked, so the dots still show
        only where you've been. With detect (a map scroll) it also shows the
        loot, and the monsters for DETECT_TURNS turns since they move."""
        for y in range(H):
            for x in range(W):
                if self.tiles[y][x] == '#':
                    continue
                if self.tiles[y][x] != '.':           # doors and stairs
                    self.mapped.add((x, y))
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < W and 0 <= ny < H and \
                                self.tiles[ny][nx] == '#':
                            self.mapped.add((nx, ny))
        if detect:
            self.known_items = {(it['x'], it['y']) for it in self.items}
            self.detect_until = self.turns + DETECT_TURNS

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
        self.hp = min(self.max_hp, self.hp + self.potion_heal())
        self.say("You drink a potion. +%d HP." % (self.hp - before), 'good')
        for it in self.items:   # a slot just freed: grab a potion underfoot
            if it['kind'] == 'potion' and (it['x'], it['y']) == (self.px, self.py):
                self._pickup(it)
                break
        return True

    def potion_heal(self):
        """What a potion heals you (Apothecary: half as much again)."""
        heal = potion_heal(self.max_hp)
        return heal * 3 // 2 if 'apothecary' in self.perks else heal

    def regen_turns(self):
        """You regain 1 HP every this many turns (Second Wind: fewer)."""
        return progress.SECOND_WIND_TURNS if 'second_wind' in self.perks \
            else REGEN_TURNS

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
            if not (0 <= nx < W and 0 <= ny < H) or \
                    self.tiles[ny][nx] in ('#', CLOSED, LOCKED):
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
            self._hit_monster(target, self.dagger_dmg(), 'Your dagger hits',
                              how='dagger')
        else:
            self.say("Your dagger clatters to the floor.")
        return True

    def dagger_dmg(self):
        """What a thrown dagger does: DAGGER_SHARE of your Dmg, rounded,
        at least 1. Walking into a foe does your full Dmg."""
        return max(1, int(self.p_dmg * self.dagger_share + 0.5))

    def describe(self, x, y):
        """One line about a tile, for look mode. Only says what you know:
        what you see, what you remember, and what a map scroll showed."""
        if (x, y) == (self.px, self.py):
            return "You. HP %d/%d, Dmg %d." % (self.hp, self.max_hp, self.p_dmg)
        t = self.tiles[y][x]
        vis = (x, y) in self.visible
        if vis:
            m = self.monster_at(x, y)
            if m is not None and self.can_see_monster(m):
                return "%s, %d/%d HP, hits for %d, %s." % (
                    with_article(m['kind']).capitalize(), m['hp'],
                    m['max_hp'], m['dmg'],
                    'awake' if m['awake'] else 'asleep')
        elif self.turns <= self.detect_until:
            m = self.monster_at(x, y)
            if m is not None and not m['hidden']:
                return "%s (the map scroll)." % with_article(
                    m['kind']).capitalize()
        it = self.item_at(x, y)
        if it is not None and (vis or ((x, y) in self.known_items
                                       and t != '>')):
            text = ITEM_LOOK[it['kind']]
            if it['kind'] == 'potion':
                text %= self.potion_heal()
            elif it['kind'] == 'dagger':
                text %= self.dagger_dmg()
            on = ' (on the stairs)' if t == '>' else ''
            far = '' if vis else ' (the map scroll)'
            return text[:-1] + on + far + '.'
        known = (x, y) in self.seen or (x, y) in self.mapped or \
            (not self.settings['fog'] and t == '#')
        if not known:
            return "Unexplored."
        what = {'#': "A wall.", '>': "Stairs down.",
                CLOSED: "A closed door.", OPEN: "An open door.",
                LOCKED: ("A locked door; your key fits." if self.keys
                         else "A locked door. Find a key on this level.")
                }.get(t, "Floor.")
        return what if vis else what[:-1] + " (remembered)."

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
        t = self.tiles[ny][nx]
        if t == '#':
            return False
        if t == CLOSED:
            self.tiles[ny][nx] = OPEN
            self.say("You open the door.")
            return True
        if t == LOCKED:
            return self._unlock(nx, ny)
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
            progress.on_descend(self)
            self.depth += 1
            self.score += 25
            self.say("You descend to depth %d." % self.depth)
            self.log_event('depth')
            self._gen_level()
            self.depth_turn0, self.depth_kills0 = self.turns, self.kills
            self.hit_on_depth = False
            if self.boxes:
                progress.open_boxes(self)
        return True

    def _unlock(self, x, y):
        """Use a key on a locked door: every door of that area unlocks (the
        one you used swings open). A vault's guardians wake up."""
        if not self.keys:
            self.say("Locked. There must be a key on this level.")
            return False
        area = next((i for d, i in self.lock_doors if d == (x, y)), None)
        self.keys -= 1
        doors = [d for d, i in self.lock_doors if i == area] or [(x, y)]
        for dx, dy in doors:
            self.tiles[dy][dx] = OPEN if (dx, dy) == (x, y) else CLOSED
        self.lock_doors = [(d, i) for d, i in self.lock_doors if i != area]
        tiles = self.locked_areas[area] if area is not None else set()
        if not (tiles & self.vault):
            self.say("The key turns. The lock clicks open.", 'good')
            self.log_event('unlock')
            return True
        self.say("The key turns. The vault door grinds open!", 'good')
        self.log_event('vault')
        woke = False
        for m in self.monsters:
            if (m['x'], m['y']) in self.vault:
                m['awake'], m['tx'], m['ty'], m['lost'] = (
                    True, self.px, self.py, 0)
                woke = True
        if woke:
            self.say("Something in the vault stirs...", 'warn')
        return True

    def close_door(self, dx, dy):
        """Close the open door next to you. Returns True if it used a turn."""
        self.flash = set()
        x, y = self.px + dx, self.py + dy
        if not (0 <= x < W and 0 <= y < H) or self.tiles[y][x] != OPEN:
            self.say("There's no open door there.")
            return False
        if self.monster_at(x, y) or self.item_at(x, y):
            self.say("Something is in the way.")
            return False
        hunted = any(m['awake'] and m['lost'] == 0 and
                     max(abs(m['x'] - self.px), abs(m['y'] - self.py)) <= 3
                     for m in self.monsters)
        self.tiles[y][x] = CLOSED
        self.say("You close the door.")
        if hunted:
            self.log_event('door_slam')
        return True

    # ---- class abilities (the `a` key) -----------------------------------

    def ability_wait(self):
        """Turns until the ability is ready (0 = ready)."""
        return max(0, self.ability_ready - self.turns)

    def use_ability(self, dx=0, dy=0):
        """Use the class ability. Bash needs a direction. Returns True if it
        used a turn (it then goes on cooldown)."""
        self.flash = set()
        if not self.ability:
            self.say("You have no special ability.")
            return False
        if self.ability_wait():
            self.say("%s isn't ready (%d more turns)."
                     % (ABILITY_NAMES[self.ability], self.ability_wait()))
            return False
        used = {'bash': self._bash, 'vanish': self._vanish,
                'flare': self._flare}[self.ability](dx, dy)
        if used:
            self.ability_ready = self.turns + self.ability_cooldown
        return used

    def _bash(self, dx, dy):
        m = self.monster_at(self.px + dx, self.py + dy)
        if m is None or (dx, dy) == (0, 0):
            self.say("There's nothing there to bash.")
            return False
        slammed = False
        for _ in range(BASH_DISTANCE):
            nx, ny = m['x'] + dx, m['y'] + dy
            if not (0 <= nx < W and 0 <= ny < H) or \
                    self.tiles[ny][nx] in ('#', CLOSED, LOCKED):
                slammed = True
                break
            if self.monster_at(nx, ny) is not None:
                break
            m['x'], m['y'] = nx, ny
        m['stun'] = 1
        m['aim'] = None
        self.say("You shield-bash the %s!" % m['kind'], 'good')
        if slammed:
            self._hit_monster(m, BASH_WALL_DMG,
                              'It slams into the wall! You hurt', how='bash')
        else:
            m['awake'], m['tx'], m['ty'], m['lost'] = True, self.px, self.py, 0
            self.flash.add((m['x'], m['y']))
        return True

    def _vanish(self, dx, dy):
        """Unseen for VANISH_TURNS, and every monster loses interest: awake
        ones go back to sleep, so they must spot you again to chase."""
        self.hidden_until = self.turns + 1 + VANISH_TURNS
        for m in self.monsters:
            m['tx'], m['ty'] = m['x'], m['y']
            m['aim'] = None
            m['awake'] = False
            m['lost'] = 0
        self.say("You melt into the shadows.", 'good')
        return True

    def _flare(self, dx, dy):
        self.flare_turn = self.turns + 1   # the turn after this action
        self.say("You light a flare. The dark pulls back.", 'good')
        return True

    def _hit_monster(self, m, dmg, who='You hit', how='melee'):
        """Player damage to m: flash, reveal, kill + XP, or a slime split.
        how (melee/dagger/bash) goes into the kill event, for achievements."""
        # A cleave's leftover damage is no blow of its own: no backstab,
        # and it can't earn Assassin.
        one_blow = not m['awake'] and m['hp'] == m['max_hp'] and how != 'cleave'
        if self.backstab and not m['awake'] and how != 'cleave':
            dmg *= 2
            who = 'You backstab'
        m['hp'] -= dmg
        self.flash.add((m['x'], m['y']))
        m['revealed_until'] = self.turns + 1   # a hit shade shows this turn
        if m['hp'] <= 0:
            self.monsters.remove(m)
            self.kills += 1
            self.say("You kill the %s! +%d xp" % (m['kind'], m['xp']), 'kill')
            if self.kill_heal:
                self.hp = min(self.max_hp, self.hp + self.kill_heal)
            self.log_event('kill', kind=m['kind'], how=how, one_blow=one_blow,
                           guardian=m.get('guardian', False))
            self.gain_xp(m['xp'])
            if how in ('melee', 'cleave') and m['hp'] < 0 \
                    and 'cleave' in self.perks:
                self._cleave(-m['hp'])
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

    def _cleave(self, dmg):
        """Cleave: a melee kill's leftover damage hits another foe next to
        you. Its kill can cleave on in turn."""
        for m in self.monsters:
            if max(abs(m['x'] - self.px), abs(m['y'] - self.py)) <= 1:
                self._hit_monster(m, dmg, 'Your swing carries into',
                                  how='cleave')
                return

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
                c['guardian'] = m.get('guardian', False)
                self.monsters.append(c)
                self.say("The %s splits in two!" % m['kind'], 'warn')
                return

    def can_see_monster(self, m):
        """In your field of view, and for hidden kinds also next to you or
        just hit."""
        if (m['x'], m['y']) not in self.visible:
            return False
        if not m['hidden'] or self.turns == self.flare_turn:
            return True
        near = max(abs(self.px - m['x']), abs(self.py - m['y'])) <= 1
        return near or self.turns <= m['revealed_until']

    def _hurt_player(self, m, verb, melee=True):
        dmg = m['dmg']
        if 'thick_skin' in self.perks:
            dmg = max(1, dmg - 1)
        self.hp -= dmg
        self.hit_on_depth = True
        self.killer = m['kind']
        self.flash.add((self.px, self.py))
        self.say("The %s %s you for %d." % (m['kind'], verb, dmg), 'hurt')
        if dmg * 3 >= self.max_hp:               # a third of you in one blow
            self.log_event('big_hit', kind=m['kind'], dmg=dmg)
        if (MONSTER_TYPES[m['kind']].get('drain') and self.hp > 0
                and m['hp'] < m['max_hp']):
            # Half the bite: out-hit that and you win the exchange.
            healed = min(dmg // 2, m['max_hp'] - m['hp'])
            m['hp'] += healed
            self.say("The %s drinks your blood (+%d HP)." % (m['kind'], healed),
                     'warn')
        progress.phoenix_save(self)
        if (melee and self.hp > 0 and 'riposte' in self.perks
                and self.rng.random() < progress.RIPOSTE_CHANCE):
            self._hit_monster(m, self.p_dmg, 'You riposte', how='riposte')

    def _can_walk_to(self, m, dx, dy):
        nx, ny = m['x'] + dx, m['y'] + dy
        if not (0 <= nx < W and 0 <= ny < H):
            return False
        if self.tiles[ny][nx] in ('#', CLOSED, LOCKED):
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
        if (0 <= nx < W and 0 <= ny < H and self.tiles[ny][nx] == CLOSED
                and not MONSTER_TYPES[m['kind']].get('no_doors')):
            # It barges through: opens the door and steps into the doorway in
            # one move, so you can't hold a door shut against it forever.
            self.tiles[ny][nx] = OPEN
            m['x'], m['y'] = nx, ny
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

        if m['ranged'] and self._archer_turn(m):
            return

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

    def _archer_turn(self, m):
        """Aim one turn, fire along that fixed line the next. Returns True if
        that used the monster's turn. Adjacent archers melee instead."""
        adjacent = max(abs(self.px - m['x']), abs(self.py - m['y'])) <= 1
        aim, m['aim'] = m['aim'], None
        if aim is not None and not adjacent:
            if (self.px, self.py) in aim and \
                    self._los(self.px, self.py, m['x'], m['y']):
                self._hurt_player(m, 'shoots', melee=False)
            else:
                self.say("An arrow whistles past.")
            return True
        if not adjacent and self._sees_player(m, m['ranged']):
            m['aim'] = self.line(m['x'], m['y'], self.px, self.py)
            if self.can_see_monster(m):
                self.say("The %s takes aim at you!" % m['kind'], 'warn')
            else:
                self.say("You hear a bowstring creak.", 'warn')
            return True
        return False

    def line(self, x0, y0, x1, y1):
        """Tiles on the straight line from (x0, y0) to (x1, y1), not
        including the start. Same stepping as _los."""
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx, sy = sign(x1 - x0), sign(y1 - y0)
        err = dx - dy
        x, y = x0, y0
        out = []
        while (x, y) != (x1, y1):
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x += sx
            if e2 < dx:
                err += dx
                y += sy
            out.append((x, y))
        return out

    def _sees_player(self, m, radius):
        """Within radius and in line of sight, traced from the player like
        FOV. (A Scout's sight is longer than a monster's tracking range, so
        it can see things that can't see it yet.) Nothing sees you while
        Vanish lasts."""
        if self.turns < self.hidden_until:
            return False
        dx, dy = self.px - m['x'], self.py - m['y']
        return (dx * dx + dy * dy <= radius * radius
                and self._los(self.px, self.py, m['x'], m['y']))

    def monsters_turn(self):
        for m in list(self.monsters):
            if m not in self.monsters:
                continue
            if m.get('stun'):              # Shield Bash: loses this turn
                m['stun'] -= 1
                continue
            if not m['awake']:
                # Asleep: wakes only on *seeing* you within its wake radius.
                if not self._sees_player(m, max(1, m['wake'] - self.quiet)):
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

    def log_event(self, what, **detail):
        e = dict(turn=self.turns, depth=self.depth, what=what, **detail)
        self.log.append(e)
        progress.on_event(self, e)

    def _check_close_call(self):
        """Log each time you drop to 20% HP or less and live; re-arms once
        you're back above half."""
        if 0 < self.hp <= self.max_hp // 5 and not self.in_danger:
            self.in_danger = True
            self.log_event('close_call', hp=self.hp)
        elif self.hp > self.max_hp // 2:
            self.in_danger = False

    def end_turn(self):
        """Everything that happens after the player's action."""
        self.monsters_turn()
        self._check_close_call()
        progress.check_state(self)
        self.turns += 1
        if (self.settings['regen'] and self.turns % self.regen_turns() == 0
                and 0 < self.hp < self.max_hp):
            self.hp += 1
        self.compute_fov()


SAVE_VERSION = 4   # 4: round 4 (achievements...); 3: map-scroll memory


def _encode(v):
    """JSON-safe copy: sets and tuples become tagged lists (JSON has
    neither), everything else is copied as is."""
    if isinstance(v, set):
        return {'__set__': [_encode(x) for x in sorted(v)]}
    if isinstance(v, tuple):
        return {'__tuple__': [_encode(x) for x in v]}
    if isinstance(v, list):
        return [_encode(x) for x in v]
    if isinstance(v, dict):
        assert all(isinstance(k, str) for k in v), 'save dict keys must be str'
        return {k: _encode(x) for k, x in v.items()}
    return v


def _decode(v):
    if isinstance(v, dict):
        if set(v) == {'__set__'}:
            return {_decode(x) for x in v['__set__']}
        if set(v) == {'__tuple__'}:
            return tuple(_decode(x) for x in v['__tuple__'])
        return {k: _decode(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_decode(x) for x in v]
    return v


def game_to_dict(g):
    """The whole game as JSON-safe data, random-number state included, so a
    loaded game carries on exactly as it would have."""
    state = {k: v for k, v in g.__dict__.items() if k != 'rng'}
    state['rng'] = g.rng.getstate()
    return {'version': SAVE_VERSION, 'game': _encode(state)}


def game_from_dict(data):
    """Rebuild a Game from game_to_dict's output. Raises ValueError if the
    data is from another save version or doesn't look like a game."""
    if not isinstance(data, dict) or data.get('version') != SAVE_VERSION:
        raise ValueError('incompatible save')
    state = _decode(data['game'])
    if not isinstance(state, dict) or \
            not set(Game(1).__dict__) <= set(state):
        raise ValueError('not a saved game (fields missing)')
    g = Game.__new__(Game)
    rng_state = state.pop('rng')
    g.__dict__.update(state)
    g.rng = random.Random()
    g.rng.setstate(rng_state)
    return g


def plural(noun, n):
    if n == 1:
        return noun
    return noun + ('es' if noun.endswith(('ch', 'sh', 's')) else 's')


def with_article(noun):
    return ('an ' if noun[:1] in 'aeiou' else 'a ') + noun
