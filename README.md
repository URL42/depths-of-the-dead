# Depths of the Dead

A small terminal roguelike in one Python file, standard library only. Fight
your way down eight procedurally generated depths, destroy the lich and take
the Amulet it guards. Permadeath.

```
##.......#.## ####       ########
##.......#.##r####### # #########
##.................   # #########
##.......#@......##        ######
##########.......##        ######

You hit the rat for 4 (2/6 left).

 Depth 1/8   HP [############] 24/24   Dmg 4
 Level 1   XP 0/10   Pack !0 )2   Score 0   ? help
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
| `t` + direction | throw a dagger |
| `x` | look around: move a cursor to inspect tiles (no turn) |
| `o` | options |
| `?` | help: your stats, items, and monster stats at this depth |
| `q` | quit (the run is still scored) |

Step onto `>` to go one depth deeper. Monsters get tougher each depth. On
depth 8 there are no stairs: kill the lich, then take the Amulet (`"`) to win.

Monsters only notice you if they can see you, and they give up after a few
turns out of sight, so you can back away from a fight. Sleeping monsters are
drawn dim. You regain 1 HP every 5 turns.

## Monsters

| Glyph | Monster | Notes |
| --- | --- | --- |
| `r` | rat | weak, flees when hurt |
| `o` | orc | tough but slow: you can outrun it |
| `s` | slime | splits in two when hit |
| `W` | wraith | hits hard, sometimes moves twice |
| `a` | archer | shoots from up to 5 tiles away |
| `S` | shade | invisible until it's next to you |
| `L` | lich | binds the Amulet on depth 8 until it's destroyed |

## Items

| Glyph | Item | Effect |
| --- | --- | --- |
| `!` | potion | goes in your pack (3 max); `d` heals half your max HP |
| `/` | whetstone | +1 damage, permanent |
| `*` | charm | +2 max HP, permanent |
| `)` | dagger | carry up to 5; `t` throws one; pick it back up |
| `?` | map scroll | rare: reveals the layout of the current level |
| `"` | amulet | depth 8: kill the lich, then take it to win |

## Options

Press `o` in the game. Settings are saved to `~/.depths_settings.json`.

| Option | Default | Effect |
| --- | --- | --- |
| Fog of war | on | off: every wall is shown, so you see the layout; floor, monsters and items still need line of sight |
| Difficulty | normal | easy / hard: monster HP and damage x0.75 / x1.25 |
| Slow orcs | on | orcs move every other turn |
| HP regen | on | regain 1 HP every 5 turns |

A run that uses any non-default setting is marked `+` in the high scores.

## High scores

The game-over screen (win, death or quit) shows your top 10 runs. Press `r`
to play again. Scores are saved to `~/.depths_scores.json`. Runs started with `--seed` are marked.

## Code layout

All game rules live in the `Game` class, which does no terminal I/O, so the
rules can be tested without a terminal. Drawing and keyboard input are in
`Terminal`. High-score file handling is separate from both.
