"""Rules: generation, movement, combat, monsters, items, settings."""
from __future__ import annotations

from helpers import _blank_game, _carve_row

from depths.rules import (
    AMULET_BONUS,
    AREA_SCALE,
    BOSS_EVERY,
    DEFAULT_SETTINGS,
    LOSE_TRACK_TURNS,
    MAX_POTIONS,
    REGEN_TURNS,
    SPLIT_MIN_HP,
    Game,
    H,
    W,
    kinds_at,
    monster_stats,
    next_boss_depth,
    valid_setting,
)
from depths.screens import tile_glyph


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
    gained = g.level - lvl0
    assert g.max_hp == hp_l + 2 * gained and g.p_dmg == dmg_l, \
        'a level-up is +2 max HP; Dmg comes from perks now'
    assert g.perk_picks == gained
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
    assert g.hp == hp0 and a['aim'], 'archer should aim before shooting'
    g.monsters_turn()                     # you stayed on the line
    assert g.hp == hp0 - a['dmg'] and a['x'] == 6, 'archer did not shoot'
    assert g.killer == 'archer'
    g.monsters_turn()                     # aims again
    g.tiles[10][4] = '#'                  # a wall appears in the way
    g.hp = hp0
    g.monsters_turn()
    assert g.hp == hp0, 'archer shot through a wall'


def test_archer_shot_can_be_dodged():
    from depths.rules import CLOSED
    g = _blank_game()
    for y in (9, 10, 11):
        _carve_row(g, y, 1, 20)
    g.px, g.py = 2, 10
    a = g._make_monster('archer', 6, 10)
    a['awake'] = True
    g.monsters.append(a)
    g.monsters_turn()                     # aims along row 10
    assert (2, 10) in a['aim'] and (2, 9) not in a['aim']
    g.py = 9                              # step off the line
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 and g.msgs[-1][0] == 'An arrow whistles past.'
    assert a['aim'] is None, 'fired arrow should clear the aim'
    # a door closed in between also stops the shot
    g.py = 10
    g.monsters_turn()                     # aims again
    g.tiles[10][4] = CLOSED
    g.monsters_turn()
    assert g.hp == hp0, 'arrow went through a closed door'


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
    assert near['hp'] == near['max_hp'] - g.dagger_dmg(), 'dagger missed'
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


def test_describe_matches_map_scroll():
    """Look mode says what a map scroll drew, not 'Unexplored.'"""
    from depths.rules import DETECT_TURNS
    g = _blank_game()
    _carve_row(g, 10, 1, 40)
    g.px, g.py = 2, 10
    g.monsters.append(g._make_monster('orc', 35, 10))
    g.items.append({'kind': 'charm', 'x': 37, 'y': 10})
    g.compute_fov()
    assert g.describe(36, 9) == 'Unexplored.'
    g._reveal_layout(detect=True)
    assert g.describe(36, 9) == 'A wall (remembered).'
    assert g.describe(36, 10) == 'Unexplored.', 'floor stays unexplored'
    assert g.describe(35, 10) == 'An orc (the map scroll).'
    assert g.describe(37, 10).endswith('(the map scroll).')
    g.turns += DETECT_TURNS + 1
    assert g.describe(35, 10) == 'Unexplored.', 'detection wore off'


def test_drink_on_bound_amulet_no_repeat_warning():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.monsters.append(g._make_monster('lich', 10, 10))
    g.items.append({'kind': 'amulet', 'x': 2, 'y': 10})
    g.potions, g.hp = 1, 5
    g.msgs = []
    assert g.drink()
    assert not any('bound' in t for t, _ in g.msgs)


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
    assert g.describe(5, 10) == 'A dagger: t throws it for %d damage (on the stairs).' % g.dagger_dmg()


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
    from depths.rules import DETECT_TURNS
    g = Game(5)
    g.items = [{'kind': 'scroll', 'x': g.px, 'y': g.py},
               {'kind': 'charm', 'x': 1, 'y': 1}]
    seen_before = set(g.seen)
    sx, sy = g.stairs
    g.check_pickup()
    assert (sx, sy) in g.mapped, 'scroll did not map the stairs'
    assert g.seen == seen_before, 'scroll marked floor as visited'
    assert (1, 1) in g.known_items, 'scroll did not show the loot'
    assert g.detect_until == g.turns + DETECT_TURNS
    deep_rock = [(x, y) for y in range(1, len(g.tiles) - 1)
                 for x in range(1, len(g.tiles[0]) - 1)
                 if all(g.tiles[y + dy][x + dx] == '#'
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1))]
    assert deep_rock and not any(t in g.mapped for t in deep_rock), \
        'scroll mapped solid rock'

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


def test_same_seed_same_map():
    assert Game(42).tiles == Game(42).tiles, 'seed not deterministic'
    assert Game(42).tiles != Game(43).tiles, 'seeds give the same map'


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


# ---- doors, keys and vaults ---------------------------------------------

def test_doors_block_sight_and_open():
    from depths.rules import CLOSED, OPEN
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.tiles[10][5] = CLOSED
    g.compute_fov()
    assert (5, 10) in g.visible, 'the door itself should be visible'
    assert (6, 10) not in g.visible, 'saw through a closed door'
    g.px = 4
    assert g.try_move(1, 0) is True, 'opening a door should use the turn'
    assert g.tiles[10][5] == OPEN and (g.px, g.py) == (4, 10)
    g.compute_fov()
    assert (6, 10) in g.visible, 'open door still blocks sight'


def test_close_door():
    from depths.rules import CLOSED, OPEN
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 4, 10
    g.tiles[10][5] = OPEN
    rat = g._make_monster('rat', 5, 10)
    g.monsters.append(rat)
    assert g.close_door(1, 0) is False, 'closed a door on a monster'
    g.monsters = []
    assert g.close_door(1, 0) is True and g.tiles[10][5] == CLOSED
    assert g.close_door(1, 0) is False, 'closed an already closed door'
    assert g.close_door(-1, 0) is False, 'closed a floor tile'


def test_monsters_and_doors():
    from depths.rules import CLOSED, OPEN
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.tiles[10][5] = CLOSED
    rat = g._make_monster('rat', 6, 10)
    rat['awake'], rat['tx'], rat['ty'] = True, 2, 10
    g.monsters.append(rat)
    for _ in range(3):
        g.monsters_turn()
    assert g.tiles[10][5] == CLOSED and rat['x'] == 6, 'a rat opened a door'
    g.monsters = []
    orc = g._make_monster('orc', 6, 10)
    orc['awake'], orc['tx'], orc['ty'] = True, 2, 10
    orc['tick'] = True          # a slow orc: this turn is a moving turn
    g.monsters.append(orc)
    g.monsters_turn()
    assert g.tiles[10][5] == OPEN and orc['x'] == 5, \
        'monster should barge through: open the door and step into it'
    g.px, g.py = 4, 10
    assert g.close_door(1, 0) is False, 'closed a door on a monster'


def test_door_cannot_hold_a_monster_off():
    # the exploit the review found: close, it opens, close again, forever
    from depths.rules import CLOSED
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 4, 10
    g.tiles[10][5] = CLOSED
    w = g._make_monster('wraith', 6, 10)
    w['awake'], w['tx'], w['ty'], w['fast'] = True, 4, 10, 0.0
    g.monsters.append(w)
    hp0 = g.hp
    for _ in range(6):
        g.close_door(1, 0)
        g.monsters_turn()
    assert g.hp < hp0, 'held a wraith off with a door'


def _vault_levels(seeds=range(1, 401)):
    # One depth per seed: levels from the same seed share a random sequence,
    # so they'd roll alike and skew the vault rate.
    depths = (2, 3, 4, 5, 6, 7, 9, 10)
    for seed in seeds:
        depth = depths[seed % len(depths)]
        g = Game(seed)
        g.depth = depth
        g._gen_level()
        yield seed, depth, g


def test_vaults():
    from depths.rules import LOCKED, MONSTER_TYPES, monster_stats
    with_vault = 0
    total = 0
    for seed, depth, g in _vault_levels():
        total += 1
        keys = [it for it in g.items if it['kind'] == 'key']
        assert len(keys) == len(g.locked_areas), \
            'seed %d: %d keys for %d locked areas' % (seed, len(keys),
                                                      len(g.locked_areas))
        if not g.vault:
            continue
        with_vault += 1
        xs = [x for x, _ in g.vault]
        ys = [y for _, y in g.vault]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        ring = [(x, y) for y in range(y0 - 1, y1 + 2) for x in range(x0 - 1, x1 + 2)
                if (x, y) not in g.vault]
        gaps = [q for q in ring if g.tiles[q[1]][q[0]] != '#']
        assert len(gaps) == 1 and g.tiles[gaps[0][1]][gaps[0][0]] == LOCKED, \
            'seed %d depth %d: vault entrances %s' % (seed, depth, gaps)
        # every key is reachable without passing any locked door
        reach = g.flood_reachable(through_locked=False)
        assert all((k['x'], k['y']) in reach for k in keys)
        assert not any(q in reach for q in g.vault), 'vault open without key'
        loot = [it for it in g.items if (it['x'], it['y']) in g.vault]
        assert 3 <= len(loot) <= 4
        assert any(it['kind'] in ('whetstone', 'charm') for it in loot)
        guards = [m for m in g.monsters if (m['x'], m['y']) in g.vault]
        assert 2 <= len(guards) <= 3 and all(not m['awake'] for m in guards)
        for m in guards:
            assert m['max_hp'] > monster_stats(m['kind'], depth)[0], \
                'guardian not tougher than usual'
        assert all(MONSTER_TYPES[m['kind']].get('boss') is None for m in guards)
    assert 0.28 < with_vault / total < 0.42, \
        'vault rate %d/%d' % (with_vault, total)
    for seed in range(1, 21):           # never on depth 1 or a boss depth
        for depth in (1, 8, 16):
            g = Game(seed)
            g.depth = depth
            g._gen_level()
            assert not g.vault, 'vault on depth %d' % depth


def test_unlock_wakes_guardians_and_key_rules():
    from depths.rules import LOCKED, OPEN
    g = next(g for _, _, g in _vault_levels() if g.vault)
    door = next(d for d, i in g.lock_doors if g.locked_areas[i] & g.vault)
    assert g._unlock(*door) is False and g.tiles[door[1]][door[0]] == LOCKED
    g.visible.add(door)
    g.seen.add(door)
    g.keys = 0
    assert 'Find a key' in g.describe(*door)
    key = next(it for it in g.items if it['kind'] == 'key')
    g.px, g.py = key['x'], key['y']
    g.check_pickup()
    assert g.keys == 1 and key not in g.items, 'key not picked up'
    assert g._unlock(*door) is True and g.tiles[door[1]][door[0]] == OPEN
    assert g.keys == 0
    guards = [m for m in g.monsters if (m['x'], m['y']) in g.vault]
    assert guards and all(m['awake'] for m in guards), 'guardians slept on'
    g.keys = 1                           # an unused key doesn't carry over
    g.depth += 1
    g._gen_level()
    assert g.keys == 0 and g.msgs[-1][0] == 'Your unused key crumbles to dust.'


def test_doors_are_placed_in_one_wide_gaps():
    from depths.rules import CLOSED, OPEN
    doors = 0
    for seed in range(1, 21):
        g = Game(seed)
        for y in range(len(g.tiles)):
            for x in range(len(g.tiles[0])):
                if g.tiles[y][x] in (CLOSED, OPEN):
                    doors += 1
                    ew = g.tiles[y][x - 1] == '#' and g.tiles[y][x + 1] == '#'
                    ns = g.tiles[y - 1][x] == '#' and g.tiles[y + 1][x] == '#'
                    assert ew or ns, 'door without walls on opposite sides'
    assert 100 < doors < 600, 'door count over 20 levels: %d' % doors


# ---- event log -------------------------------------------------------------

def _game_log(g):
    """The log without the achievements it triggers (tested separately)."""
    return [e for e in g.log if e['what'] != 'achievement']


def test_event_log():
    from depths.rules import plural
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    r = g._make_monster('rat', 3, 10)
    r['hp'] = 1
    g.monsters.append(r)
    g.try_move(1, 0)
    assert [e['what'] for e in _game_log(g)] == ['kill'] and g.log[0]['kind'] == 'rat'
    g.hp = g.max_hp // 5               # a close call...
    g.end_turn()
    g.end_turn()
    assert [e['what'] for e in g.log].count('close_call') == 1, 'logged twice'
    g.hp = g.max_hp                    # ...healed, then another one
    g.end_turn()
    g.hp = 1
    g.end_turn()
    assert [e['what'] for e in g.log].count('close_call') == 2, 'did not re-arm'
    assert plural('rat', 1) == 'rat' and plural('lich', 2) == 'liches'
    assert plural('orc', 3) == 'orcs'


def test_log_hooks_fire_from_real_actions():
    from depths.rules import BOSS_EVERY
    g = Game(3)
    g.gain_xp(g.xp_next)
    assert _game_log(g)[-1]['what'] == 'level'
    sx, sy = g.stairs
    g.monsters = []
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if g.tiles[sy + dy][sx + dx] == '.':
            break
    g.px, g.py = sx + dx, sy + dy
    g.try_move(-dx, -dy)
    assert _game_log(g)[-1]['what'] == 'depth' and _game_log(g)[-1]['depth'] == 2
    g = next(g for _, _, g in _vault_levels() if g.vault)
    door = next(d for d, i in g.lock_doors if g.locked_areas[i] & g.vault)
    g.keys = 1
    g._unlock(*door)
    assert _game_log(g)[-1]['what'] == 'vault'
    g = Game(4)
    g.depth = BOSS_EVERY
    g._gen_level()
    g.monsters = []
    a = next(it for it in g.items if it['kind'] == 'amulet')
    g.px, g.py = a['x'], a['y']
    g.check_pickup()
    assert _game_log(g)[-1] == dict(turn=g.turns, depth=BOSS_EVERY, what='amulet',
                             count=1)


def test_archer_aiming_then_adjacent_melees():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    a = g._make_monster('archer', 6, 10)
    a['awake'] = True
    g.monsters.append(a)
    g.monsters_turn()                     # aims
    assert a['aim']
    g.px = 5                              # you close in
    hp0 = g.hp
    g.monsters_turn()
    assert g.hp == hp0 - a['dmg'] and a['aim'] is None
    assert g.msgs[-1][0].startswith('The archer hits'), 'should melee'


# ---- classes and abilities -------------------------------------------------

def _class_game(cls):
    g = Game(1, cls=cls)
    g.tiles = [['#'] * len(g.tiles[0]) for _ in g.tiles]
    g.monsters, g.items, g.msgs = [], [], []
    for y in range(8, 13):
        _carve_row(g, y, 1, 20)
    g.px, g.py = 5, 10
    g.compute_fov()
    return g


def test_class_stats():
    from depths.rules import CLASSES
    for key, c in CLASSES.items():
        g = Game(1, cls=key)
        assert (g.max_hp, g.hp, g.p_dmg, g.daggers, g.potions) == \
            (c['hp'], c['hp'], c['dmg'], c['daggers'], c['potions'])
        assert g.ability == c['ability'] and g.ability_wait() == 0
    plain = Game(1)
    assert plain.ability is None and plain.use_ability() is False


def test_rogue_backstab_and_quiet():
    g = _class_game('rogue')
    m = g._make_monster('orc', 6, 10)
    m['hp'] = 100
    g.monsters.append(m)
    g.try_move(1, 0)                       # asleep: double damage
    assert m['hp'] == 100 - 2 * g.p_dmg and 'backstab' in g.msgs[-1][0]
    g.try_move(1, 0)                       # now awake: normal damage
    assert m['hp'] == 100 - 3 * g.p_dmg
    # quiet: an orc (wake 6) 5 tiles away notices a warrior, not a rogue
    for cls, woke in (('warrior', True), ('rogue', False)):
        g = _class_game(cls)
        o = g._make_monster('orc', 10, 10)
        g.monsters.append(o)
        g.monsters_turn()
        assert o['awake'] is woke, cls


def test_scout_sight_and_first_level():
    g = Game(2, cls='scout')
    plain = Game(2)
    assert len(g.visible) > len(plain.visible), 'scout should see farther'
    assert g.stairs in g.mapped, 'scout should know depth 1'
    assert plain.stairs not in plain.mapped
    floor = [(x, y) for y in range(len(g.tiles)) for x in range(len(g.tiles[0]))
             if g.tiles[y][x] == '.']
    assert len([q for q in floor if q in g.seen]) < len(floor) // 4, \
        "knowing the layout shouldn't mark floor as visited"


def test_warrior_bash():
    g = _class_game('warrior')
    m = g._make_monster('orc', 6, 10)
    m['hp'] = 50
    g.monsters.append(m)
    assert g.use_ability(1, 0) is True
    assert (m['x'], m['y']) == (8, 10) and m['stun'] == 1 and m['hp'] == 50
    assert g.ability_wait() == 8, 'bash should go on cooldown'
    assert g.use_ability(1, 0) is False, 'used bash on cooldown'
    hp0 = g.hp
    g.monsters_turn()                      # stunned: loses its turn
    assert (m['x'], m['y']) == (8, 10) and g.hp == hp0
    # into a wall: shoved 1, slams, +2 damage
    g = _class_game('warrior')
    w = g._make_monster('orc', 19, 10)
    w['hp'] = 50
    g.monsters.append(w)
    g.px = 18
    g.use_ability(1, 0)
    assert (w['x'], w['y']) == (20, 10) and w['hp'] == 48, (w['x'], w['hp'])
    g = _class_game('warrior')
    assert g.use_ability(1, 0) is False, 'bashed thin air'
    assert g.ability_wait() == 0, 'a failed bash should not cost the cooldown'


def test_rogue_vanish():
    g = _class_game('rogue')
    o = g._make_monster('orc', 9, 10)
    o['awake'], o['tx'], o['ty'], o['slow'] = True, 5, 10, False
    g.monsters.append(o)
    assert g.use_ability() is True and g.ability_wait() == 20
    assert not o['awake'], 'vanish should make monsters lose interest'
    for _ in range(4):
        g.end_turn()
        assert not o['awake'], 'noticed you while vanished'
    g.end_turn()
    assert o['awake'], 'vanish never wore off'


def test_vanish_next_to_a_monster():
    g = _class_game('rogue')
    o = g._make_monster('orc', 6, 10)
    o['awake'], o['tx'], o['ty'] = True, 5, 10
    g.monsters.append(o)
    hp0 = g.hp
    g.use_ability()
    for _ in range(4):
        g.end_turn()
    assert g.hp == hp0, 'hit while vanished'


def test_bash_stops_at_monsters_and_through_open_doors():
    from depths.rules import OPEN
    g = _class_game('warrior')
    a = g._make_monster('orc', 6, 10)
    b = g._make_monster('orc', 8, 10)
    a['hp'] = b['hp'] = 50
    g.monsters += [a, b]
    g.use_ability(1, 0)
    assert (a['x'], b['x']) == (7, 8) and a['hp'] == 50, 'pushed into a monster'
    g = _class_game('warrior')
    g.tiles[10][7] = OPEN
    m = g._make_monster('orc', 6, 10)
    g.monsters.append(m)
    g.use_ability(1, 0)
    assert m['x'] == 8, 'open doors should not stop a bash'


def test_stun_stops_a_fast_monster():
    g = _class_game('warrior')
    w = g._make_monster('wraith', 6, 10)
    w['fast'], w['hp'] = 1.0, 50
    g.monsters.append(w)
    g.use_ability(1, 0)
    x0, hp0 = w['x'], g.hp
    g.monsters_turn()
    assert w['x'] == x0 and g.hp == hp0, 'a stunned fast monster acted'


def test_scout_flare():
    g = _class_game('scout')
    s = g._make_monster('shade', 13, 10)    # hidden, 8 away
    g.monsters.append(s)
    g.compute_fov()
    assert not g.can_see_monster(s)
    assert g.use_ability() is True
    g.end_turn()
    assert g.can_see_monster(s), 'flare should show shades'
    assert any(abs(x - g.px) > 10 for x, _ in g.visible), 'flare radius'
    g.end_turn()
    assert not g.can_see_monster(s) and g.ability_wait() > 0


# ---- saves -----------------------------------------------------------------

def test_save_round_trip_is_exact():
    import json

    from depths.rules import game_from_dict, game_to_dict
    g = Game(5, cls='rogue')
    for _ in range(40):
        g.end_turn()
    g.log_event('vault')
    data = json.loads(json.dumps(game_to_dict(g)))   # through real JSON
    g2 = game_from_dict(data)
    def strip(game):
        return {k: v for k, v in game.__dict__.items() if k != 'rng'}

    assert strip(g2) == strip(g), 'state changed in the round trip'
    assert type(g2.seen) is set and type(g2.spawn) is tuple
    # the loaded game continues exactly like the original
    for game in (g, g2):
        for _ in range(25):
            game.end_turn()
    assert strip(g2) == strip(g), 'loaded game diverged'


def test_bad_saves_are_rejected():
    import pytest

    from depths.rules import game_from_dict, game_to_dict
    good = game_to_dict(Game(1))
    partial = dict(good, game={k: v for k, v in good['game'].items()
                               if k != 'monsters'})
    for bad in (None, {}, dict(good, version=999), {'version': 1, 'game': 3},
                partial):
        with pytest.raises(ValueError):
            game_from_dict(bad)


# ---- doors seal rooms; locked side rooms --------------------------------

def test_doored_rooms_are_sealed():
    # Every door belongs to at least one room whose every way in is a door,
    # so no door can simply be walked around.
    from depths.rules import CLOSED, LOCKED, OPEN
    doors = (CLOSED, OPEN, LOCKED)
    sealed_total = 0
    for seed, depth, g in _vault_levels(range(1, 121)):
        rows, cols = len(g.tiles), len(g.tiles[0])
        sealed_rings = []
        for x, y, w, h in g.rooms:
            ring = {(xx, yy) for yy in range(y - 1, y + h + 1)
                    for xx in range(x - 1, x + w + 1)
                    if not (x <= xx < x + w and y <= yy < y + h)
                    and 0 <= xx < cols and 0 <= yy < rows}
            ways_in = [q for q in ring if g.tiles[q[1]][q[0]] != '#']
            if ways_in and all(g.tiles[q[1]][q[0]] in doors for q in ways_in):
                sealed_rings.append(ring)
        sealed_total += len(sealed_rings)
        vault_door = {d for d, i in g.lock_doors if g.locked_areas[i] & g.vault}
        for yy in range(rows):
            for xx in range(cols):
                if g.tiles[yy][xx] in doors and (xx, yy) not in vault_door:
                    assert any((xx, yy) in ring for ring in sealed_rings), \
                        'seed %d: door at %s can be walked around' % (seed, (xx, yy))
    assert sealed_total > 100, 'too few sealed rooms: %d' % sealed_total


def test_locked_rooms_never_cut_off_the_level():
    from depths.rules import LOCKED
    seen_locked_room = 0
    for seed, depth, g in _vault_levels(range(1, 201)):
        reach = g.flood_reachable(through_locked=False)
        behind = set().union(*g.locked_areas)
        outside = {(x, y) for y in range(len(g.tiles))
                   for x in range(len(g.tiles[0]))
                   if g.tiles[y][x] not in ('#', LOCKED) and (x, y) not in behind}
        assert outside <= reach, 'seed %d: a lock cut part of the level off' % seed
        assert g.stairs in reach
        keys = [(k['x'], k['y']) for k in g.items if k['kind'] == 'key']
        assert len(keys) == len(g.locked_areas) and set(keys) <= reach
        for i, area in enumerate(g.locked_areas):
            doors = [d for d, a in g.lock_doors if a == i]
            assert doors and all(g.tiles[y][x] == LOCKED for x, y in doors)
            assert not (area & reach), 'seed %d: locked area reachable' % seed
            if not (area & g.vault):
                seen_locked_room += 1
                loot = [it for it in g.items if (it['x'], it['y']) in area]
                assert 1 <= len(loot) <= 2
                assert not any((m['x'], m['y']) in area for m in g.monsters), \
                    'random monster spawned inside a locked room'
                x0 = min(x for x, _ in area)
                y0 = min(y for _, y in area)
                assert (x0, y0) != g.rooms[0][:2], 'spawn room locked'
    assert seen_locked_room > 50


def test_one_key_unlocks_every_door_of_a_room():
    from depths.rules import CLOSED, LOCKED, OPEN
    g = next(g for _, _, g in _vault_levels(range(1, 400))
             if any(sum(1 for _, a in g.lock_doors if a == i) >= 2
                    and not (area & g.vault)
                    for i, area in enumerate(g.locked_areas)))
    i = next(i for i, area in enumerate(g.locked_areas)
             if not (area & g.vault)
             and sum(1 for _, a in g.lock_doors if a == i) >= 2)
    doors = [d for d, a in g.lock_doors if a == i]
    g.keys = 1
    assert g._unlock(*doors[0]) is True and g.keys == 0
    assert g.tiles[doors[0][1]][doors[0][0]] == OPEN
    assert all(g.tiles[y][x] == CLOSED for x, y in doors[1:]), \
        'other doors of the room stayed locked'
    assert not any(a == i for _, a in g.lock_doors)
    other = [d for d, a in g.lock_doors]
    assert all(g.tiles[y][x] == LOCKED for x, y in other), 'unlocked too much'
    assert any('clicks open' in t for t, _ in g.msgs)


def test_locks_survive_a_save():
    import json

    from depths.rules import game_from_dict, game_to_dict
    g = next(g for _, _, g in _vault_levels(range(1, 100)) if g.lock_doors)
    g2 = game_from_dict(json.loads(json.dumps(game_to_dict(g))))
    assert g2.lock_doors == g.lock_doors and g2.locked_areas == g.locked_areas


def test_key_texts_are_not_just_for_vaults():
    g = _blank_game()
    _carve_row(g, 10, 1, 10)
    g.px, g.py = 2, 10
    g.items.append({'kind': 'key', 'x': 4, 'y': 10})
    g.compute_fov()
    assert g.describe(4, 10) == 'A key: opens a locked door on this level.'
    g.try_move(1, 0)
    g.try_move(1, 0)
    assert g.keys == 1 and 'locked door' in g.msgs[-1][0]
    assert not any('vault' in text for text, _ in g.msgs)


def test_light_does_not_squeeze_past_corners():
    g = _blank_game()
    _carve_row(g, 10, 1, 5)          # a room's edge...
    _carve_row(g, 9, 6, 11)          # ...and another that only touches it
    g.px, g.py = 2, 10               # diagonally at (5,10)/(6,9)
    g.compute_fov()
    assert not any(g.tiles[y][x] == '.' and x >= 7 and y <= 9
                   for x, y in g.visible), 'light leaked past the corner'
    g.px = 5                         # standing at the gap: the diagonal
    g.compute_fov()                  # neighbour is always visible
    assert (6, 9) in g.visible
    # and monsters can't see you through such a gap either
    m = g._make_monster('orc', 9, 9)
    g.px = 2
    assert not g._sees_player(m, 10)


def test_new_narrator_events_are_logged():
    g = _blank_game()
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.items += [{'kind': 'whetstone', 'x': 3, 'y': 10},
                {'kind': 'charm', 'x': 4, 'y': 10}]
    g.try_move(1, 0)
    g.try_move(1, 0)
    picks = [e['kind'] for e in g.log if e['what'] == 'pickup']
    assert picks == ['whetstone', 'charm']
    big = g._make_monster('orc', 5, 10)
    big['dmg'] = g.max_hp // 3 + 1
    big['awake'], big['tx'], big['ty'] = True, g.px, g.py
    g.monsters.append(big)
    g.monsters_turn()
    assert g.log[-1]['what'] == 'big_hit' and g.log[-1]['kind'] == 'orc'
    small = g._make_monster('rat', 3, 10)
    small['awake'], small['tx'], small['ty'] = True, g.px, g.py
    g.monsters = [small]
    n = len(g.log)
    g.monsters_turn()
    assert not any(e['what'] == 'big_hit' for e in g.log[n:]), 'rat bite is big?'


def test_unlock_of_a_side_room_is_logged():
    g = next(g for _, _, g in _vault_levels(range(1, 200))
             if any(not (a & g.vault) for a in g.locked_areas))
    i = next(i for i, a in enumerate(g.locked_areas) if not (a & g.vault))
    door = next(d for d, a in g.lock_doors if a == i)
    g.keys = 1
    g._unlock(*door)
    assert _game_log(g)[-1]['what'] == 'unlock'


def test_dagger_does_60_percent():
    g = _blank_game()
    for dmg, want in ((1, 1), (4, 2), (5, 3), (10, 6)):
        g.p_dmg = dmg
        assert g.dagger_dmg() == want
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    g.p_dmg = 5
    m = g._make_monster('orc', 5, 10)
    m['hp'] = m['max_hp'] = 50
    m['awake'] = True
    g.monsters.append(m)
    assert g.throw(1, 0)
    assert m['hp'] == 47
    g.backstab = True                    # backstab doubles the dagger's 3
    m['awake'] = False
    g.daggers = 1
    assert g.throw(1, 0)
    assert m['hp'] == 41


def test_at_most_one_map_scroll_per_level():
    from depths.rules import Game
    for seed in range(1, 80):
        g = Game(seed)
        for depth in (1, 3, 6):
            g.depth = depth
            g._gen_level()
            n = sum(1 for it in g.items if it['kind'] == 'scroll')
            assert n <= 1, (seed, depth, n)


def test_start_deeper_is_a_practice_run():
    g = Game(7, cls='warrior', depth=12)
    assert g.depth == 12 and g.practice
    fresh = Game(7, cls='warrior')
    assert g.level == 1 + 15 and fresh.level == 1     # round(1.4 * 11)
    assert len(g.perks) == 15 and g.perk_picks == 0 and not g.perk_offer
    tough = g.perks.count('tough')
    assert g.max_hp == fresh.max_hp + 2 * 15 + 6 * tough and g.hp == g.max_hp
    assert g.xp == 0
    assert any(t == '>' for row in g.tiles for t in row)
    boss = Game(7, depth=BOSS_EVERY)
    assert any(m['kind'] == 'lich' for m in boss.monsters)
    assert not Game(7).practice
    from depths.rules import game_from_dict, game_to_dict
    assert game_from_dict(game_to_dict(g)).practice
