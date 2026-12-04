# Depths of the Dead

A small terminal roguelike in one Python file, standard library only. Go down
through procedurally generated dungeons, fight rats, orcs and wraiths, and see
how deep you get before you die. Permadeath.

```
##.......#.## ####       ########
##.......#.##r####### # #########
##.................   # #########
##.......#@......##        ######
##########.......##        ######

You hit the rat for 3 (3/6 left).

 Depth 1   HP [############] 24/24   Dmg 3   Potions 0/3
 Level 1   XP 0/12   Score 0   Seed 4242   ? help
```

## Run

```sh
python3 game.py              # new random dungeon
python3 game.py --seed 4242  # replay a specific dungeon
python3 game.py --test       # run the self-tests (no terminal needed)
```

Needs Python 3 and a terminal of at least 64×30 with 256 colours. Works on
macOS and Linux. Windows has a code path but hasn't been tested.

## Controls

| Key | Action |
| --- | --- |
| `h` `j` `k` `l` or arrows | move (walk into a monster to attack) |
| `y` `u` `b` `n` | move diagonally |
| `.` or space | wait a turn |
| `d` | drink a potion |
| `?` | help: your stats, items, and monster stats at this depth |
| `q` | quit (the run is still scored) |

Step onto `>` to go one depth deeper. Monsters get tougher each depth.

## Items

| Glyph | Item | Effect |
| --- | --- | --- |
| `!` | potion | goes in your pack (3 max); `d` heals half your max HP |
| `/` | whetstone | +1 damage, permanent |
| `*` | charm | +2 max HP, permanent |

## High scores

The game-over screen shows your top 10 runs. Press `r` to play again. Scores
are saved to `~/.depths_scores.json`. Runs started with `--seed` are marked.

## Code layout

All game rules live in the `Game` class, which does no terminal I/O, so the
rules can be tested without a terminal. Drawing and keyboard input are in
`Terminal`. High-score file handling is separate from both.
