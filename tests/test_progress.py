"""Achievements, loot boxes, relics and perks (depths/progress.py)."""
import re

from depths import progress
from depths.app import narrate_events
from depths.progress import ACHIEVEMENTS, PERKS, RELICS, award, open_boxes
from depths.rules import Game, W, game_from_dict, game_to_dict
from depths.screens import (
    box_lines,
    help_pages,
    perk_lines,
    recap_lines,
    status_lines,
)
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


# ---- level-up perks ---------------------------------------------------------

def _perk(g, pid):
    g.perk_picks += 1
    progress.take_perk(g, pid)


def test_perk_table_and_offers():
    assert len(PERKS) == 14
    g = _arena()
    g.gain_xp(g.xp_next)
    assert g.level == 2 and g.perk_picks == 1
    offer = progress.perk_offer(g)
    assert len(set(offer)) == 3 and progress.perk_offer(g) == offer, \
        'the offer is rolled once, not on every look'
    progress.take_perk(g, offer[0])
    assert g.perks == [offer[0]] and g.perk_picks == 0 and not g.perk_offer
    # Taken perks aren't offered again, except the repeatable ones.
    once = [p for p, (_, _, again) in PERKS.items() if not again]
    g.perks = list(once)
    for _ in range(20):
        g.perk_offer = []
        assert set(progress.perk_offer(g)) == {'brute', 'tough'}


def test_stat_perks():
    g = _arena()
    dmg, hp, pots, quiet, fov = g.p_dmg, g.max_hp, g.max_potions, g.quiet, \
        g.fov_radius
    for pid in ('brute', 'brute', 'tough', 'deep_pockets', 'soft_step',
                'night_eyes', 'bloodlust'):
        _perk(g, pid)
    assert g.p_dmg == dmg + 4 and g.max_hp == hp + 6 and g.hp == hp + 6
    assert g.max_potions == pots + 2 and g.quiet == quiet + 2
    assert g.fov_radius == fov + 1 and g.kill_heal == 2
    assert progress.perk_counts(g)[0] == 'Brute x2'


def test_quick_hands_and_the_bandolier():
    g = _arena()
    g.p_dmg, daggers = 10, g.max_daggers
    _perk(g, 'quick_hands')
    assert g.dagger_dmg() == 8 and g.max_daggers == daggers + 2
    progress.grant_relic(g, 'bandolier')
    assert g.dagger_dmg() == 10
    g2 = _arena()
    g2.p_dmg = 10
    progress.grant_relic(g2, 'bandolier')
    _perk(g2, 'quick_hands')
    assert g2.dagger_dmg() == 10, 'the Bandolier stays at 100%'


def test_cleave_carries_leftover_damage():
    g = _arena()
    g.p_dmg = 10
    _perk(g, 'cleave')
    first = _monster(g, 'rat', 3, hp=4)
    g.monsters.append(g._make_monster('rat', 3, 11))
    g.tiles[11][3] = '.'
    second = g.monsters[-1]
    second['awake'], second['hp'], second['max_hp'] = True, 9, 9
    g.try_move(1, 0)
    assert first not in g.monsters and second['hp'] == 3, '6 left over'


def test_thick_skin_riposte_and_second_wind():
    g = _arena()
    _perk(g, 'thick_skin')
    m = _monster(g, 'orc', 3)
    hp = g.hp
    g._hurt_player(m, 'hits')
    assert g.hp == hp - (m['dmg'] - 1)
    hp, m['dmg'] = g.hp, 1
    g._hurt_player(m, 'hits')
    assert g.hp == hp - 1, 'at least 1'
    # Riposte: hits back on about 30% of melee hits, never on arrows.
    g = _arena()
    _perk(g, 'riposte')
    m = _monster(g, 'orc', 3, hp=10 ** 6)
    m['max_hp'] = m['hp']
    for _ in range(200):
        g.hp = g.max_hp
        g._hurt_player(m, 'hits')
    back = m['max_hp'] - m['hp']
    assert 0.2 < back / g.p_dmg / 200 < 0.4
    before = m['hp']
    for _ in range(50):
        g.hp = g.max_hp
        g._hurt_player(m, 'shoots', melee=False)
    assert m['hp'] == before
    # Second Wind: 1 HP every 3 turns.
    g = _arena()
    _perk(g, 'second_wind')
    g.hp = 1
    for _ in range(6):
        g.end_turn()
    assert g.hp == 3


def test_lucky_apothecary_scavenger():
    g = _arena()
    _perk(g, 'lucky')
    award(g, 'lockpicker')
    award(g, 'lichslayer')
    assert g.boxes == ['silver', 'gold']
    assert any('Silver box earned' in t for t, _ in g.msgs)
    g = _arena()
    heal = g.potion_heal()
    _perk(g, 'apothecary')
    assert g.potion_heal() == heal * 3 // 2
    plain, scav = Game(11), Game(11)
    scav.perks = ['scavenger']
    plain._gen_level()
    scav._gen_level()
    assert len(scav.items) == len(plain.items) + 2   # same seed


def test_perk_screens_fit():
    g = _arena()
    for pid in PERKS:
        lines = perk_lines(g, [pid, 'brute', 'quick_hands'])
        assert all(len(x) < W for x in lines) and len(lines) <= 28
    g.perks = list(PERKS) + ['brute'] * 5 + ['tough'] * 4
    g.relics_found = g.relics = list(RELICS)
    g.achievements = list(ACHIEVEMENTS)
    for page in help_pages(g):
        assert all(len(x) < W for x in page) and len(page) <= 29
    recap = recap_lines(g, 'quit', '2026-12-19')
    assert any(x.startswith('Perks') and 'Brute x6' in x for x in recap)
    assert all(len(x) <= W - 2 for x in recap)
    g.perk_picks = 1
    offer = list(progress.perk_offer(g))
    g2 = game_from_dict(game_to_dict(g))
    assert g2.perks == g.perks and g2.perk_picks == 1
    assert g2.perk_offer == offer, 'reloading must not reroll the offer'


def test_riposte_kill_during_the_monsters_turn():
    """A riposte can kill the attacker mid-turn and level you up."""
    g = _arena()
    _perk(g, 'riposte')
    g.rng.random = lambda: 0.0                 # every riposte lands
    m = _monster(g, 'orc', 3, hp=1)
    g.xp = g.xp_next - 1
    g.end_turn()
    assert m not in g.monsters and g.perk_picks == 1


def test_cleave_is_no_backstab_and_no_assassin():
    g = _arena()
    g.backstab, g.p_dmg = True, 10
    _perk(g, 'cleave')
    _monster(g, 'rat', 3, hp=4)                 # awake: plain hit, 6 left over
    g.tiles[11][3] = '.'
    orc = g._make_monster('orc', 3, 11)
    orc['hp'] = orc['max_hp'] = 20
    g.monsters.append(orc)
    g.try_move(1, 0)
    assert orc['hp'] == 14, 'leftover not doubled on a sleeper'
    assert 'assassin' not in g.achievements
