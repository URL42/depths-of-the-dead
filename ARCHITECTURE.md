# Architecture: depths-of-the-dead

Last verified: 2026-12-17 at 6202f78. If the code disagrees with this file, stop and say so.

## Purpose
A terminal roguelike for one player, run locally as a CLI (`python3 game.py`).
It draws with ANSI 256-colour escapes in a 64x30 terminal, keeps scores,
settings, saves and run recaps as files in your home folder, plays chiptune
music it synthesizes itself, and can talk to an optional local or hosted
language model (the Dungeon AI) for commentary.

## Non-goals
- No third-party runtime packages, curses or GUI: standard library only.
- No online features apart from the optional narrator (no accounts, leaderboards or telemetry). (?)
- No reloading after death: saves are consumed on load (permadeath).
- No meta-progression that makes later runs stronger. (?)

## Components
| Component | Responsibility (one line) | Owns (state, files, hardware) | Code |
|---|---|---|---|
| Rules | Dungeon generation, monsters, combat, FOV, items, the event log, save encoding | The `Game` object and all of its state | `depths/rules.py` |
| Progress | Achievements, loot boxes, relics and perks: tables plus pure checks and effects on a `Game` | Nothing of its own (state stays on `Game`) | `depths/progress.py` |
| Screens | Turns a `Game` into screen lines and colours; raw keyboard input | Terminal mode and camera position (`Terminal`) | `depths/screens.py` |
| Storage | Reads and writes the player's files | `~/.depths_scores.json`, `~/.depths_settings.json`, `~/.depths_saves/`, `~/.depths_runs/` | `depths/storage.py` |
| Narrator | Optional Dungeon AI: builds prompts, calls the model in the background | `~/.depths_narrator.json` (read only), its worker thread | `depths/narrator.py`, `depths/prompts/dungeon_ai.md` |
| Music | Songs as note lists, a pure WAV synthesizer, and the player that runs the OS audio program | `~/.depths_music/` (cache), the player subprocess | `depths/music.py` |
| App | Main loop, menus and prompts tying the others together | Nothing persistent | `depths/app.py`, `game.py` |

## How it fits together
```mermaid
graph LR
    App -->|keys -> actions| Rules
    Rules <-->|events, awards, loot| Progress
    Rules -->|Game state| Screens
    Rules -->|log events, visible facts| Narrator
    Narrator -->|lines via poll()| App
    App -->|entries, saves, recaps| Storage
    Screens -->|keys| App
    App -->|track for this moment| Music
```
1. `App` reads a key from `Terminal` and calls a `Game` action (`try_move`, `throw`, ...).
2. If the action used a turn, `Game.end_turn()` runs monsters, regen and FOV.
3. New `Game.log` events go to the `Narrator`, which may start a background request.
4. `App` polls the narrator and puts finished lines into the message area.
5. `Terminal.render()` draws the frame from pure helpers (`tile_glyph`, `status_lines`, ...).
6. When the run ends, `App` records the score, builds the recap and saves both through `Storage`.

## Rules
- **R1** `depths/rules.py` and `depths/progress.py` do no I/O: no terminal, file, network or clock access.
- **R2** The runtime uses the Python standard library only (Python 3.9+). It may call an audio player program that ships with the OS, if one is present. Dev tools are pytest and ruff via uv, plus stdlib-only scripts in `tools/`. (ADR-0002)
- **R3** A `Game` is deterministic given its seed: all game randomness goes through `Game.rng`.
- **R4** Every screen fits 64x30. Screen contents are built by pure functions that return lines, and tests check their widths.
- **R5** `Game` state is plain JSON-safe data (dicts, lists, sets, tuples, numbers, strings). Changing the saved fields bumps `SAVE_VERSION`.
- **R6** The narrator is optional. Without it, or with it failing, the game plays the same. It is told only what the player can see.
- **R7** The narrator never blocks play: one background worker, results collected by `poll()`, every wait has a timeout and an Esc.
- **R8** Model calls go through an OpenAI-compatible `/chat/completions` endpoint set by `base_url` and `model`. Prompts live in `depths/prompts/`, not in code.
- **R9** File paths are resolved at call time, and tests point HOME at a temp folder, so tests never touch the player's files.
- **R10** Sound is optional: with music off, no audio player, or a player that fails, the game plays exactly the same, and the player subprocess is stopped on track change, quit, Ctrl-C or an exception (a killed game's player finishes its current loop). (ADR-0002)

## Interfaces
| Interface | From -> To | Protocol and shape | On failure |
|---|---|---|---|
| Game actions | App -> Rules | Methods returning True if a turn was used | Message in `Game.msgs`, no turn |
| Event log | Rules -> App, Narrator, Screens | `Game.log`: list of `{turn, depth, what, ...}` dicts | n/a |
| Save data | Rules <-> Storage | `game_to_dict` / `game_from_dict`, versioned JSON | Slot shown as unreadable |
| Model call | Narrator -> model server | HTTP POST JSON to `{base_url}/chat/completions` | Silent; canned eulogy |
| Music | App -> Music | `play(track, settings)` each frame, `stop()` | Silent |
| Audio playback | Music -> OS player | subprocess `afplay`/`paplay`/`aplay`, or `winsound` | Gives up silently |

## External dependencies
| Name | What for | Pinned how | Lock-in risk |
|---|---|---|---|
| pytest, ruff | Tests and lint (dev only) | `uv.lock` | none |
| Any OpenAI-compatible model server | Optional narrator | User config file | none (any provider) |
| OS audio player (`afplay`, `paplay`/`aplay`, `winsound`) | Optional music playback | Whatever the OS ships | none (silent without it) |

## Decisions
- ADR-0002 Music is synthesized by the game and played by the OS player (accepted)
- ADR-0001 Achievements, loot and perks live in a new pure module (accepted)

## Open questions
- Terminal resize mid-game isn't handled (backlog).
