"""Balance check: a simple bot plays many seeded runs per class and reports
how deep it gets. Dev only, not part of the game.

    uv run python tools/balance.py            # 50 seeds per class
    uv run python tools/balance.py --old      # also the pre-perk level-up

The bot knows the whole map. It fights every foe it sees, then walks the
shortest way to the stairs (on a boss depth: the lich, then the amulet). It
drinks below 40% HP, rests below 80% when nothing is in sight, and takes
perks from a fixed preference list. It plays worse than a person (no
daggers, no ability, no detours for loot), so the numbers are for comparing rule changes, not for judging difficulty.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import deque
from statistics import mean, median

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from depths import progress, rules  # noqa: E402
from depths.rules import CLASSES, LOCKED, Game, H, W  # noqa: E402

PERK_ORDER = ['brute', 'tough', 'thick_skin', 'bloodlust', 'riposte',
              'second_wind', 'cleave', 'apothecary', 'deep_pockets',
              'soft_step', 'night_eyes', 'lucky', 'scavenger', 'quick_hands']
MAX_TURNS = 20000
MAX_DEPTH = 40


def old_level_up(self):
    """Level-ups before stage 3: +4 max HP, +1 Dmg, heal 10, no perk."""
    self.level += 1
    self.max_hp += 4
    self.p_dmg += 1
    self.hp = min(self.max_hp, self.hp + 10)
    self.xp_next = self.level * 10


def target(g):
    """The nearest foe in sight, else the stairs (boss depth: the lich,
    then the amulet)."""
    seen = [m for m in g.monsters if g.can_see_monster(m)]
    if seen:
        m = min(seen, key=lambda m: abs(m['x'] - g.px) + abs(m['y'] - g.py))
        return m['x'], m['y']
    if g.stairs and g.tiles[g.stairs[1]][g.stairs[0]] == '>':
        return g.stairs
    lich = next((m for m in g.monsters if m['kind'] == 'lich'), None)
    if lich:
        return lich['x'], lich['y']
    amulet = next((i for i in g.items if i['kind'] == 'amulet'), None)
    return (amulet['x'], amulet['y']) if amulet else None


def first_step(g, goal):
    """BFS over walkable tiles (monsters count as walkable: we fight
    through them). Returns (dx, dy) of the first step, or None."""
    start = (g.px, g.py)
    if goal == start:
        return None
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            while prev[cur] != start:
                cur = prev[cur]
            return cur[0] - g.px, cur[1] - g.py
        x, y = cur
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                n = (x + dx, y + dy)
                if (0 <= n[0] < W and 0 <= n[1] < H and n not in prev
                        and g.tiles[n[1]][n[0]] not in ('#', LOCKED)):
                    prev[n] = cur
                    q.append(n)
    return None


def act(g):
    if g.hp * 10 < g.max_hp * 4 and g.potions and g.drink():
        return
    near = [m for m in g.monsters if g.can_see_monster(m) and
            max(abs(m['x'] - g.px), abs(m['y'] - g.py)) <= 1]
    if near:
        m = min(near, key=lambda m: m['hp'])
        g.try_move(m['x'] - g.px, m['y'] - g.py)
        return
    if g.hp * 10 < g.max_hp * 8 and not any(g.can_see_monster(m)
                                            for m in g.monsters):
        g.wait()                     # rest up while nothing is in sight
        return
    goal = target(g)
    step = first_step(g, goal) if goal else None
    if step is None or not g.try_move(*step):
        g.wait()


def play(seed, cls):
    g = Game(seed, cls=cls)
    while g.hp > 0 and g.turns < MAX_TURNS and g.depth < MAX_DEPTH:
        while g.perk_picks:
            offer = progress.perk_offer(g)
            progress.take_perk(g, min(offer, key=PERK_ORDER.index))
        act(g)
        g.end_turn()
    return g


def report(label, seeds):
    print(label)
    for cls in CLASSES:
        runs = [play(s, cls) for s in seeds]
        depths = [g.depth for g in runs]
        print('  %-8s depth mean %5.2f  median %4.1f  max %2d   level %5.1f'
              % (cls, mean(depths), median(depths), max(depths),
                 mean(g.level for g in runs)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--seeds', type=int, default=50)
    ap.add_argument('--old', action='store_true',
                    help='also run with the pre-perk level-up')
    args = ap.parse_args()
    seeds = range(1, args.seeds + 1)
    if args.old:
        new = rules.Game._level_up
        rules.Game._level_up = old_level_up
        report('Before perks (+4 max HP, +1 Dmg per level)', seeds)
        rules.Game._level_up = new
    report('With perks (+2 max HP per level, pick 1 of 3)', seeds)


if __name__ == '__main__':
    main()
