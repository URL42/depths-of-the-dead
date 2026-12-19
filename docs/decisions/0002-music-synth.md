# ADR-0002: Music is synthesized by the game and played by the OS player

Status: accepted
Date: 2026-12-17   Plan: `docs/plans/2026-12-17-music.md`

## Context
The user wants MIDI-style background music. R2 says the runtime is the
standard library only. Python's stdlib can't play audio on macOS or Linux
(only `winsound` on Windows), and it has no MIDI synthesizer. macOS has
`afplay` built in, but `afplay` can't play `.mid` files.

## Decision
Generate chiptune WAV files with the stdlib (`wave`, `array`) from note
lists in `depths/music.py`, cache them in `~/.depths_music/`, and play them
by running the OS's own audio player (`afplay`, `paplay`/`aplay`) or
`winsound`, if one exists. If none does, the game is silent.

## Rules this changes
- Changes R2 to: the runtime uses the Python standard library only. It may
  call an audio player program that ships with the OS, if one is present.
- Adds R10: sound is optional. With music off, no player, or a player that
  fails, the game plays exactly the same.

## Options considered
| Option | Why not |
|---|---|
| A Python audio package (pygame, simpleaudio) | Breaks R2; a native dependency for a terminal game |
| Write `.mid` files and play them | No built-in MIDI player on macOS; would need FluidSynth plus a soundfont |
| Ship pre-rendered audio files | Bloats the repo; songs couldn't be tweaked as code |
| Terminal bell melodies | One pitch only |

## Consequences
Songs are code: easy to edit and review, and the cache rebuilds what
changed. The first run builds the tracks in the background, which takes a
few seconds of CPU. We now own a subprocess, which must always be stopped
(track change, quit, crash). Linux and Windows playback is best effort.
