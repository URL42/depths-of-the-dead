# Endless descent

Date: 2026-12-04
File touched: `game.py` (plus README).
Rules kept: `Game` does no I/O, screens fit 64x30, every change has tests.

## The idea

Taking the amulet no longer ends the run. It opens stairs down, and from then
on you choose: **escape** (end the run, score multiplied by the amulets you
hold) or **keep descending**. A lich guards a new amulet every 8 depths (8,
16, 24…). Dying keeps your score but loses the multiplier. Push your luck.

## Rules

- `BOSS_EVERY = 8` replaces `FINAL_DEPTH`. A boss depth (`depth % 8 == 0`)
  generates like depth 8 today: the amulet in the last room, the lich beside it,
  no stairs. The amulet is bound until the lich dies (unchanged).
- **Taking an amulet:** `amulets += 1`, +250 score (`AMULET_BONUS`), and the
  stairs `>` appear on the amulet's tile. Message: "Stairs open below. e
  escapes (score x2), or go deeper." The run does **not** end.
- **Escape (`e`):** works on any depth once you hold at least 1 amulet. It asks
  "Escape with 2 amulets? Score x2 (y/n)" so a stray key can't end a run.
  Yes → `escaped = True`, `score *= amulets`, and the run ends as a win.
  Without an amulet: "You need an amulet to escape."
- **Death** with amulets: the score stays unmultiplied. That's the risk.
- **Scaling past 8:** nothing new is needed. Monster HP and damage already
  grow with depth, the lich at depth 16 is about 60 HP / 12 dmg on normal,
  and the spawn pool stays as it is at depth 5+. Monster count stays capped
  at 9 per level.
- One amulet then escape gives exactly today's score (score x 1), so
  existing high scores stay comparable.

## Screens

- Status line 1: `Depth 12/16` (current depth / next boss depth).
- Status line 2: the pack gains `"N` when you hold amulets: `Pack !2 )3 "1`.
- Help page 1: the goal is two lines (escape rule, a lich every 8 depths). Keys
  add `e escape`.
- Help page 2: the lich row shows its stats at the next boss depth, with the
  note "every 8 depths".
- Game over: cause "escaped, N amulets" (18 characters max, fits the
  column). The death cause is unchanged.
- Look mode: amulet text "Take it, then e escapes or go deeper."

## Tests

- Boss depths 8 and 16: amulet, lich, no stairs before taking it. Seeds 1–30
  still place the lich.
- Taking the amulet: stairs appear on its tile, `amulets == 1`, run not over.
  Stepping onto the stairs goes to depth 9.
- Escape: with no amulets, refused. With 2, score doubles and `escaped` is
  set.
- A non-boss depth past 8 (e.g. 9, 15) has stairs and no amulet.
- Status, help and game-over widths at depth 24 / 3 amulets / late stats.
- Update the existing final-depth and bound-amulet tests to the new flow.

## Process

Build on branch `endless`, run tests and a headless screen check, commit, get a
fresh-context review (the diff will be over 100 lines), fix the findings, push the
branch. You play it, then we merge.

## Backlog candidates (not this round)

- The climb back up (option 2 from the discussion): needs levels to be
  remembered.
- New boss kinds for deeper tiers instead of an ever-stronger lich.

## Review fixes

- Walking onto a freed amulet took you straight down a depth: the pickup turned
  the tile into stairs before the stairs check ran. The stairs check now looks
  at the tile from before the pickup. A regression test walks onto the amulet.
- `Y` is accepted at the escape prompt. Look-mode amulet text now matches the
  plan.
- Left as is: a 10+ amulet run's cause is cut to "escaped, 10 amulet" in the
  score table (needs depth 80+).
