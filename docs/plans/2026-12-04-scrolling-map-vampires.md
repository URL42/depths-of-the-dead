# Scrolling map (twice as tall) and vampires

Date: 2026-12-04
File touched: `game.py` (plus README).
Rules kept: `Game` does no I/O, the terminal still needs only 64x30, and every
change has tests.

## 1. Scrolling map

- The map becomes **64 wide x 44 tall** (was 64 x 22). `W` stays 64. `H`
  (map height) becomes 44. A new `VIEW_H = 22` is the number of map rows
  drawn. `NEED_ROWS` stays at `VIEW_H + 8 = 30`, so terminal requirements don't
  change.
- **Camera:** vertical only, since the width already fits. A pure
  `camera_top(focus_y)` centres the view on the player (or on the look
  cursor in look mode), clamped to the map's top and bottom edges. The view
  recentres every move, the usual roguelike behaviour.
- **Overview (`m`, no turn):** the whole 44-row map squeezed into the 22-row
  view, two map rows per screen row. Only tiles you've seen (or every wall
  with fog off) are shown: `@` first, then stairs, floor, wall. Any key
  returns. Built by a pure `overview_lines(g)`, so it can be tested.
- **Generation scales with area** (`AREA_SCALE = H / 22 = 2`):
  - up to 24 rooms (was 12), with up to 800 placement attempts (was 400)
  - extra loop tunnels 4–6 (was 2–3)
  - monsters: `min(3 + depth, 9) x 2`, so the density stays as before
  - items: 6–10 (was 3–5)
- A map scroll reveals the whole 44-row level. Fog off draws all walls, but
  only within the view.
- Every seed makes a different map than before (expected; scores are
  unaffected).

## 2. Vampires (depth 9+)

- `vampire` (`V`, dark red): base 16 HP / 5 dmg, 30 xp, wake radius 8, never
  flees. **Life drain:** each bite heals it by the damage it deals (up to its
  max HP), so you have to finish it quickly. Thrown daggers and stealth help.
- Spawn pool from depth 9: `vampire` x2, so they're common below the first
  lich. They never appear on depths 1–8.
- Help page 2 row: "depth 9+, heals by biting you". README monster table row.

## Tests

- `camera_top` clamps at the top and bottom and centres in between.
- A rendered frame never asks for rows outside the map (via `camera_top` at
  the edges).
- `overview_lines`: 22 lines, each at most 64 wide; `@` appears exactly once;
  unseen tiles are blank.
- Generation at the new size: the existing reachability, loop and boss tests
  still pass (they read `H`). Room count above 12 for most seeds. Monster count
  at depth 1 is about twice the old count.
- Vampire: heals by the damage dealt, never above max; not in `kinds_at(d)`
  for d ≤ 8; present for d ≥ 9.
- Help page 2 still fits with 8 monster rows.

## Process

Branch `bigger-map`, one commit per part (1, then 2), tests and a headless
screen check after each, a fresh-context review of the branch, fixes, then push
the branch. Merge after you've played it.

## Review decisions

- Vampire drain is **half the bite** (user's choice). With full drain, a
  vampire couldn't be beaten in melee unless your Dmg was higher than its bite.
  No drain after a bite that kills you.
- Scores: twice the monsters per depth gives about twice the score per depth.
  Accepted (user's choice) and noted in the README. The plan's "scores are
  unaffected" was wrong.
- README and help both say "depth 9+".
