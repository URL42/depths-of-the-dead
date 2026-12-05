"""Screens: glyphs, camera, overview, help, status and options fit 64x30."""
from __future__ import annotations

from helpers import _blank_game, _carve_row

from depths.app import NEED_ROWS
from depths.rules import (
    DEFAULT_SETTINGS,
    MAX_DAGGERS,
    MAX_POTIONS,
    VIEW_H,
    Game,
    H,
    W,
)
from depths.screens import (
    COL_HP_CRIT,
    COL_HP_LOW,
    COL_HP_OK,
    OPTIONS,
    camera_top,
    help_pages,
    hp_color,
    options_lines,
    overview_lines,
    status_lines,
    tile_glyph,
)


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


def test_options_screen_fits():
    for cursor in range(len(OPTIONS)):
        st = dict(DEFAULT_SETTINGS, difficulty='normal', fog=False)
        lines = options_lines(st, cursor)
        assert len(lines) + 1 <= NEED_ROWS
        for line in lines:
            assert len(line) + 1 <= W, 'options line too wide: %r' % line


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
    assert len(lines) == VIEW_H and all(len(row) <= W for row in lines)
    assert sum(row.count('@') for row in lines) == 1, 'player not shown once'
    assert lines[g.py // 2][g.px] == '@'
    blank_rows = 0
    for sy, line in enumerate(lines):
        if not any((x, y) in g.seen for x in range(W) for y in (2 * sy, 2 * sy + 1)):
            assert line.strip() == '', 'unexplored rows drawn: %r' % line
            blank_rows += 1
    assert blank_rows, 'test needs some unexplored rows'
    g2 = Game(6, {'fog': False})
    assert sum(row.count('#') for row in overview_lines(g2)) > \
        sum(row.count('#') for row in lines), 'fog off overview shows no walls'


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


def test_door_glyphs():
    from depths.rules import CLOSED, LOCKED, OPEN
    from depths.screens import COL_LOCKED
    g = _blank_game()
    _carve_row(g, 10, 1, 10)
    g.px, g.py = 2, 10
    g.tiles[10][4], g.tiles[10][3] = CLOSED, OPEN
    g.tiles[9][2] = LOCKED
    g.compute_fov()
    assert tile_glyph(g, 4, 10)[0] == '+' and tile_glyph(g, 3, 10)[0] == "'"
    assert tile_glyph(g, 2, 9) == ('+', COL_LOCKED)


def test_aim_tiles_shown():
    from depths.screens import aim_tiles
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    a = g._make_monster('archer', 6, 10)
    a['awake'] = True
    g.monsters.append(a)
    g.compute_fov()
    assert aim_tiles(g) == set()
    g.monsters_turn()
    assert aim_tiles(g) == {(5, 10), (4, 10), (3, 10), (2, 10)}


def test_recap_lines():
    from depths.screens import RECAP_WIDTH, recap_lines
    g = _blank_game()
    assert any('nothing. Not one thing.' in line
               for line in recap_lines(g, 'quit', '2026-12-05'))
    for kind, n in (('rat', 9), ('orc', 6), ('lich', 2), ('vampire', 1),
                    ('wraith', 3), ('archer', 4), ('slime', 5), ('shade', 2)):
        for _ in range(n):
            g.log_event('kill', kind=kind)
    g.kills = 32
    g.log_event('vault')
    g.log_event('close_call', hp=3)
    g.depth = 8
    g.log_event('depth')
    g.log_event('amulet', count=1)
    lines = recap_lines(g, 'killed by an orc', '2026-12-05')
    assert all(len(line) <= RECAP_WIDTH for line in lines), \
        max(lines, key=len)
    text = '\n'.join(lines)
    for want in ('killed by an orc on depth 8', '9 rats', '2 liches',
                 '1 vampire', 'cracked open a vault', 'survived on 3 HP',
                 "entered a lich's lair", 'took Amulet #1',
                 'first vampire kill'):
        assert want in text, want
    assert 'first rat kill' not in text, 'rats are not a highlight'


def test_render_recap_fits_with_long_highlights(capsys):
    from depths.screens import Terminal, recap_lines
    g = _blank_game()
    for d in range(1, 60):
        g.depth = d
        g.log_event('close_call', hp=2)
    lines = recap_lines(g, 'killed by a vampire', '2026-12-05')
    assert len(lines) > 40
    Terminal.render_recap(None, lines, ['Saved to ~/x.txt', 'Any key'])
    out = capsys.readouterr().out
    rows = out.split('\n')
    assert len(rows) <= 30, 'recap screen is %d rows' % len(rows)
    assert 'and more in the saved file' in out


def test_title_class_intro_screens_fit():
    from depths.rules import CLASSES
    from depths.screens import class_select_lines, intro_lines, title_lines
    screens = [title_lines()] + [class_select_lines(i) for i in range(3)]
    screens += [intro_lines(c) for c in CLASSES]
    for lines in screens:
        assert len(lines) + 1 <= NEED_ROWS, len(lines)
        for line in lines:
            assert len(line) + 1 <= W, 'too wide: %r' % line


def test_scores_lines_with_class():
    from depths.screens import scores_lines
    big = {'score': 999999, 'depth': 99, 'level': 30, 'cls': 'warrior',
           'cause': 'escaped, 12 amulets', 'date': '2026-12-05',
           'seeded': True, 'custom': True}
    lines = scores_lines([big, dict(big, cls=None)], rank=0)
    assert all(len(line) <= W - 1 for line in lines), max(lines, key=len)
    assert lines[1].startswith('>') and ' W ' in lines[1] and ' - ' in lines[2]
    assert 'No runs yet' in scores_lines([])[1]


def test_status_with_ability_fits():
    import re

    from depths.rules import Game
    from depths.screens import status_lines
    for cls in ('warrior', 'rogue', 'scout'):
        g = Game(1, cls=cls)
        g.depth, g.hp, g.max_hp, g.p_dmg = 99, 120, 120, 20
        g.level, g.xp, g.xp_next, g.score = 12, 300, 360, 99999
        g.ability_ready = g.turns + 25
        for line in status_lines(g):
            plain = re.sub(r'\x1b\[[0-9;]*m', '', line)
            assert len(plain) <= W, plain


def test_slot_lines_fit():
    from depths.screens import slot_lines
    big = {'name': 'Warrior', 'depth': 99, 'level': 30, 'score': 9999999,
           'date': '2026-12-05 23:59'}
    lines = slot_lines([big, None, 'unreadable'], 'SAVE AND QUIT: pick a slot')
    assert all(len(line) + 1 <= W for line in lines), max(lines, key=len)
    assert 'empty' in lines[3] and 'unreadable' in lines[4]


def test_camera_dead_zone():
    from depths.screens import CAMERA_MARGIN
    top = camera_top(20)                       # first frame: centred
    assert top == 20 - VIEW_H // 2
    for y in range(top + CAMERA_MARGIN, top + VIEW_H - CAMERA_MARGIN):
        assert camera_top(y, top) == top, 'view moved inside the dead zone'
    edge = top + VIEW_H - CAMERA_MARGIN        # one row past the zone
    assert camera_top(edge, top) == top + 1, 'should scroll one row'
    assert camera_top(top + CAMERA_MARGIN - 1, top) == top - 1
    assert camera_top(H - 1, 0) == H - VIEW_H  # clamped at the bottom
    assert camera_top(0, H - VIEW_H) == 0      # and the top
    for y in range(H):                         # focus always on screen
        t = camera_top(y, 5)
        assert t <= y < t + VIEW_H


def test_camera_recentres_on_a_new_level(capsys):
    from depths.rules import Game
    from depths.screens import Terminal
    t = Terminal.__new__(Terminal)       # no tty needed for render()
    t.cam_top, t.cam_level = None, None
    g = Game(3)
    g.py = 30
    Terminal.render(t, g)
    first = t.cam_top
    g.py = first + VIEW_H // 2           # still inside the dead zone
    Terminal.render(t, g)
    assert t.cam_top == first, 'view moved inside the dead zone'
    g.depth += 1                         # a new level: centre on the player
    g.py = 5
    Terminal.render(t, g)
    assert t.cam_top == 0 and t.cam_level == (id(g), g.depth)
    capsys.readouterr()


def test_light_fades_with_distance():
    from depths.screens import COL_WALL_MEM, FLOOR_RAMP, WALL_RAMP, light_level
    g = _blank_game()
    _carve_row(g, 10, 1, 30)
    g.px, g.py = 2, 10
    g.compute_fov()
    levels = [light_level(g, x, 10) for x in range(2, 11)]
    assert levels == sorted(levels) and levels[0] == 0 and levels[-1] == 3
    assert tile_glyph(g, 3, 10)[1] == FLOOR_RAMP[0], 'next to you: brightest'
    assert tile_glyph(g, 3, 9)[1] == WALL_RAMP[0]
    assert tile_glyph(g, 10, 10)[1] == FLOOR_RAMP[3], 'edge of the light'
    g.px = 20                                 # walk away: it's remembered
    g.compute_fov()
    assert tile_glyph(g, 3, 9)[1] == COL_WALL_MEM


def test_map_scroll_drawing():
    from depths.rules import DETECT_TURNS, Game
    from depths.screens import COL_MON_ASLEEP, COL_WALL_MEM, overview_lines
    g = Game(5)
    far = next(m for m in g.monsters
               if (m['x'], m['y']) not in g.visible and not m['hidden'])
    floor = next((x, y) for y in range(len(g.tiles))
                 for x in range(len(g.tiles[0]))
                 if g.tiles[y][x] == '.' and (x, y) not in g.seen
                 and g.item_at(x, y) is None and g.monster_at(x, y) is None)
    loot = next(it for it in g.items if (it['x'], it['y']) not in g.visible)
    wall = next((x, y) for y in range(len(g.tiles))
                for x in range(len(g.tiles[0]))
                if g.tiles[y][x] == '#' and (x, y) not in g.seen
                and any(g.tiles[y + dy][x + dx] == '.'
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                        if 0 <= y + dy < len(g.tiles)
                        and 0 <= x + dx < len(g.tiles[0])))
    assert tile_glyph(g, *wall)[0] == ' ' and tile_glyph(g, *floor)[0] == ' '
    g._reveal_layout(detect=True)
    assert tile_glyph(g, *wall) == ('#', COL_WALL_MEM), 'walls not mapped'
    assert tile_glyph(g, *floor)[0] == ' ', 'floor dots should mean visited'
    assert tile_glyph(g, loot['x'], loot['y'])[0] != ' ', 'loot not shown'
    assert tile_glyph(g, far['x'], far['y']) == (far['glyph'], COL_MON_ASLEEP)
    assert any(far['glyph'] in row for row in overview_lines(g))
    g.turns += DETECT_TURNS + 1          # detection wears off
    assert tile_glyph(g, far['x'], far['y'])[0] != far['glyph']


def test_lit_walls_stand_out():
    from depths.screens import COL_WALL_MEM, WALL_RAMP
    # the light should clearly lift walls (256-colour greys: 232 black .. 255)
    assert all(c - COL_WALL_MEM >= 6 for c in WALL_RAMP), 'lit walls too dim'
    assert WALL_RAMP == sorted(WALL_RAMP, reverse=True)
