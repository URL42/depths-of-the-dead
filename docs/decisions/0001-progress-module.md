# ADR-0001: Achievements, loot and perks live in a new pure module

Status: accepted
Date: 2026-12-13   Plan: `docs/plans/2026-12-13-round-4.md`

## Context
Round 4 adds achievements, loot boxes, relics and level-up perks: roughly 40
entries of content, each with a check or an effect. `depths/rules.py` is
already ~1300 lines and holds generation, monsters, combat and FOV. Every
one of these needs the `Game`, but none of them needs I/O.

## Decision
Add `depths/progress.py`: the tables (achievements, box contents, relics,
perks) and pure functions that check and apply them to a `Game`. `Game`
calls them from its own methods; it stays the only owner of game state.

## Rules this changes
- None. R1 now covers `depths/progress.py` as well: it does no I/O either.
  The Components table gains a "Progress" row.

## Options considered
| Option | Why not |
|---|---|
| Put it all in `rules.py` | It would pass 2000 lines and mix content tables with core rules |
| A plugin or data-file format (JSON/TOML) for content | Checks and effects are code anyway; adds a loader for no gain |

## Consequences
New content is easy to find and test in one place. `rules.py` imports
`progress.py`, and `progress.py` never imports `rules.py` (it works on the
`Game` it is handed), so there is no import cycle; keep it that way.
