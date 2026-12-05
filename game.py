#!/usr/bin/env python3
"""
DEPTHS OF THE DEAD — a terminal roguelike.

Run:            python3 game.py
Replay a map:   python3 game.py --seed 12345
Run the tests:  uv run pytest

Controls:
  h/j/k/l or arrow keys (plus y/u/b/n diagonals) : move / bump-attack
  . or space                                      : wait a turn
  d                                               : drink a potion
  t then a direction                              : throw a dagger
  x                                               : look around (no turn)
  a                                               : class ability
  /                                               : ask the narrator
  c then a direction                              : close a door
  o                                               : options (fog, difficulty...)
  e                                               : escape (needs an amulet)
  m                                               : map overview (no turn)
  q                                               : quit (the run is still scored)
  Stepping onto '>' takes stairs to the next depth. Permadeath applies.
  High scores are kept in ~/.depths_scores.json.

Code: the `depths` package. rules.py (pure game rules, no I/O), screens.py
(drawing and keyboard), storage.py (score and settings files), app.py (main
loop). Tests live in tests/.
"""

from depths.app import main

if __name__ == '__main__':
    main()
