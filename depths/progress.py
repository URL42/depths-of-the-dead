"""Achievements, loot boxes, relics and level-up perks.

Pure: no I/O (ARCHITECTURE R1). Everything here works on a `Game` passed in;
the state itself (achievements, boxes, relics...) lives on the Game. This
module doesn't import rules.py, so rules.py can import it freely.
"""
from __future__ import annotations

TIERS = ('bronze', 'silver', 'gold')

# id: (name, tier, what earns it). Order is the order shown in lists.
ACHIEVEMENTS = {
    'first_blood': ('First Blood', 'bronze', 'your first kill'),
    'pincushion': ('Pincushion', 'bronze', 'kill with a thrown dagger'),
    'home_run': ('Home Run', 'bronze', 'a Shield Bash wall slam kills'),
    'doorman': ('Doorman', 'bronze',
                'shut a door with a hunter within 3 tiles'),
    'lockpicker': ('Lockpicker', 'bronze', 'open a locked room or vault'),
    'pest_control': ('Pest Control', 'bronze', 'kill 10 rats in one run'),
    'hoarder': ('Hoarder', 'bronze', 'fill every potion and dagger slot'),
    'close_shave': ('Close Shave', 'silver', 'live through a hit on 1-2 HP'),
    'untouchable': ('Untouchable', 'silver',
                    'leave a depth (2+) without being hit there'),
    'speedrun': ('Speedrun', 'silver',
                 'take the stairs within 60 turns of arriving (depth 2+)'),
    'objector': ('Conscientious Objector', 'silver',
                 'leave a depth (3+) without killing anything there'),
    'vault_raider': ('Vault Raider', 'silver',
                     "kill every one of a vault's guardians"),
    'assassin': ('Assassin', 'silver',
                 'kill a sleeping foe (not a rat) in one blow'),
    'lichslayer': ('Lichslayer', 'gold', 'kill a lich'),
    'stake': ('Stake Through the Heart', 'gold',
              'kill a vampire with a thrown dagger'),
    'dead_man': ('Dead Man Walking', 'gold', 'take the stairs on 10% HP'),
    'overachiever': ('Overachiever', 'gold', '10 achievements in one run'),
}
SPEEDRUN_TURNS = 60
PEST_RATS = 10
OVERACHIEVER = 10

# id: (name, what it does). Gold boxes only; each at most once per run.
RELICS = {
    'phoenix': ('Phoenix Feather', 'the first time you would die, you live '
                'on half HP instead (it burns up)'),
    'lantern': ('Lantern', '+2 sight and light radius'),
    'vorpal': ('Vorpal Edge', '+3 Dmg'),
    'bloodstone': ('Bloodstone', 'heal 2 HP on every kill'),
    'boots': ('Boots of Silence', 'monsters notice you 2 tiles later'),
    'bandolier': ('Bandolier', '+3 dagger slots; daggers do your full Dmg'),
}
# id: (name, what it does, repeatable). One pick of three per level-up.
PERKS = {
    'brute': ('Brute', '+2 Dmg', True),
    'tough': ('Tough', '+6 max HP', True),
    'cleave': ('Cleave', 'a melee kill carries its leftover damage into '
               'another foe next to you', False),
    'bloodlust': ('Bloodlust', 'heal 2 HP on every kill', False),
    'deep_pockets': ('Deep Pockets', '+2 potion slots', False),
    'quick_hands': ('Quick Hands', 'daggers do 80% of your Dmg (100% with '
                    'the Bandolier); +2 dagger slots', False),
    'soft_step': ('Soft Step', 'monsters notice you 2 tiles later', False),
    'thick_skin': ('Thick Skin', 'every hit on you does 1 less (at least 1)',
                   False),
    'riposte': ('Riposte', '30% chance to hit back when a foe hits you in '
                'melee', False),
    'second_wind': ('Second Wind', 'regain 1 HP every 3 turns, not 5', False),
    'night_eyes': ('Night Eyes', '+1 sight and light radius', False),
    'lucky': ('Lucky', 'achievements give a box one tier better', False),
    'apothecary': ('Apothecary', 'potions heal 50% more', False),
    'scavenger': ('Scavenger', '2 extra items on each new level', False),
}
PERK_CHOICES = 3
RIPOSTE_CHANCE = 0.3
SECOND_WIND_TURNS = 3
QUICK_HANDS_SHARE = 0.8
BRONZE_ROLLS = ('potion', 'daggers', 'vigor')  # no map: it would solve the next level


def name(aid):
    return ACHIEVEMENTS[aid][0]


def award(g, aid):
    """Give achievement `aid` once per run: a box of its tier, a message and
    a log event (which the narrator reacts to). Returns True if new."""
    if aid in g.achievements:
        return False
    g.achievements.append(aid)
    tier = ACHIEVEMENTS[aid][1]
    if 'lucky' in g.perks:
        tier = TIERS[min(TIERS.index(tier) + 1, len(TIERS) - 1)]
    g.boxes.append(tier)
    g.say("ACHIEVEMENT: %s! %s box earned." % (name(aid), tier.capitalize()),
          'kill')
    g.log_event('achievement', id=aid, tier=tier)
    return True


def on_event(g, e):
    """Check the achievements a log event can earn."""
    what = e['what']
    if what == 'kill':
        award(g, 'first_blood')
        how, kind = e.get('how'), e['kind']
        if how == 'dagger':
            award(g, 'pincushion')
            if kind == 'vampire':
                award(g, 'stake')
        if how == 'bash':
            award(g, 'home_run')
        if e.get('one_blow') and kind != 'rat':
            award(g, 'assassin')
        if kind == 'lich':
            award(g, 'lichslayer')
        if kind == 'rat' and sum(1 for x in g.log if x['what'] == 'kill'
                                 and x['kind'] == 'rat') >= PEST_RATS:
            award(g, 'pest_control')
        if e.get('guardian') and not any(m.get('guardian')
                                         for m in g.monsters):
            award(g, 'vault_raider')
    elif what in ('unlock', 'vault'):
        award(g, 'lockpicker')
    elif what == 'door_slam':
        award(g, 'doorman')
    elif what == 'achievement' and len(g.achievements) >= OVERACHIEVER:
        award(g, 'overachiever')


def check_state(g):
    """Achievements about how things stand, checked after every action."""
    if g.potions >= g.max_potions and g.daggers >= g.max_daggers:
        award(g, 'hoarder')
    if 0 < g.hp <= 2:
        award(g, 'close_shave')


def on_descend(g):
    """Called as you step onto the stairs, before the next level exists."""
    if g.depth >= 2 and not g.hit_on_depth:
        award(g, 'untouchable')
    if g.depth >= 2 and g.turns - g.depth_turn0 <= SPEEDRUN_TURNS:
        award(g, 'speedrun')
    if g.depth >= 3 and g.kills == g.depth_kills0:
        award(g, 'objector')
    if g.hp * 10 <= g.max_hp:
        award(g, 'dead_man')


# ---- loot boxes ------------------------------------------------------------

def _drop(g, kind, n=1):
    for _ in range(n):
        g.items.append({'kind': kind, 'x': g.px, 'y': g.py})


def _bronze(g):
    roll = g.rng.choice(BRONZE_ROLLS)
    if roll == 'potion':
        if g.potions < g.max_potions:
            g.potions += 1
            return 'a potion'
        _drop(g, 'potion')
        return 'a potion (pack full: at your feet)'
    if roll == 'daggers':
        room = min(2, g.max_daggers - g.daggers)
        g.daggers += room
        _drop(g, 'dagger', 2 - room)
        return '2 daggers' + ('' if room == 2 else ' (some at your feet)')
    g.max_hp += 1
    g.hp += 1
    return '+1 max HP'


def _silver(g):
    if g.rng.random() < 0.5:
        g.p_dmg += 1
        first = 'a whetstone (+1 Dmg)'
    else:
        g.max_hp += 2
        g.hp += 2
        first = 'a charm (+2 max HP)'
    return [first, _bronze(g)]


def grant_relic(g, rid):
    g.relics.append(rid)
    g.relics_found.append(rid)
    if rid == 'lantern':
        g.fov_radius += 2
    elif rid == 'vorpal':
        g.p_dmg += 3
    elif rid == 'bloodstone':
        g.kill_heal += 2
    elif rid == 'boots':
        g.quiet += 2
    elif rid == 'bandolier':
        g.max_daggers += 3
        g.dagger_share = 1.0


def _gold(g):
    left = [r for r in RELICS if r not in g.relics_found]
    if not left:
        return _silver(g) + _silver(g)
    rid = g.rng.choice(left)
    grant_relic(g, rid)
    return ['RELIC: %s, %s' % RELICS[rid]]


def open_boxes(g):
    """Open every unopened box. Fills g.opened with (tier, [what you got])
    for the box screen and logs each haul."""
    g.opened = []
    for tier in g.boxes:
        if tier == 'gold':
            got = _gold(g)
        elif tier == 'silver':
            got = _silver(g)
        else:
            got = [_bronze(g)]
        g.opened.append((tier, got))
        g.log_event('box', tier=tier, got=got)
    g.boxes = []
    g.compute_fov()          # a lantern widens your sight at once


def phoenix_save(g):
    """If you just died and hold the Phoenix Feather, live on half HP.
    Returns True if it saved you."""
    if g.hp > 0 or 'phoenix' not in g.relics:
        return False
    g.relics.remove('phoenix')
    g.hp = max(1, g.max_hp // 2)
    g.say("The Phoenix Feather burns up. You rise from the dead!", 'good')
    g.log_event('phoenix')
    return True


# ---- level-up perks ---------------------------------------------------------

def perk_pool(g):
    """Perks you could take now: any you don't have, plus the repeatable."""
    return [p for p, (_, _, again) in PERKS.items()
            if again or p not in g.perks]


def perk_offer(g):
    """The perks offered for the next pick, rolled once with g.rng and kept
    on g.perk_offer until one is taken."""
    if not g.perk_offer:
        pool = perk_pool(g)
        g.perk_offer = g.rng.sample(pool, min(PERK_CHOICES, len(pool)))
    return g.perk_offer


def take_perk(g, pid):
    """The player picks perk `pid`: apply it, say so and log it."""
    apply_perk(g, pid)
    g.compute_fov()                     # Night Eyes widens sight at once
    g.say("Perk: %s (%s)." % PERKS[pid][:2], 'good')
    g.log_event('perk', id=pid)


def apply_perk(g, pid):
    """Use one pending pick on perk `pid` and apply what it changes now.
    The rest (cleave, riposte, ...) are checked where they happen."""
    g.perks.append(pid)
    g.perk_picks -= 1
    g.perk_offer = []
    if pid == 'brute':
        g.p_dmg += 2
    elif pid == 'tough':
        g.max_hp += 6
        g.hp += 6
    elif pid == 'bloodlust':
        g.kill_heal += 2
    elif pid == 'deep_pockets':
        g.max_potions += 2
    elif pid == 'quick_hands':
        g.dagger_share = max(g.dagger_share, QUICK_HANDS_SHARE)
        g.max_daggers += 2
    elif pid == 'soft_step':
        g.quiet += 2
    elif pid == 'night_eyes':
        g.fov_radius += 1


def perk_counts(g):
    """Perk names in the order first taken, 'Brute x2' for repeats."""
    return [PERKS[p][0] + ('' if g.perks.count(p) == 1
                           else ' x%d' % g.perks.count(p))
            for p in dict.fromkeys(g.perks)]
