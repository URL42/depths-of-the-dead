"""Achievements, loot boxes and relics (depths/progress.py)."""
import re

from depths import progress
from depths.app import narrate_events
from depths.progress import ACHIEVEMENTS, RELICS, award, open_boxes
from depths.rules import Game, W, game_from_dict, game_to_dict
from depths.screens import box_lines, help_pages, recap_lines, status_lines
from tests.helpers import _blank_game, _carve_row


def _arena():
    g = _blank_game()
    _carve_row(g, 10, 1, 40)
    g.px, g.py = 2, 10
    g.compute_fov()
    return g


def _monster(g, kind, x, awake=True, hp=None):
    m = g._make_monster(kind, x, 10)
    m['awake'] = awake
    if hp is not None:
        m['hp'] = hp
    g.monsters.append(m)
    return m


def test_table_is_well_formed():
    for aid, (name, tier, what) in ACHIEVEMENTS.items():
        assert tier in progress.TIERS and name and what
    assert len(RELICS) == 6


def test_award_once_gives_a_box_and_a_message():
    g = _arena()
    assert award(g, 'lockpicker')
    assert not award(g, 'lockpicker'), 'awarded twice'
    assert g.boxes == ['bronze']
    assert any('ACHIEVEMENT: Lockpicker' in t for t, _ in g.msgs)
    assert [e['what'] for e in g.log] == ['achievement']


def test_kill_achievements():
    g = _arena()
    _monster(g, 'rat', 3, hp=1)
    g.try_move(1, 0)
    assert 'first_blood' in g.achievements
    _monster(g, 'orc', 6, hp=1)
    g.daggers = 1
    g.throw(1, 0)
    assert 'pincushion' in g.achievements
    m = _monster(g, 'vampire', 3, hp=1)
    g.daggers = 1
    g.throw(1, 0)
    assert 'stake' in g.achievements and m not in g.monsters


def test_assassin_needs_a_sleeping_foe_in_one_blow():
    g = _arena()
    g.p_dmg = 99
    _monster(g, 'orc', 3, awake=False)
    g.try_move(1, 0)
    assert 'assassin' in g.achievements
    g = _arena()
    g.p_dmg = 99
    _monster(g, 'orc', 3, awake=True)
    g.try_move(1, 0)
    assert 'assassin' not in g.achievements


def test_home_run_and_vault_raider():
    g = _arena()
    g.cls, g.ability = 'warrior', 'bash'
    g.tiles[10][4] = '#'                     # a wall right behind the orc
    _monster(g, 'orc', 3, hp=1)
    assert g.use_ability(1, 0)
    assert 'home_run' in g.achievements
    g = _arena()
    a, b = _monster(g, 'orc', 3, hp=1), _monster(g, 'orc', 30)
    a['guardian'] = b['guardian'] = True
    g.try_move(1, 0)
    assert 'vault_raider' not in g.achievements, 'one guardian still alive'
    g.monsters.remove(b)
    c = _monster(g, 'rat', 3, hp=1)
    c['guardian'] = True
    g.try_move(1, 0)
    assert 'vault_raider' in g.achievements


def test_doorman():
    g = _arena()
    g.tiles[10][3] = "'"
    m = _monster(g, 'orc', 5)
    m['lost'] = 0
    assert g.close_door(1, 0)
    assert 'doorman' in g.achievements


def test_state_achievements():
    g = _arena()
    g.potions, g.daggers = g.max_potions, g.max_daggers
    g.hp = 2
    g.end_turn()
    assert {'hoarder', 'close_shave'} <= set(g.achievements)


def test_descend_achievements():
    g = _arena()
    g.depth, g.turns, g.depth_turn0 = 3, 100, 70
    g.hp = 1
    g.tiles[10][3] = '>'
    g.try_move(1, 0)
    assert {'untouchable', 'speedrun', 'objector', 'dead_man'} <= \
        set(g.achievements)
    g = _arena()
    g.depth, g.turns, g.depth_turn0, g.hit_on_depth = 3, 200, 0, True
    g.kills = 1
    g.tiles[10][3] = '>'
    g.try_move(1, 0)
    assert not g.achievements, g.achievements


def test_overachiever_after_ten():
    g = _arena()
    for aid in list(ACHIEVEMENTS)[:10]:
        award(g, aid)
    assert 'overachiever' in g.achievements


def test_boxes_open_on_the_stairs():
    g = _arena()
    g.boxes = ['bronze', 'silver', 'gold']
    g.tiles[10][3] = '>'
    g.try_move(1, 0)
    assert g.depth == 2 and not g.boxes
    assert [t for t, _ in g.opened] == ['bronze', 'silver', 'gold']
    assert len(g.relics) == 1 and g.relics == g.relics_found
    assert [e['what'] for e in g.log].count('box') == 3


def test_full_pack_drops_box_loot_at_your_feet():
    g = _arena()
    g.potions = g.max_potions
    g.rng.choice = lambda seq: 'potion' if 'potion' in seq else seq[0]
    progress._bronze(g)
    assert g.potions == g.max_potions
    assert g.item_at(g.px, g.py)['kind'] == 'potion'


def test_relic_effects_and_no_repeats():
    g = _arena()
    fov, dmg, quiet = g.fov_radius, g.p_dmg, g.quiet
    for rid in RELICS:
        progress.grant_relic(g, rid)
    assert g.fov_radius == fov + 2 and g.p_dmg == dmg + 3
    assert g.quiet == quiet + 2 and g.kill_heal == 2
    assert g.dagger_share == 1.0 and g.max_daggers == 8
    got = progress._gold(g)                 # all found: two silver rolls
    assert len(got) == 4 and not any('RELIC' in x for x in got)


def test_phoenix_feather():
    g = _arena()
    progress.grant_relic(g, 'phoenix')
    m = _monster(g, 'orc', 3)
    m['dmg'] = 999
    g.end_turn()
    assert g.hp == g.max_hp // 2 and 'phoenix' not in g.relics
    assert 'phoenix' in g.relics_found
    g.end_turn()
    assert g.hp <= 0, 'the feather saved you twice'


def test_bloodstone_heals_on_kill():
    g = _arena()
    progress.grant_relic(g, 'bloodstone')
    g.hp = 5
    _monster(g, 'rat', 3, hp=1)
    g.try_move(1, 0)
    assert g.hp == 7


def test_screens_fit():
    g = _arena()
    g.cls, g.ability = 'warrior', 'bash'
    for aid in ACHIEVEMENTS:
        award(g, aid)
    for rid in RELICS:
        progress.grant_relic(g, rid)
    g.relics.remove('phoenix')
    for page in help_pages(g):
        assert len(page) + 1 <= 30
        assert all(len(line) + 1 <= W for line in page), page
    g.depth, g.score, g.level = 99, 99999, 12
    g.amulets, g.keys = 13, 1
    for line in status_lines(g):
        assert len(re.sub(r'\x1b\[[0-9;]*m', '', line)) <= W
    open_boxes(g)
    lines = box_lines(g.opened, 'A very long cheer ' * 6)
    assert all(len(line) <= W - 2 for line in lines)
    recap = recap_lines(g, 'killed by a rat', '2026-12-13')
    assert any(line.startswith('Achieved') for line in recap)
    assert all(len(line) <= W - 2 for line in recap)


def test_canned_cheer_without_a_model():
    g = _arena()
    award(g, 'lockpicker')
    award(g, 'first_blood')
    narrate_events(g, None, 0, set())
    said = [t for t, k in g.msgs if k == 'narrator']
    assert said and said[0].startswith('Dungeon AI: ')
    g.msgs = []
    award(g, 'hoarder')
    g.settings['narrator'] = False
    narrate_events(g, None, 0, set(), speak=False)
    assert not [t for t, k in g.msgs if k == 'narrator']


def test_save_keeps_the_show():
    g = Game(5, cls='rogue')
    award(g, 'lockpicker')
    progress.grant_relic(g, 'lantern')
    g2 = game_from_dict(game_to_dict(g))
    assert g2.achievements == ['lockpicker'] and g2.boxes == ['bronze']
    assert g2.relics == ['lantern'] and g2.fov_radius == g.fov_radius


def test_box_screen_fits_a_huge_haul():
    g = _arena()
    for rid in RELICS:
        progress.grant_relic(g, rid)
    g.boxes = ['gold'] * 12 + ['silver'] * 6
    open_boxes(g)
    lines = box_lines(g.opened, 'Ding ding ding! ' * 8)
    assert len(lines) + 1 <= 30 and lines[-1] == 'Any key to continue.'
    assert any(line.startswith('...and') for line in lines)
    recap = recap_lines(g, 'quit', '2026-12-13')
    assert any(line.startswith('Boxes') for line in recap)


def test_status_line_fits_with_a_six_digit_score():
    g = _arena()
    g.cls, g.ability = 'warrior', 'bash'
    g.depth, g.score, g.level, g.xp, g.xp_next = 99, 999999, 12, 300, 360
    g.potions, g.daggers, g.keys, g.amulets = 3, 8, 2, 13
    g.boxes = ['gold'] * 12
    for line in status_lines(g):
        assert len(re.sub(r'\x1b\[[0-9;]*m', '', line)) <= W - 1


def test_split_slime_stays_a_guardian():
    g = _arena()
    g.p_dmg = 4
    m = _monster(g, 'slime', 3, hp=12)
    m['max_hp'], m['guardian'] = 12, True
    g.try_move(1, 0)
    assert len(g.monsters) == 2 and all(x['guardian'] for x in g.monsters)


def test_boxes_never_give_a_map():
    """Boxes open as a level starts; a map scroll would give it away."""
    assert 'scroll' not in progress.BRONZE_ROLLS
