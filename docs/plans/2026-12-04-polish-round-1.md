# Polish round 1: diagonal monsters, loops, potion pack, colours, seeds and scores

Date: 2026-12-04
File touched: `game.py` only (stays a single file this round).
Rule kept: `Game` does no I/O. Score file reading/writing and argument parsing live
outside it.

## 1. Monsters move and attack diagonally

- `_chase_step` tries the diagonal step `(sx, sy)` first, then falls back to the
  two straight steps, longer axis first. Moves at most one tile, as now.
- Attack range becomes Chebyshev adjacency (any of the 8 neighbours), matching the
  player.
- Corner cutting: allowed, same as the player today (a diagonal step only checks
  the target tile). **Decision A** below.
- Wake radius stays Manhattan distance (unchanged).
- The fast-wraith bonus step uses the same `_chase_step`, so it goes diagonal too.

## 2. Loops in the dungeon

- After the room chain is built, add 2–3 extra tunnels between random
  non-consecutive room pairs, so levels have cycles instead of one long chain.
- Record the room links in `self.links` (list of index pairs) so a test can check
  that extra links exist.
- Side effect: the same seed makes a different map than before. No saved games
  exist, so nothing breaks.

## 3. Potion pack

- Potions go into `self.potions` (a count, max 3) instead of being drunk on pickup.
- Pack full: the potion stays on the floor with the message "Your pack is full."
  **Decision B.**
- New key `d` drinks one: heals as today (`max(max_hp // 2, 8)`), **costs a turn**
  (monsters act). With no potions: message only, no turn used.
- Whetstone and charm stay instant.
- Status bar shows `Potions 2/3`. Help line mentions `d`.

## 5. Feedback colours

- HP bar colour: green above 50%, yellow above 25%, red otherwise.
- Messages get a kind: `say(text, kind='info')` with kinds `info`, `hurt` (red),
  `kill` (gold), `good` (green). `msgs` stores `(text, kind)` tuples.
- Hit flash: `Game.flash` is the set of tiles hit this turn (the monster you hit,
  or your own tile when a monster hits you). The renderer draws those tiles in
  reverse video for one frame. Cleared at the start of each player action. It's
  plain game state, so `Game` still does no I/O.

## 6. Seeds and high scores

- `--seed N` flag (argparse) for replaying a run. The seed is shown on the
  game-over screen.
- Game over (death or quit) switches to a full-screen summary instead of the
  one-line banner: cause, depth, level, kills, score, seed, then the top-10
  table with the new entry highlighted. This screen fits inside the existing
  64x30 minimum.
- Cause of death: `Game.killer` stores the last monster that hit you, so entries
  read "killed by an orc on depth 4".
- Quitting records the run as "quit on depth N". **Decision C.**
- Runs started with `--seed` are recorded but marked `(seeded)`.
- File: `~/.depths_scores.json`, a list of
  `{score, depth, level, kills, cause, seed, seeded, date}`.
  - The pure function `insert_score(table, entry) -> (table, rank)` sorts and keeps 10.
  - `load_scores()`: a missing or corrupt file gives an empty table. A corrupt file
    is renamed to `.bak` so it isn't silently overwritten.
  - `save_scores()`: writes to a temp file, then `os.replace` (atomic, so a crash
    mid-write can't wipe the table).

## Added mid-build at the user's request

- **`?` help screen** (no turn used): keys, your stats with what each does,
  items with live numbers (potion heal amount), every monster's HP/Dmg at the
  current depth plus "depth N+" / "flees" / "sometimes moves twice" notes, and
  HP of monsters in view. Built by a pure `help_lines(g)` so a test can check it
  fits 64x30.
- **Dmg shown in the status bar** (it was never displayed, which is why the
  whetstone was confusing). Status is now two lines; seed and `? help` on the
  second.
- **Hit messages show the target's HP left**: "You hit the orc for 3 (11/14 left)."
- **Restart**: the game-over screen takes `r` (play again) or `q` (quit) and
  ignores other keys. `--seed` runs replay the same seed.
- Small refactors so the help screen and the rules share one source:
  `kinds_at(depth)` (spawn pool, was inline in `_pick_kind`),
  `monster_stats(kind, depth)`, `potion_heal(max_hp)`.

## Smaller decisions made while building

- A quit before scoring anything is not recorded (avoids filling the table
  with zero-score entries).
- Message and status lines end with `\x1b[K` (clear to end of line). Without
  it, a shorter message left the tail of the previous, longer one on screen.
  This was an existing bug in the original render code.
- On death the final map frame stays up for 0.8s before the summary, and queued
  keys are discarded so mashing doesn't skip the summary.

## Review fixes

- The "<- this run" label made the score row 68–70 columns wide, so it wrapped.
  The new run's row is now marked with `>` in the margin instead.
- `load_scores` renamed *unreadable* files (permission errors, directories) to
  `.bak`, hiding the user's history. Now only bad JSON or bad UTF-8 triggers the
  `.bak` rename. Other read errors are reported and nothing is saved.
- `--seed` is limited to 1–999999 so the status line stays 64 wide.

## Tests (added to the existing `--test` runner)

- Monster attacks a diagonally adjacent player. Monster steps diagonally when it's open.
- Update `test_monster_one_step_per_turn`: it now expects one tile of
  Chebyshev movement, since the L-corridor allows a diagonal step.
- Extra links: every seed in 1..30 has `len(links) > rooms - 1`. Reachability
  test still passes.
- Pack: pickup adds a potion; a full pack leaves it on the floor; `drink()` heals
  and returns True; an empty pack returns False and leaves HP alone.
- `hp_color` thresholds.
- `insert_score`: ordering, trimming to 10, rank returned (None if it didn't
  place).
- Same seed gives an identical map.
- Score file I/O: load from a missing file and from a corrupt file (using a temp
  directory, never the real `~/.depths_scores.json`).

## Out of scope (backlog)

Win condition or amulet (idea 4), new monster types (7), throwing or look mode (8),
splitting into modules with pytest, mid-game terminal resize handling.

## Process

1. Commit the current bug-fix round first (if approved), so this diff stands alone.
2. Implement, run `--test`, play-test in the right-hand Rex pane.
3. Fresh-context reviewer checks the diff against this plan (diff will exceed
   100 lines).
4. Commit after your OK.
