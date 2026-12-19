"""Files: the high-score table and saved settings (JSON in your home folder).

Paths are looked up at call time, never at import time.
"""
from __future__ import annotations

import json
import os
import time

from .rules import DEFAULT_SETTINGS, SAVE_VERSION, valid_setting

# ----------------------------------------------------------------------------
# High scores (file I/O lives here, never in Game)
# ----------------------------------------------------------------------------

def score_file():
    """~/.depths_scores.json, looked up at call time so tests (and a changed
    HOME) never touch the real file by accident."""
    return os.path.join(os.path.expanduser('~'), '.depths_scores.json')


MAX_SCORES = 10
_ENTRY_INTS = ('score', 'depth', 'level', 'kills', 'seed')


def make_entry(game, cause, seeded):
    return {'score': game.score, 'depth': game.depth, 'level': game.level,
            'kills': game.kills, 'cause': cause, 'seed': game.seed,
            'seeded': seeded, 'custom': game.custom, 'cls': game.cls,
            'practice': game.practice,
            'date': time.strftime('%Y-%m-%d')}


def insert_score(table, entry):
    """Return (top-10 table with entry added, entry's 0-based rank or None).

    Ties rank below older runs, since sorted() is stable and the new entry
    goes in last.
    """
    new = sorted(table + [entry], key=lambda e: e['score'],
                 reverse=True)[:MAX_SCORES]
    for i, e in enumerate(new):
        if e is entry:
            return new, i
    return new, None


def load_scores(path=None):
    """Read the table. Missing file: empty. Corrupt file: moved to .bak.

    Any other OSError (e.g. no permission) propagates: the file may be fine,
    so it must not be renamed or overwritten.
    """
    path = path or score_file()
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError('score file is not a list')
    except FileNotFoundError:
        return []
    except ValueError:   # bad JSON or bad UTF-8: the file really is corrupt
        try:
            os.replace(path, path + '.bak')
        except OSError:
            pass
        return []
    return [e for e in data if isinstance(e, dict)
            and all(isinstance(e.get(k), int) for k in _ENTRY_INTS)]


def save_scores(table, path=None):
    """Write via a temp file + os.replace, so a crash can't leave half a file."""
    path = path or score_file()
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(table, f, indent=1)
    os.replace(tmp, path)


def settings_file():
    return os.path.join(os.path.expanduser('~'), '.depths_settings.json')


def load_settings(path=None):
    """Saved settings over the defaults. Unknown keys and bad values are
    ignored; a missing, unreadable or corrupt file gives the defaults."""
    path = path or settings_file()
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(data, dict):
        for k, v in data.items():
            if valid_setting(k, v):
                settings[k] = v
    return settings


def save_settings(settings, path=None):
    """Atomic write, like save_scores. Returns an error message or None."""
    path = path or settings_file()
    try:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=1)
        os.replace(tmp, path)
    except OSError as e:
        return str(e)
    return None


def record_run(entry, path=None):
    """Load, insert, save. Returns (table, rank, error message or None).

    If the file can't be read, nothing is saved, so it can't be clobbered.
    """
    path = path or score_file()
    try:
        old = load_scores(path)
    except OSError as e:
        table, rank = insert_score([], entry)
        return table, rank, 'could not read: %s' % e
    table, rank = insert_score(old, entry)
    try:
        save_scores(table, path)
    except OSError as e:
        return table, rank, str(e)
    return table, rank, None


def runs_dir():
    return os.path.join(os.path.expanduser('~'), '.depths_runs')


def save_recap(lines, seed, path_dir=None):
    """Write a run recap to ~/.depths_runs/<date-time>-<seed>.txt.
    Returns (path, error message or None)."""
    path_dir = path_dir or runs_dir()
    name = '%s-%d.txt' % (time.strftime('%Y-%m-%d-%H%M%S'), seed)
    path = os.path.join(path_dir, name)
    try:
        os.makedirs(path_dir, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    except OSError as e:
        return path, str(e)
    return path, None


SAVE_SLOTS = 3


def saves_dir():
    return os.path.join(os.path.expanduser('~'), '.depths_saves')


def slot_path(n, path_dir=None):
    return os.path.join(path_dir or saves_dir(), 'slot%d.json' % n)


def write_slot(n, data, summary, path_dir=None):
    """Save a game to slot n (1-3), atomically. Returns an error or None."""
    path = slot_path(n, path_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump({'summary': summary, 'save': data}, f)
        os.replace(path + '.tmp', path)
    except (OSError, TypeError, ValueError, AssertionError) as e:
        try:
            os.remove(path + '.tmp')
        except OSError:
            pass
        return str(e) or type(e).__name__
    return None


def slot_summaries(path_dir=None):
    """For each slot: its summary dict, None if empty, or 'unreadable'."""
    out = []
    for n in range(1, SAVE_SLOTS + 1):
        try:
            with open(slot_path(n, path_dir), encoding='utf-8') as f:
                data = json.load(f)
            summary = data['summary']
            # an old/other-version save is listed as unreadable up front
            if not isinstance(summary, dict) or \
                    data['save']['state']['version'] != SAVE_VERSION:
                raise ValueError
            out.append(summary)
        except FileNotFoundError:
            out.append(None)
        except (OSError, ValueError, KeyError, TypeError):
            out.append('unreadable')
    return out


def read_slot(n, path_dir=None):
    """The saved game data in slot n. Raises OSError/ValueError if it
    can't be read. Doesn't delete it: see delete_slot."""
    with open(slot_path(n, path_dir), encoding='utf-8') as f:
        return json.load(f)['save']


def delete_slot(n, path_dir=None):
    """Remove a slot. Returns an error message or None (never raises)."""
    try:
        os.remove(slot_path(n, path_dir))
    except FileNotFoundError:
        pass
    except OSError as e:
        return str(e)
    return None
