#!/usr/bin/env python3
"""
DEPTHS OF THE DEAD — a terminal roguelike.

Run:            python3 game.py
Replay a map:   python3 game.py --seed 12345
Run the tests:  uv run pytest

Controls, rules and setup are in README.md; press ? in the game for help.

Code: the `depths` package. rules.py (pure game rules, no I/O), screens.py
(drawing and keyboard), storage.py (scores, settings, saves and recaps),
narrator.py (the optional Dungeon AI), app.py (main loop). Tests: tests/.
"""

from depths.app import main

if __name__ == '__main__':
    main()
