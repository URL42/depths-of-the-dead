"""Shared test helpers: a blank walled map to carve corridors into."""
from __future__ import annotations

from depths.rules import Game, H, W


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
