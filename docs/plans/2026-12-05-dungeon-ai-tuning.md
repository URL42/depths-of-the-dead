# Dungeon AI: rename and more commentary

Date: 2026-12-05
Files: depths/narrator.py, depths/prompts/mausoleum.md (renamed dungeon_ai.md),
depths/rules.py (new log events), depths/app.py, screens/help, README, tests.

## Why

Play-testing: the narrator seemed to talk only on quitting. Causes:
1. On death you're usually still pressing movement keys, and the recap's "any
   key skips" wait took those as a skip, so a canned eulogy replaced the real
   one. On quitting nobody's pressing anything.
2. It reacts to few events (first kill per kind, vampire/lich kills, close
   calls, vaults, amulets) and never to level-ups, big hits or quiet stretches.

## Changes

- **Rename** MAUSOLEUM.EXE → **Dungeon AI** (display name, prompt persona,
  help, options, README, prompts file name). Same voice.
- **Eulogy wait:** only Esc or Enter skips it; other keys are ignored.
- **More events** (logged by the rules as plain data):
  - `level` (level-up), already logged: now gets a quip.
  - `big_hit`: one blow takes at least a third of your max HP (new event).
  - `unlock`: a locked side room opened (new event; vaults stay `vault`).
  - `pickup` of a whetstone or charm (new event).
- **Quiet-stretch remarks:** if nothing's been said for `AMBIENT_GAP = 60`
  turns, one remark about the current situation (HP, what's in view, the
  depth), built only from visible facts.
- `QUIP_GAP` 30 → 20 for event quips. Major events (vault, amulet, big hit)
  still skip the wait.
- Tests: new events logged from real actions; event texts; the eulogy wait
  ignores movement keys and Esc skips it; the ambient remark fires after the
  gap and uses only visible facts; the name appears as "Dungeon AI".
