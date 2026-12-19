# Depths of the Dead

A small terminal roguelike in Python, standard library only. Fight
your way down through procedurally generated depths. Every 8th depth a lich
guards an Amulet: take it, then escape with your score multiplied, or push
deeper for the next one. Permadeath.

```
##.......#.## ####       ########
##.......#.##r####### # #########
##.................   # #########
##.......#@......##        ######
##########.......##        ######

You hit the rat for 5 (1/6 left).

 Depth 1/8   HP [############] 30/30   Dmg 5   a ready
 W  Level 1   XP 0/10   Pack !1 )1   Score 0   ? help
```

## Run

```sh
python3 game.py              # new random dungeon
python3 game.py --seed 4242  # replay a specific dungeon
python3 game.py --depth 12   # practice from depth 12 (not scored)
```

Needs Python 3.9+ (standard library only) and a terminal of at least 64×30
with 256 colours. Works on macOS and Linux. Windows has a code path but hasn't been tested.

## Classes

The title screen leads to a class pick. All three are available from the
start, and each has one ability on the `a` key with a cooldown.

| Class | HP | Dmg | Start | Perk | Ability |
| --- | --- | --- | --- | --- | --- |
| Warrior | 30 | 5 | 1 dagger, 1 potion | none | **Shield Bash** (`a` + direction, every 8 turns): knock a foe 2 tiles back and stun it for a turn; +2 damage if it hits a wall |
| Rogue | 20 | 4 | 5 daggers | quiet (noticed 2 tiles later); double damage to sleeping monsters | **Vanish** (every 20 turns): monsters lose interest and go back to sleep, and nothing can see you for 3 turns |
| Scout | 22 | 4 | 2 daggers | sees 10 tiles instead of 8; knows depth 1's layout | **Flare** (every 15 turns): light radius 14 for a turn, shades included |

## Controls

| Key | Action |
| --- | --- |
| `h` `j` `k` `l` or arrows | move (walk into a monster to attack) |
| `y` `u` `b` `n` | move diagonally |
| `.` or space | wait a turn |
| `d` | drink a potion |
| `t` + direction | throw a dagger |
| `c` + direction | close an open door |
| `a` | class ability (Shield Bash needs a direction) |
| `/` | ask the Dungeon AI a question |
| `x` | look around: move a cursor to inspect tiles (no turn) |
| `m` | map overview: the whole level at half height (no turn) |
| `o` | options |
| `e` | escape (needs an amulet; asks first) |
| `?` | help: rules and items, your run (perks, relics, achievements), and monster stats at this depth |
| `q` | quit: then `s` saves and quits, `q` quits for good (scored) |

Step onto `>` to go one depth deeper. Monsters get tougher each depth.

Every 8th depth (8, 16, 24…) has no stairs: a lich guards an Amulet (`"`).
Kill the lich, take the Amulet, and stairs open below. Then press `e` to
escape, which ends the run with your score multiplied by the amulets you hold,
or keep going down for the next one. Die with amulets and you keep your
score, but not the multiplier.

Doors (`+` closed, `'` open) block line of sight: walk into one to open it,
and close it behind you to break a chase. A room either has a door on every
way in, or none, so closing its doors really seals it. Rats and slimes can't
open doors.

Some rooms are **locked** (gold `+`), with a little loot inside, and about one
level in three hides a **vault**: loot plus tougher guardians that wake when
you open it. Each locked area has a key (`-`) somewhere on the same level,
reachable without another key. Any key fits any lock on its level, and one
key opens every door of a room. Locks never cut you off from the stairs.

You carry a light: walls and floor near you are lit (walls turn lavender),
and it reaches a little less far than you can see, so monsters at the edge
of your sight stand out against the dark. Monsters only notice you if they
can see you, and they give up after a few
turns out of sight, so you can back away from a fight. Sleeping monsters are
drawn dim. You regain 1 HP every 5 turns.

## Monsters

| Glyph | Monster | Notes |
| --- | --- | --- |
| `r` | rat | weak, flees when hurt |
| `o` | orc | tough but slow: you can outrun it |
| `s` | slime | splits in two when hit |
| `W` | wraith | hits hard, sometimes moves twice |
| `a` | archer | takes aim first (the line lights up red), fires next turn: step off the line to dodge |
| `S` | shade | invisible until it's next to you |
| `V` | vampire | depth 9+; each bite heals it by half the damage |
| `L` | lich | every 8 depths; binds the Amulet until it's destroyed |

## Items

| Glyph | Item | Effect |
| --- | --- | --- |
| `!` | potion | goes in your pack (3 max); `d` heals half your max HP |
| `/` | whetstone | +1 damage, permanent |
| `*` | charm | +2 max HP, permanent |
| `)` | dagger | carry up to 5; `t` throws one for 60% of your Dmg (rounded, at least 1); pick it back up |
| `?` | map scroll | rare, at most one per level: maps the level's walls, doors and stairs, shows all its loot, and shows its monsters for 20 turns. Floor dots still mark only where you've been |
| `-` | key | opens one locked room or vault on this level; crumbles if you leave |
| `"` | amulet | every 8 depths: kill the lich, take it, then escape or go deeper |

## Achievements and loot boxes

The Dungeon AI runs the dungeon like a game show. Do something stylish and
it awards an **achievement** (once per run), and each one earns a **loot
box**: bronze, silver or gold. Boxes show in the pack as `B` and open when
you take the stairs.

- **Bronze:** a potion, 2 daggers or +1 max HP. Never a map scroll: boxes
  open as you arrive, so a map would give the whole level away.
- **Silver:** a whetstone or a charm, plus a bronze roll.
- **Gold:** a **relic**, found nowhere else. You get each relic at most once
  per run.

If your pack is full, the loot lands at your feet. Help page 2 (`?`) lists
your achievements and relics, and the recap lists them too.

| Tier | Achievement | How |
| --- | --- | --- |
| bronze | First Blood | your first kill |
| bronze | Pincushion | kill with a thrown dagger |
| bronze | Home Run | a Shield Bash wall slam kills |
| bronze | Doorman | shut a door with a hunter within 3 tiles |
| bronze | Lockpicker | open a locked room or vault |
| bronze | Pest Control | kill 10 rats in one run |
| bronze | Hoarder | fill every potion and dagger slot |
| silver | Close Shave | live through a hit on 1-2 HP |
| silver | Untouchable | leave a depth (2+) without being hit there |
| silver | Speedrun | take the stairs within 60 turns of arriving (depth 2+) |
| silver | Conscientious Objector | leave a depth (3+) without killing anything there |
| silver | Vault Raider | kill every one of a vault's guardians |
| silver | Assassin | kill a sleeping foe (not a rat) in one blow |
| gold | Lichslayer | kill a lich |
| gold | Stake Through the Heart | kill a vampire with a thrown dagger |
| gold | Dead Man Walking | take the stairs on 10% HP |
| gold | Overachiever | 10 achievements in one run |

| Relic | Effect |
| --- | --- |
| Phoenix Feather | the first time you would die, you live on half HP instead (it burns up) |
| Lantern | +2 sight and light radius |
| Vorpal Edge | +3 Dmg |
| Bloodstone | heal 2 HP on every kill |
| Boots of Silence | monsters notice you 2 tiles later |
| Bandolier | +3 dagger slots; daggers do your full Dmg |

## Levels and perks

Kills give XP. Each level-up gives +2 max HP and heals 10 HP, then you
**pick one of three perks** before your next turn (press 1, 2 or 3; no
skipping). Perks you have aren't offered again, except the ones marked
"again". Help page 2 and the recap list yours.

| Perk | Effect |
| --- | --- |
| Brute (again) | +2 Dmg |
| Tough (again) | +6 max HP |
| Cleave | a melee kill carries its leftover damage into another foe next to you |
| Bloodlust | heal 2 HP on every kill |
| Deep Pockets | +2 potion slots |
| Quick Hands | daggers do 80% of your Dmg (100% with the Bandolier); +2 dagger slots |
| Soft Step | monsters notice you 2 tiles later |
| Thick Skin | every hit on you does 1 less (at least 1) |
| Riposte | 30% chance to hit back when a foe hits you in melee |
| Second Wind | regain 1 HP every 3 turns, not 5 |
| Night Eyes | +1 sight and light radius |
| Lucky | achievements give a box one tier better |
| Apothecary | potions heal 50% more |
| Scavenger | 2 extra items on each new level |

## Music

A dark chiptune soundtrack, NES-style: square-wave leads, a triangle bass
and noise drums.

| Track | Plays |
| --- | --- |
| Title | on the title, class and intro screens |
| Depths I / II / III | depths 1-8, 9-16 and 17+: the same theme, faster and darker each tier |
| Lich | on a boss depth while the lich lives |
| Danger | a heartbeat when you drop to 25% HP, until you're back above 50% |

The music cuts out when the run ends. The game writes the tracks itself
from note lists in `depths/music.py`, using only the standard library. It
caches them in `~/.depths_music/` and plays them with your system's audio
player: `afplay` on macOS, `paplay` or `aplay` on Linux, `winsound` on
Windows. With no player it's silent and plays the same. Turn it off or
change the volume in Options (volume works with `afplay` and `paplay`
only). Music and Volume belong to you, not to a saved run. To hear every track, run
`python3 -m depths.music`, or add track names to hear just those.

## Options

Press `o` in the game. Settings are saved to `~/.depths_settings.json`.

| Option | Default | Effect |
| --- | --- | --- |
| Fog of war | on | off: every wall is shown, so you see the layout; floor, monsters and items still need line of sight |
| Difficulty | normal | easy / hard: monster HP and damage x0.75 / x1.25 |
| Slow orcs | on | orcs move every other turn |
| HP regen | on | regain 1 HP every 5 turns |
| Narrator | on | The Dungeon AI's comments and answers (needs setup, see below) |
| Music | on | the chiptune soundtrack |
| Volume | medium | low / medium / high |

A run that uses any non-default game setting (not the narrator, music or
volume) is marked `+` in the high scores.

Scores from before the map grew (December 2026) are lower: the bigger map has
twice the monsters per depth, so new runs earn about twice the XP and score.

## High scores

The game-over screen (win, death or quit) shows your top 10 runs. Press `r`
to play again. Scores are saved to `~/.depths_scores.json`. Runs started
with `--seed` are marked `*`. Runs started with `--depth` (for testing a
deep level without playing down to it) are never recorded. You start
with the level-ups a run usually has by then (about 1.4 per depth: level
11 on depth 8, level 23 on depth 17), each with a perk picked at random,
and full HP, but only starting gear. Add `--seed` to replay the same deep
level.

## Saving

Press `q` during a run, then `s`, and pick one of three slots to save and quit.
**Continue** on the title screen lists the slots. Loading a save uses it up,
and dying never leaves one behind: it's still permadeath, so you can't reload
after a bad fight. Saves live in `~/.depths_saves/`. A saved run isn't
scored until it really ends. A save made by an older version of the game
shows as "unreadable" and can't be loaded.

## The narrator: the Dungeon AI (optional)

The dungeon is run by the Dungeon AI, a glitchy, gleefully unhinged dungeon
operating system that's delighted by your gory demise. With a language model
set up, it:

- announces each new level,
- quips about what happens: first kills, level-ups, big hits, close calls,
  whetstones and charms, unlocked rooms, vaults and amulets (at most one
  ordinary quip every 20 turns),
- says something every now and then when it's been quiet for a while,
- writes your eulogy on the recap screen (Esc or Enter skips the wait),
- answers questions: press `/` and type. It only knows what you can see.

It works with any OpenAI-compatible chat API: Ollama, LM Studio, vLLM or a
hosted provider. Create `~/.depths_narrator.json`:

```json
{
  "base_url": "http://localhost:11434/v1",
  "model": "qwen4:35b-a3b",
  "timeout": 8
}
```

For a hosted API, add `"api_key_env": "OPENAI_API_KEY"`: the *name* of the
environment variable that holds your key, never the key itself. Requests run
in the background, one at a time, so the game never waits on the model. If
it's off, not set up, or not answering, everything plays the same and the
recap uses a canned eulogy. Turn it off in Options; that doesn't mark your
run as custom. Its prompts are in `depths/prompts/dungeon_ai.md`.

## Run recaps

Every run that ends (death, escape, or a quit after scoring) shows a recap:
the result, score, turns, kills by monster and the run's highlights (vaults,
close calls, lich lairs, amulets). It's also saved as a text file in
`~/.depths_runs/`.

## Code layout

| Path | What's in it |
| --- | --- |
| `game.py` | entry point |
| `depths/rules.py` | the game rules: generation, monsters, combat, FOV. No I/O, so it's easy to test |
| `depths/screens.py` | drawing and keyboard input |
| `depths/storage.py` | files: scores, settings, save slots and recaps |
| `depths/app.py` | the main loop, menus and prompts |
| `depths/narrator.py` | the optional LLM narrator; prompts in `depths/prompts/` |
| `depths/progress.py` | achievements, loot boxes, relics and perks |
| `depths/music.py` | the songs, the chiptune synth and the music player |
| `tests/` | pytest tests |
| `tools/balance.py` | a bot that plays seeded runs per class, to compare rule changes (`uv run python tools/balance.py --old`) |

Run the tests with [uv](https://docs.astral.sh/uv/):

```sh
uv run pytest
uv run ruff check .
```
