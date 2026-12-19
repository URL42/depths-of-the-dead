"""Everything drawn on the terminal: map, status bar, help, overview,
options and game-over screens, plus raw keyboard input (Terminal).
"""
from __future__ import annotations

import os
import re
import sys
import time

from .progress import ACHIEVEMENTS, PERKS, RELICS, TIERS, perk_counts
from .rules import (
    BASH_DISTANCE,
    BOSS_EVERY,
    CLASSES,
    CLOSED,
    DEFAULT_SETTINGS,
    DETECT_TURNS,
    DIFFICULTY_SCALE,
    FLARE_RADIUS,
    FOV_RADIUS,
    ITEM_TYPES,
    LOCKED,
    LOSE_TRACK_TURNS,
    MONSTER_TYPES,
    OPEN,
    REGEN_TURNS,
    THROW_RANGE,
    VANISH_TURNS,
    VIEW_H,
    H,
    W,
    is_boss_depth,
    kinds_at,
    monster_stats,
    next_boss_depth,
    plural,
)
from .storage import MAX_SCORES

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

# Walls and floor within your light are drawn bright, everything else dim
# from memory.
COL_WALL_VIS = 147    # lavender: walls your light falls on
COL_FLOOR_VIS = 243   # the original's lit floor dot
COL_FLOOR_MEM = 237
COL_WALL_MEM = 239    # dark grey: walls out of your light
# Your light stops this many tiles short of your sight radius. Beyond it you
# still see monsters and items, but walls and floor stay dark.
LIGHT_SHORTFALL = 2
COL_STAIR_VIS = 226
COL_STAIR_MEM = 100
COL_DOOR_VIS = 137
COL_DOOR_MEM = 94
COL_LOCKED = 220
COL_PLAYER = 230
COL_MON = {'rat': 173, 'orc': 208, 'wraith': 51, 'lich': 135,
           'slime': 70, 'archer': 179, 'shade': 99, 'vampire': 125}
COL_ITEM = {'potion': 196, 'whetstone': 250, 'charm': 201, 'amulet': 226,
            'dagger': 252, 'scroll': 229, 'key': 220}
COL_HP_OK = 71
COL_HP_LOW = 178
COL_HP_CRIT = 160
COL_MSG = {'info': 250, 'hurt': 203, 'kill': 220, 'good': 114, 'warn': 208,
           'narrator': 213}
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


CAMERA_MARGIN = 6   # rows kept between you and the top/bottom of the view


def camera_top(focus_y, prev_top=None):
    """First map row on screen, clamped so it never shows rows outside the
    map. With no previous view it centres on focus_y. Otherwise it's a
    dead-zone camera: the view holds still while focus_y stays at least
    CAMERA_MARGIN rows from its edges, so your light visibly sweeps across
    the walls instead of the whole map sliding under you every step."""
    if prev_top is None:
        top = focus_y - VIEW_H // 2
    else:
        top = prev_top
        if focus_y < top + CAMERA_MARGIN:
            top = focus_y - CAMERA_MARGIN
        elif focus_y > top + VIEW_H - 1 - CAMERA_MARGIN:
            top = focus_y - (VIEW_H - 1 - CAMERA_MARGIN)
    return max(0, min(H - VIEW_H, top))


def overview_lines(g):
    """The whole map squeezed into VIEW_H rows, two map rows per line.
    Shows what tile_glyph would (seen tiles, or walls with fog off), with
    priority @ > stairs > door > floor > wall. Pure, so tested."""
    rank = {'@': 5, '>': 4, '+': 3, '.': 2, '#': 1, ' ': 0}
    lines = []
    for sy in range(VIEW_H):
        row = []
        for x in range(W):
            best = ' '
            for y in (2 * sy, 2 * sy + 1):
                if y >= H:
                    continue
                ch = tile_glyph(g, x, y)[0]
                # anything else (loot, monsters) outranks floor and walls
                if (x, y) == (g.px, g.py):
                    ch = '@'
                if rank.get(ch, 3) > rank.get(best, 3):
                    best = ch
            row.append(best)
        lines.append(''.join(row))
    return lines


def aim_tiles(g):
    """Tiles an archer you can see is aiming along (drawn highlighted)."""
    out = set()
    for m in g.monsters:
        if m.get('aim') and g.can_see_monster(m):
            out.update(m['aim'])
    return out & g.visible


def in_light(g, x, y):
    """Whether (x, y) is close enough to be lit: your sight radius (a Flare
    counts) minus LIGHT_SHORTFALL."""
    radius = FLARE_RADIUS if g.turns == g.flare_turn else g.fov_radius
    reach = radius - LIGHT_SHORTFALL
    return (x - g.px) ** 2 + (y - g.py) ** 2 <= reach * reach


def _remembered(t):
    """How a known-but-unlit tile looks."""
    if t == '#':
        return '#', COL_WALL_MEM
    if t == '>':
        return '>', COL_STAIR_MEM
    if t in (CLOSED, LOCKED):
        return '+', COL_DOOR_MEM
    if t == OPEN:
        return "'", COL_DOOR_MEM
    return '.', COL_FLOOR_MEM


def _scroll_overlay(g, x, y, ch, col):
    """Out of your light: loot a map scroll found, and monsters while its
    detection lasts (shades stay hidden)."""
    if g.turns <= g.detect_until:
        m = g.monster_at(x, y)
        if m is not None and not m['hidden']:
            return m['glyph'], COL_MON_ASLEEP
    if (x, y) in g.known_items and g.tiles[y][x] != '>':
        it = g.item_at(x, y)
        if it is not None:
            return ITEM_TYPES[it['kind']], COL_ITEM[it['kind']]
    return ch, col


def tile_glyph(g, x, y):
    """(char, colour) to draw at (x, y). Pure, so the fog rules are tested.

    Never-seen tiles are blank, walls included (fog of war). With fog off,
    or after a map scroll, walls are drawn dark so you see the layout, but
    floor dots appear only where you've been. Seen-but-not-visible tiles are
    drawn dim from memory, without monsters; a map scroll also shows the loot
    it found, and every monster for a while.
    """
    vis = (x, y) in g.visible
    mem = (x, y) in g.seen
    if not (vis or mem):
        ch, col = ' ', 250
        if (x, y) in g.mapped or (not g.settings['fog']
                                  and g.tiles[y][x] == '#'):
            ch, col = _remembered(g.tiles[y][x])
        return _scroll_overlay(g, x, y, ch, col)
    t = g.tiles[y][x]
    if t == '#':
        ch = '#'
        col = COL_WALL_VIS if vis and in_light(g, x, y) else COL_WALL_MEM
    elif t == '>':
        ch, col = '>', COL_STAIR_VIS if vis else COL_STAIR_MEM
    elif t in (CLOSED, LOCKED):
        ch = '+'
        col = (COL_LOCKED if t == LOCKED else COL_DOOR_VIS) if vis \
            else COL_DOOR_MEM
    elif t == OPEN:
        ch, col = "'", COL_DOOR_VIS if vis else COL_DOOR_MEM
    else:
        ch = '.'
        col = (COL_FLOOR_VIS if vis and in_light(g, x, y)
               else COL_FLOOR_MEM)
    if not vis:
        return _scroll_overlay(g, x, y, ch, col)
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
        'DEPTHS OF THE DEAD: how to play (1/3)         any key: next',
        '',
        'Goal    Depth %d: kill the lich and take its Amulet ("). Then e'
        % BOSS_EVERY,
        '        escapes (score x amulets) or go deeper: a lich every %d.'
        % BOSS_EVERY,
        'Move    hjkl or arrows, yubn diagonals. Walk into a foe to',
        '        attack it. Step onto > to go one depth deeper.',
        "Doors   + closed (walk in to open), ' open; c closes one.",
        'Keys    . wait  d drink  t throw  x look  e escape  a ability',
        '        c close door   m overview   o options   ? help   q quit',
        '        / ask the Dungeon AI anything (when the narrator is on)',
        '',
        'You     %s. HP %d/%d   Dmg %d   Level %d   XP %d/%d'
        % ((CLASSES[g.cls]['name'] if g.cls else 'Adventurer'), g.hp,
           g.max_hp, g.p_dmg, g.level, g.xp, g.xp_next),
        '        Every hit you land does Dmg damage. Kills give XP.',
        '        Level up: +2 max HP, heal 10 HP, and pick a perk.',
        ('        You regain 1 HP every %d turns.' % g.regen_turns()
         if g.settings['regen'] else '        HP regen is off (o: options).'),
        'Pack    Potions %d/%d, daggers %d/%d (status bar: !%d )%d).'
        % (g.potions, g.max_potions, g.daggers, g.max_daggers, g.potions,
           g.daggers),
        '',
        'Items   !  potion     goes in your pack; d heals %d HP'
        % g.potion_heal(),
        '        /  whetstone  +1 Dmg, permanent',
        '        *  charm      +2 max HP, permanent',
        '        )  dagger     t + direction throws it %d tiles for %d'
        % (THROW_RANGE, g.dagger_dmg()),
        '                      (60%% of Dmg); walk over it to pick it up',
        '        ?  map scroll: walls and loot, monsters for %d turns'
        % DETECT_TURNS,
        "        -  key        opens one locked area (gold +) this level",
        '        "  amulet     every %d depths; take it, then e escapes'
        % BOSS_EVERY,
        '',
        'Seed    %d  (replay this dungeon with --seed %d)' % (g.seed, g.seed),
    ]
    if g.ability:
        at = next(i for i, line in enumerate(page1) if line.startswith('Pack'))
        page1.insert(at, '        ' + ABILITY_HELP[g.ability])
    page2 = [
        'DEPTHS OF THE DEAD: foes (3/3)               any key: back',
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
        if base.get('no_doors'):
            notes.append('no doors')
        if base['fast']:
            notes.append('sometimes moves twice')
        if base['slow'] and g.settings['slow_orcs']:
            notes.append('slow, can be outrun')
        if base.get('splits'):
            notes.append('splits')
        if base.get('ranged'):
            notes.append('aims, then fires')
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
    return [page1, run_page(g), page2]


def run_page(g):
    """Help page 2: this run's perks, relics and achievements. Pure, so
    tested."""
    lines = ['DEPTHS OF THE DEAD: your run (2/3)            any key: next', '']
    perks = wrap_text(', '.join(perk_counts(g)) or
                      'none yet: one per level-up', W - 9, ' ' * 8)
    lines += ['Perks   ' + perks[0].lstrip()] + perks[1:] + ['']
    lines.append('Relics  ' + ('none yet: gold loot boxes hold them'
                               if not g.relics_found else ''))
    for rid in g.relics_found:
        rname, what = RELICS[rid]
        used = '' if rid in g.relics else ' (used up)'
        lines += wrap_text('%s: %s%s' % (rname, what, used), W - 9, '  ')
    lines.append('')
    lines.append('Achieved  %d of %d. Each earns a %s loot box;'
                 % (len(g.achievements), len(ACHIEVEMENTS), '/'.join(TIERS)))
    lines.append('          boxes open when you take the stairs.')
    if g.boxes:
        lines.append('          Unopened: %s.' % ', '.join(
            '%d %s' % (g.boxes.count(t), t) for t in TIERS if t in g.boxes))
    shown = 0
    for aid in reversed(g.achievements):      # newest first, while they fit
        aname, tier, what = ACHIEVEMENTS[aid]
        block = wrap_text('%s: %s' % (aname, what), W - 12, ' ' * 10)
        block[0] = '  %-6s  ' % tier + block[0].lstrip()
        if len(lines) + len(block) > 27:
            break
        lines += block
        shown += 1
    if shown < len(g.achievements):
        lines.append('  ...and %d more (all in the recap).'
                     % (len(g.achievements) - shown))
    return lines


def wrap_text(text, width, indent=''):
    """Word-wrap text into lines of at most `width`, each indented."""
    out, line = [], ''
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(indent + line)
            line = word
        else:
            line = (line + ' ' + word).strip()
    if line:
        out.append(indent + line)
    return out


def perk_lines(g, offer):
    """The level-up screen: pick one of `offer`. Pure, so tested."""
    more = ' (%d to pick)' % g.perk_picks if g.perk_picks > 1 else ''
    lines = ['LEVEL %d! Pick a perk%s.' % (g.level, more), '']
    for i, pid in enumerate(offer):
        pname, what = PERKS[pid][:2]
        have = g.perks.count(pid)
        note = ' (you have %d)' % have if have else ''
        block = wrap_text('%s: %s%s' % (pname, what, note), W - 6)
        lines.append('  %d  %s' % (i + 1, block[0]))
        lines += ['     ' + x for x in block[1:]]
        lines.append('')
    return lines + ['Press 1-%d.' % len(offer)]


BOX_COLORS = {'bronze': 173, 'silver': 250, 'gold': 220}
BOX_ROWS = 28   # the box screen's lines, under render_help's blank top row


def box_lines(opened, cheer=None):
    """The loot-box screen: each box and what was in it. Pure, so tested.
    cheer: a Dungeon AI line to show under the hauls."""
    lines = ['LOOT BOXES!', '']
    tail = (wrap_text(cheer, W - 2) + [''] if cheer else []) + \
        ['Any key to continue.']
    room = BOX_ROWS - len(tail) - 1
    for i, (tier, got) in enumerate(opened):
        block = wrap_text('%s BOX: %s' % (tier.upper(), '; '.join(got)),
                          W - 6)
        block = block[:1] + ['    ' + line for line in block[1:]]
        if len(lines) + len(block) > room:
            lines.append('...and %d more boxes (all in the recap).'
                         % (len(opened) - i))
            break
        lines += block
    return lines + [''] + tail


OPTIONS = [   # (setting key, label, what it does)
    ('fog', 'Fog of war', 'off: show every wall (the layout)'),
    ('difficulty', 'Difficulty', 'monster HP and Dmg x0.75/1/1.25'),
    ('slow_orcs', 'Slow orcs', 'orcs move every other turn'),
    ('regen', 'HP regen', '1 HP every %d turns' % REGEN_TURNS),
    ('narrator', 'Narrator', 'Dungeon AI comments and answers /'),
    ('music', 'Music', 'chiptune soundtrack'),
    ('volume', 'Volume', 'music volume'),
]


def options_lines(settings, cursor, notes=None):
    """The options screen as plain lines, all under W. Pure, so tested.
    notes: {setting key: text} to show instead of the usual description."""
    def show(v):
        return {True: 'on', False: 'off'}.get(v, v)
    lines = ['DEPTHS OF THE DEAD: options            o, q or Esc: back', '']
    for i, (key, label, what) in enumerate(OPTIONS):
        mark = '>' if i == cursor else ' '
        value = settings.get(key, DEFAULT_SETTINGS[key])
        default = '' if value == DEFAULT_SETTINGS[key] else '*'
        lines.append('%s %-11s %-7s %-1s %s'
                     % (mark, label, show(value), default,
                        (notes or {}).get(key, what)))
    lines += [
        '',
        'j/k or up/down: choose.  h/l, left/right, space, Enter: change.',
        '',
        'Settings are saved for future runs. Difficulty and slow orcs',
        'apply to monsters from the next depth on. * = not the default;',
        'a run with a non-default game setting (not narrator or music)',
        'is marked + in the high scores.',
    ]
    return lines


RECAP_WIDTH = W - 2
NEED_RECAP_ROWS = 24   # recap lines shown; + blank, 2 footer lines, margin


def recap_lines(g, cause, date):
    """The run recap as plain text lines (at most RECAP_WIDTH wide), built
    from Game.log. The screen shows it; storage saves it to a file. Pure."""
    def wrap(prefix, parts):
        """Join parts with ', ', breaking lines only between parts."""
        out, line = [], prefix
        for i, part in enumerate(parts):
            part += ',' if i < len(parts) - 1 else ''
            sep = '' if line == prefix or line.isspace() else ' '
            if len(line) + len(sep) + len(part) > RECAP_WIDTH:
                out.append(line)
                line, sep = ' ' * len(prefix), ''
            line += sep + part
        out.append(line)
        return out

    kills = {}
    for e in g.log:
        if e['what'] == 'kill':
            kills[e['kind']] = kills.get(e['kind'], 0) + 1
    order = sorted(kills, key=lambda k: (-kills[k], k))
    kill_parts = ['%d %s' % (kills[k], plural(k, kills[k])) for k in order] \
        or ['nothing. Not one thing.']
    lines = [
        'DEPTHS OF THE DEAD: run recap',
        '%s   %s   seed %d%s' % (
            CLASSES[g.cls]['name'] if g.cls else 'Adventurer', date, g.seed,
            '   (custom settings)' if g.custom else ''),
        '',
        'Result   %s on depth %d' % (cause, g.depth),
        'Score    %d   Level %d   Turns %d   Kills %d'
        % (g.score, g.level, g.turns, g.kills),
    ]
    lines += wrap('Killed   ', kill_parts)
    lines += ['', 'Highlights']
    seen_kinds = set()
    highlights = []
    for e in g.log:
        what, d = e['what'], e['depth']
        if what == 'kill' and e['kind'] not in seen_kinds:
            seen_kinds.add(e['kind'])
            if e['kind'] != 'rat':
                highlights.append('depth %d: first %s kill' % (d, e['kind']))
        elif what == 'vault':
            highlights.append('depth %d: cracked open a vault' % d)
        elif what == 'close_call':
            highlights.append('depth %d: survived on %d HP' % (d, e['hp']))
        elif what == 'amulet':
            highlights.append('depth %d: took Amulet #%d' % (d, e['count']))
        elif what == 'depth' and is_boss_depth(d):
            highlights.append("depth %d: entered a lich's lair" % d)
    lines += ['  ' + h for h in highlights] or ['  none. A quiet, forgettable life.']
    if g.achievements:
        lines += [''] + wrap('Achieved ', [ACHIEVEMENTS[a][0]
                                           for a in g.achievements])
    if g.perks:
        lines += wrap('Perks    ', perk_counts(g))
    if g.relics_found:
        lines += wrap('Relics   ', [RELICS[r][0] for r in g.relics_found])
    loot = [item for e in g.log if e['what'] == 'box' for item in e['got']]
    if loot:
        lines += wrap('Boxes    ', loot)
    return lines


BANNER = [
    r" ____  _____ ____ _____ _   _ ____ ",
    r"|  _ \| ____|  _ \_   _| | | / ___|",
    r"| | | |  _| | |_) || | | |_| \___ \ ",
    r"| |_| | |___|  __/ | | |  _  |___) |",
    r"|____/|_____|_|    |_| |_| |_|____/ ",
    r"",
    r"           ~ o f   t h e ~",
    r"",
    r"     ____  _____    _    ____  ",
    r"    |  _ \| ____|  / \  |  _ \ ",
    r"    | | | |  _|   / _ \ | | | |",
    r"    | |_| | |___ / ___ \| |_| |",
    r"    |____/|_____/_/   \_\____/ ",
]
BANNER_COLORS = [52, 88, 124, 160, 196, 0, 245, 0, 52, 88, 124, 160, 196]

TITLE_MENU = [('n', 'New game'), ('c', 'Continue a saved game'),
              ('h', 'High scores'), ('o', 'Options'), ('q', 'Quit')]

ABILITY_HELP = {
    'bash': 'Shield Bash (a + direction): knock a foe %d tiles back'
            % BASH_DISTANCE,
    'vanish': 'Vanish (a): monsters forget you; unseen for %d turns'
              % VANISH_TURNS,
    'flare': 'Flare (a): light radius %d for a turn, shows shades'
             % FLARE_RADIUS,
}

CLASS_BLURBS = {
    'warrior': ['Tough and hits hard. Starts with a potion.',
                'Bash stuns a foe 1 turn; +2 dmg if it hits a wall.'],
    'rogue': ['Quiet: monsters notice you 2 tiles later.',
              'Double damage on sleeping monsters. 5 daggers.'],
    'scout': ['Sees %d tiles (others %d). Knows depth 1 by heart.'
              % (CLASSES['scout']['fov'], FOV_RADIUS),
              'Flare lights everything nearby for one turn.'],
}


def title_lines():
    """The title screen: banner, then the menu. Pure, so tested."""
    width = max(len(b) for b in BANNER)
    pad = ' ' * ((W - width) // 2)
    lines = [''] + [pad + b for b in BANNER] + ['', '']
    for key, label in TITLE_MENU:
        lines.append(' ' * 24 + '%s  %s' % (key, label))
    lines += ['', ' ' * 14 + 'a terminal roguelike. you will die.']
    return lines


def class_select_lines(cursor):
    """Pick a class: name, stats, ability and two lines about each."""
    lines = ['CHOOSE YOUR CLASS            j/k move, Enter picks, Esc back',
             '']
    for i, key in enumerate(CLASSES):
        c = CLASSES[key]
        mark = '>' if i == cursor else ' '
        lines.append('%s %d  %-8s HP %d   Dmg %d   daggers %d%s'
                     % (mark, i + 1, c['name'], c['hp'], c['dmg'],
                        c['daggers'], '   potion 1' if c['potions'] else ''))
        lines.append('      ' + ABILITY_HELP[c['ability']])
        lines += ['      ' + t for t in CLASS_BLURBS[key]]
        lines.append('')
    return lines


def intro_lines(cls):
    """A short briefing before the first level."""
    c = CLASSES[cls]
    return [
        'YOU ARE A %s.' % c['name'].upper(),
        '',
        'The dead have the run of these halls. Go down. Every 8th depth',
        'a lich guards an Amulet: kill it, take the Amulet, then press',
        'e to escape with your score multiplied, or keep descending',
        'for another. Die with amulets and the multiplier dies too.',
        '',
        'Move with hjkl or the arrow keys (yubn for diagonals). Walk',
        'into a monster to hit it. Monsters only notice you if they can',
        'see you, so doors, corners and patience are your friends.',
        '',
        'Your ability:',
        '  ' + ABILITY_HELP[c['ability']],
        '',
        '? shows all the rules, monsters and items at any time.',
        '',
        'Any key to descend.',
    ]


def slot_lines(summaries, heading):
    """The three save slots: what's in each, or empty/unreadable."""
    lines = [heading, '']
    for n, sm in enumerate(summaries, 1):
        if sm is None:
            text = 'empty'
        elif sm == 'unreadable':
            text = 'unreadable (damaged, or from another version)'
        else:
            text = '%s, depth %s, level %s, score %s, %s' % (
                sm.get('name', '?'), sm.get('depth', 0), sm.get('level', 0),
                sm.get('score', 0), sm.get('date', ''))
        lines.append('  %d  %s' % (n, text[:W - 8]))
    lines += ['', '1, 2 or 3 picks a slot. Esc goes back.']
    return lines


def scores_lines(table, rank=None):
    """The top-10 table as plain lines (the caller colours the new row)."""
    fmt = '  %2s  %5s  %5s  %3s  %1s  %-18s  %s'
    lines = [fmt % ('#', 'Score', 'Depth', 'Lvl', 'C', 'Cause', 'Date')]
    for i, e in enumerate(table):
        line = fmt % (i + 1, e['score'], e['depth'], e['level'],
                      str(e.get('cls') or '-')[:1].upper(),
                      str(e.get('cause', ''))[:18], e.get('date', ''))
        marks = ('*' if e.get('seeded') else '') + \
            ('+' if e.get('custom') else '')
        if marks:
            line += ' ' + marks
        if i == rank:
            line = '>' + line[1:]
        lines.append(line)
    if not table:
        lines.append('  No runs yet. Go and die gloriously.')
    return lines


def status_lines(g):
    """The two status-bar lines (with colour codes). Pure, so widths are
    tested at late-game numbers."""
    bar_len = 12
    filled = max(0, min(bar_len, g.hp * bar_len // g.max_hp))
    bar = '#' * filled + '-' * (bar_len - filled)
    lines = [
        ' Depth %d/%d   HP [%s%s\x1b[0m] %d/%d   Dmg %d%s'
        % (g.depth, next_boss_depth(g.depth), fg(hp_color(g.hp, g.max_hp)),
           bar, g.hp, g.max_hp, g.p_dmg,
           '' if not g.ability else '   a ' + (
               '%sready\x1b[0m' % fg(COL_MSG['good']) if not g.ability_wait()
               else str(g.ability_wait()))),
        ' %sLevel %d   XP %d/%d   Pack %s!%d %s)%d%s\x1b[0m   Score %d   ? help'
        % ((CLASSES[g.cls]['name'][0] + '  ') if g.cls else '',
           g.level, g.xp, g.xp_next, fg(COL_ITEM['potion']), g.potions,
           fg(COL_ITEM['dagger']), g.daggers,
           (' %s-%d' % (fg(COL_ITEM['key']), g.keys) if g.keys else '')
           + (' %s"%d' % (fg(COL_ITEM['amulet']), g.amulets)
              if g.amulets else '')
           + (' %sB%d' % (fg(BOX_COLORS[max(g.boxes, key=TIERS.index)]),
                          len(g.boxes)) if g.boxes else ''),
           g.score),
    ]
    def width(line):
        return len(re.sub(r'\x1b\[[0-9;]*m', '', line))
    if width(lines[1]) >= W:          # a crowded pack: make room
        lines[1] = lines[1][:-len('   ? help')]
    if width(lines[1]) >= W:
        lines[1] = lines[1].replace('Level ', 'Lv ', 1).replace(
            'Score ', 'Sc ', 1)
    return lines


class Terminal:
    """Owns every byte written to / read from the terminal."""

    def __init__(self):
        self.nt = (sys.platform.startswith('win'))
        self.cam_top = None   # the view's top row; kept between frames
        self.cam_level = None  # (game, depth) the view belongs to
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
        if self.cam_level != (id(g), g.depth):   # new level, run or save:
            self.cam_top = None                  # start centred on you
            self.cam_level = (id(g), g.depth)
        top = camera_top(look[1] if look is not None else g.py, self.cam_top)
        self.cam_top = top
        aimed = aim_tiles(g)
        for y in range(top, top + VIEW_H):
            row = []
            for x in range(W):
                ch, col = tile_glyph(g, x, y)
                if (x, y) == look or (
                        (x, y) in g.visible and (x, y) in g.flash):  # reverse
                    row.append('%s\x1b[7m%s\x1b[27m' % (fg(col), ch))
                elif (x, y) in aimed:            # an archer's line of fire
                    row.append('%s\x1b[48;5;52m%s\x1b[49m' % (fg(col), ch))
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

    def read_line(self, header, limit=100):
        """Type a line under `header` lines. Enter returns the text (None if
        blank), Esc returns None."""
        buf = ''
        while True:
            self.render_help(header + [('> ' + buf + '_')[-(W - 3):]])
            k = self.wait_key()
            if k == 'esc':
                return None
            if k in ('\n', '\r'):
                return buf.strip() or None
            if k in ('\x7f', '\x08'):
                buf = buf[:-1]
            elif len(k) == 1 and k.isprintable() and len(buf) < limit:
                buf += k

    def render_title(self):
        out = ['\x1b[H\x1b[2J']
        lines = title_lines()
        for i, line in enumerate(lines):
            b = i - 1                    # banner rows follow one blank line
            col = BANNER_COLORS[b] if 0 <= b < len(BANNER) else COL_MSG['info']
            out.append('%s%s\x1b[0m\n' % (fg(col) if col else '', line))
        sys.stdout.write(''.join(out))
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

    def render_recap(self, lines, footer):
        """footer: a list of short lines shown under the recap."""
        out = ['\x1b[H\x1b[2J\n']
        body = lines[:NEED_RECAP_ROWS]
        if len(lines) > NEED_RECAP_ROWS:
            body[-1] = '  ...and more in the saved file.'
        for i, line in enumerate(body):
            col = COL_HIGHLIGHT if i == 0 else COL_MSG['info']
            out.append(' %s%s\x1b[0m\n' % (fg(col), line))
        out.append('\n')
        for line in footer:
            out.append(' %s\n' % line[:W - 2])
        sys.stdout.write(''.join(out))
        sys.stdout.flush()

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
        for i, line in enumerate(scores_lines(table, rank)):
            if rank is not None and i == rank + 1:
                line = fg(COL_HIGHLIGHT) + line + '\x1b[0m'
            out.append(line + '\n')
        if entry.get('practice'):
            out.append('  A practice run (--depth): not recorded.\n')
        elif rank is None:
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
