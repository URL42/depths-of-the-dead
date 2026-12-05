"""The main loop: menus, prompts and turn handling that tie rules, screens
and storage together. `main()` is the entry point.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time

from .rules import (
    CLASSES,
    SETTING_CHOICES,
    VIEW_H,
    Game,
    H,
    W,
    game_from_dict,
    game_to_dict,
    with_article,
)
from .screens import (
    MOVES,
    OPTIONS,
    WAIT_KEYS,
    Terminal,
    class_select_lines,
    help_pages,
    intro_lines,
    options_lines,
    recap_lines,
    scores_lines,
    slot_lines,
)
from .storage import (
    delete_slot,
    load_scores,
    load_settings,
    make_entry,
    read_slot,
    record_run,
    save_recap,
    save_settings,
    slot_summaries,
    write_slot,
)

# ----------------------------------------------------------------------------
# Main game loop
# ----------------------------------------------------------------------------

# render() draws VIEW_H map rows, a blank, 2 messages, a blank and 2 status
# lines; its trailing newline leaves the cursor on row VIEW_H + 7. One spare.
# With fewer rows the terminal scrolls and every home-cursor redraw lands in
# the wrong place. The help and game-over screens fit in the same space.
NEED_COLS, NEED_ROWS = W, VIEW_H + 8


def terminal_problem():
    """Return a reason the game can't draw here, or None if it can."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return 'needs an interactive terminal (stdin/stdout is not a TTY).'
    import shutil
    cols, rows = shutil.get_terminal_size()
    if cols < NEED_COLS or rows < NEED_ROWS:
        return ('terminal is %dx%d, needs at least %dx%d. Enlarge the window '
                'or shrink the font (Cmd/Ctrl -).'
                % (cols, rows, NEED_COLS, NEED_ROWS))
    return None


def play(game, term, seeded=False):
    """Run turns until the run ends. Returns 'won', 'died', 'quit' or
    'saved'."""
    while True:
        term.render(game)
        if game.escaped:
            return 'won'
        if game.hp <= 0:
            return 'died'
        key = term.get_key()
        if key is None:
            time.sleep(0.03)
            continue
        if key == 'q':
            game.say("s save & quit   q quit, no save   other: keep playing",
                     'warn')
            term.render(game)
            k = term.wait_key()
            if k == 'q':
                return 'quit'
            if k == 's' and save_menu(game, term, seeded):
                return 'saved'
            sys.stdout.write('\x1b[2J')
            game.say("Back into the dark.")
            continue
        if key == '?':
            for page in help_pages(game):
                term.render_help(page)
                term.wait_key()
            sys.stdout.write('\x1b[2J')
            continue
        if key == 'x':
            look_mode(game, term)
            continue
        if key == 'm':
            term.render_overview(game)
            term.wait_key()
            continue
        if key == 'e':
            escape_prompt(game, term)
            continue
        if key == 'o':
            options_menu(game.settings, term, game.set_setting)
            sys.stdout.write('\x1b[2J')
            continue
        acted = False
        if key == 'c':
            acted = close_prompt(game, term)
        elif key == 't':
            acted = throw_prompt(game, term)
        elif key in MOVES:
            acted = game.try_move(*MOVES[key])
        elif key == 'd':
            acted = game.drink()
        elif key == 'a':
            acted = ability_prompt(game, term)
        elif key in WAIT_KEYS:
            acted = game.wait()
        if acted:
            game.end_turn()


def escape_prompt(game, term):
    """Confirm, then escape. A stray e can't end a run."""
    if game.amulets == 0:
        game.escape()   # says you need an amulet
        return
    game.say("Escape with %d amulet%s? Score x%d (y/n)"
             % (game.amulets, '' if game.amulets == 1 else 's', game.amulets),
             'warn')
    term.render(game)
    if term.wait_key() in ('y', 'Y'):
        game.escape()
    else:
        game.say("You stay in the depths.")


def close_prompt(game, term):
    """Ask for a direction and close the door there. True if a turn was used."""
    game.say("Close which door? Direction key, or any other key to cancel.")
    term.render(game)
    k = term.wait_key()
    if k in MOVES:
        return game.close_door(*MOVES[k])
    game.say("Never mind.")
    return False


def save_menu(game, term, seeded):
    """Pick a slot and save. True if saved (the run then ends for now)."""
    while True:
        term.render_help(slot_lines(slot_summaries(),
                                    'SAVE AND QUIT: pick a slot'))
        k = term.wait_key()
        if k in ('esc', 'q'):
            return False
        if k in ('1', '2', '3'):
            summary = {'name': CLASSES[game.cls]['name'] if game.cls
                       else 'Adventurer', 'depth': game.depth,
                       'level': game.level, 'score': game.score,
                       'date': time.strftime('%Y-%m-%d %H:%M')}
            error = write_slot(int(k), {'state': game_to_dict(game),
                                        'seeded': seeded}, summary)
            if error:
                game.say("Couldn't save: %s" % error[:40], 'hurt')
                return False
            return True


def continue_menu(term):
    """Pick a saved game. Loading consumes the slot. Returns (game, seeded)
    or None."""
    while True:
        summaries = slot_summaries()
        term.render_help(slot_lines(summaries, 'CONTINUE: pick a saved game'))
        k = term.wait_key()
        if k in ('esc', 'q'):
            return None
        if k not in ('1', '2', '3') or not isinstance(summaries[int(k) - 1],
                                                      dict):
            continue
        n = int(k)
        try:
            data = read_slot(n)
            game = game_from_dict(data['state'])
            seeded = bool(data.get('seeded'))
        except (OSError, ValueError, KeyError, TypeError):
            continue                     # shows as unreadable; never crashes
        delete_slot(n)                   # consumed: no reloading a bad fight
        game.say("Welcome back. The dead remember you.", 'warn')
        return game, seeded


def ability_prompt(game, term):
    """Use the class ability; Shield Bash asks for a direction first."""
    if game.ability == 'bash' and not game.ability_wait():
        game.say("Bash which way? Direction key, or any other key to cancel.")
        term.render(game)
        k = term.wait_key()
        if k in MOVES:
            return game.use_ability(*MOVES[k])
        game.say("Never mind.")
        return False
    return game.use_ability()


def choose_class(term):
    """The class-select screen. Returns a class key, or None to go back."""
    keys = list(CLASSES)
    cursor = 0
    while True:
        term.render_help(class_select_lines(cursor))
        k = term.wait_key()
        if k in ('esc', 'q'):
            return None
        if k in ('j', 'down'):
            cursor = (cursor + 1) % len(keys)
        elif k in ('k', 'up'):
            cursor = (cursor - 1) % len(keys)
        elif k in ('1', '2', '3'):
            cursor = int(k) - 1
        elif k in ('\n', '\r', ' '):
            return keys[cursor]


def throw_prompt(game, term):
    """Ask for a direction and throw. Returns True if a turn was used."""
    if game.daggers == 0:
        game.say("You have no daggers.")
        return False
    game.say("Throw which way? Direction key, or any other key to cancel.")
    term.render(game)
    k = term.wait_key()
    if k in MOVES:
        return game.throw(*MOVES[k])
    game.say("Never mind.")
    return False


def options_menu(settings, term, apply=None):
    """Change settings; each change is saved. In a game, `apply` (the
    game's set_setting) makes it take effect at once."""
    cursor = 0
    while True:
        term.render_options(options_lines(settings, cursor))
        k = term.wait_key()
        if k in ('o', 'q', 'esc'):
            return
        if k in ('j', 'down'):
            cursor = (cursor + 1) % len(OPTIONS)
        elif k in ('k', 'up'):
            cursor = (cursor - 1) % len(OPTIONS)
        elif k in ('h', 'left', 'l', 'right', ' ', '\n', '\r'):
            key = OPTIONS[cursor][0]
            choices = SETTING_CHOICES[key]
            step = -1 if k in ('h', 'left') else 1
            new = choices[(choices.index(settings[key]) + step) % len(choices)]
            if apply:
                apply(key, new)
            else:
                settings[key] = new
            save_settings(settings)


def look_mode(game, term):
    """Move a cursor over the map and describe tiles. Uses no turn."""
    x, y = game.px, game.py
    while True:
        term.render(game, look=(x, y))
        k = term.wait_key()
        if k in MOVES:
            dx, dy = MOVES[k]
            x = min(W - 1, max(0, x + dx))
            y = min(H - 1, max(0, y + dy))   # the view follows the cursor
        elif k in ('x', '\n', '\r', 'q', 'esc'):
            return


def tidy_path(path):
    """~/... for paths under your home folder, the full path otherwise."""
    home = os.path.expanduser('~')
    if path.startswith(home + os.sep):
        return '~' + path[len(home):]
    return path


def game_over(game, term, outcome, seeded):
    """Record the run, show the summary. Returns True to play again."""
    if outcome == 'won':
        cause = 'escaped, %d amulet%s' % (
            game.amulets, '' if game.amulets == 1 else 's')
        time.sleep(0.8)
    elif outcome == 'died':
        cause = 'killed by ' + with_article(game.killer or 'monster')
        time.sleep(0.8)   # let the final blow show before the screen changes
    elif game.score > 0:
        cause = 'quit'
    else:
        return False      # quit before scoring anything: not worth a record
    entry = make_entry(game, cause, seeded)
    table, rank, error = record_run(entry)
    lines = recap_lines(game, cause, entry['date'])
    path, recap_error = save_recap(lines, game.seed)
    term.drain()
    footer = ['Could not save the recap: %s' % recap_error if recap_error
              else 'Saved to %s' % tidy_path(path),
              'Any key: high scores']
    term.render_recap(lines, footer)
    term.wait_key()
    term.render_summary(entry, table, rank, error)
    return term.wait_key(allowed={'r', 'q'}) == 'r'


def run_games(term, args, settings, cls, game=None, seeded=False):
    """Play runs until the player stops (r on the game-over screen plays
    again with the same class). Starts with `game` if given (a loaded
    save). Returns the settings, which options may have changed."""
    while True:
        if game is None:
            seeded = args.seed is not None
            seed = args.seed if seeded else random.randrange(1, 10 ** 6)
            game = Game(seed, settings, cls)
        sys.stdout.write('\x1b[?25l\x1b[2J')
        sys.stdout.flush()
        outcome = play(game, term, seeded)
        stop = outcome == 'saved' or not game_over(game, term, outcome, seeded)
        # In-game option changes were saved to the settings file; a loaded
        # save's own settings stay with that save.
        settings = load_settings()
        if stop:
            return settings
        game = None


def seed_arg(text):
    """argparse type: random seeds are 1..999999, and the status line is
    sized for that, so --seed is held to the same range."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('not a number: %r' % text)
    if not 1 <= n < 10 ** 6:
        raise argparse.ArgumentTypeError('seed must be 1 to 999999')
    return n


def main():
    ap = argparse.ArgumentParser(
        description='Depths of the Dead, a terminal roguelike.')
    ap.add_argument('--seed', type=seed_arg, metavar='1-999999',
                    help='play a specific dungeon (scored as a seeded run)')
    args = ap.parse_args()
    problem = terminal_problem()
    if problem:
        sys.exit('Depths of the Dead ' + problem)

    settings = load_settings()
    term = Terminal()
    try:
        while True:                      # the title screen
            term.render_title()
            k = term.wait_key()
            if k in ('q', 'esc'):
                return
            if k == 'h':
                try:
                    table = load_scores()
                except OSError:
                    table = []
                term.render_help(['HIGH SCORES', '']
                                 + scores_lines(table)
                                 + ['', '* seeded  + custom settings',
                                    '', 'Any key returns.'])
                term.wait_key()
                continue
            if k == 'o':
                options_menu(settings, term)
                continue
            if k == 'c':
                loaded = continue_menu(term)
                if loaded:
                    game, was_seeded = loaded
                    settings = run_games(term, args, settings, game.cls,
                                         game, was_seeded)
                continue
            if k != 'n':
                continue
            cls = choose_class(term)
            if cls is None:
                continue
            term.render_help(intro_lines(cls))
            term.wait_key()
            settings = run_games(term, args, settings, cls)
    except KeyboardInterrupt:
        pass
    finally:
        term.close()
