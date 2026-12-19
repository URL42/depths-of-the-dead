"""The main loop: menus, prompts and turn handling that tie rules, screens
and storage together. `main()` is the entry point.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time

from .music import Player, track_for
from .narrator import (
    MAJOR,
    NAME,
    Narrator,
    canned_eulogy,
    canned_line,
    event_text,
    load_config,
    recap_with_eulogy,
    wrap,
)
from .progress import perk_offer, take_perk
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
    RECAP_WIDTH,
    WAIT_KEYS,
    Terminal,
    box_lines,
    class_select_lines,
    help_pages,
    intro_lines,
    options_lines,
    perk_lines,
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


def narrator_on(game, narrator):
    return narrator is not None and game.settings.get('narrator', True)


def say_narrator(game, text):
    """A narrator line in the message area: name first, at most 2 lines."""
    for line in wrap(text, W - 1, NAME + ': ')[:2]:
        game.say(line, 'narrator')


def deliver(game, narrator):
    """Show whatever the narrator has finished saying."""
    for tag, text in narrator.poll():
        if tag in ('quip', 'level', 'ask') and narrator_on(game, narrator):
            say_narrator(game, text)


def narrate_events(game, narrator, start, killed, speak=True):
    """Ask for quips about log events from index `start` on. Returns the
    new start. `killed` is the set of kinds killed so far (updated). With
    speak=False it only catches up, so switching the narrator back on
    later doesn't replay old events. narrator may be None (no model): then
    achievements still get a canned cheer."""
    cheered = False
    for e in game.log[start:]:
        first = e['what'] == 'kill' and e['kind'] not in killed
        if e['what'] == 'kill':
            killed.add(e['kind'])
        if not speak:
            continue
        if e['what'] == 'depth':
            if narrator is not None:
                narrator.level_intro(game)
            continue
        text = event_text(e, first)
        asked = text and narrator is not None and narrator.quip(
            game.turns, text, game, major=e['what'] in MAJOR)
        if e['what'] == 'achievement' and not asked and not cheered:
            say_narrator(game, canned_line('canned cheers'))
            cheered = True
    return len(game.log)


def show_boxes(game, term):
    """The loot-box screen, after boxes opened on the stairs."""
    cheer = canned_line('canned cheers') \
        if game.settings.get('narrator', True) else None
    term.render_help(box_lines(game.opened, cheer))
    term.wait_key()
    game.opened = []
    sys.stdout.write('\x1b[2J')


def pick_perks(game, term):
    """One pick screen per waiting level-up: 1, 2 or 3, no skipping."""
    while game.perk_picks:
        offer = perk_offer(game)
        term.render_help(perk_lines(game, offer))
        k = term.wait_key(allowed={str(i + 1) for i in range(len(offer))})
        take_perk(game, offer[int(k) - 1])
    sys.stdout.write('\x1b[2J')


def ask_flow(game, term, narrator):
    """/ : type a question, wait for the Dungeon AI's answer, show it."""
    if not narrator_on(game, narrator):
        game.say("The Dungeon AI is offline (narrator off, or not set up).")
        return
    question = term.read_line([NAME, '', 'Ask anything. It only knows what '
                               'you can see.', 'Enter sends, Esc cancels.',
                               ''])
    if not question:
        return
    narrator.reset()                     # an old answer can't turn up now
    narrator.ask(question, game, '\n'.join(sum(help_pages(game), [])))
    term.render_help([NAME, '', 'You asked: ' + question[:W - 14], '',
                      'The Dungeon AI is thinking... (Esc gives up)'])
    deadline = time.monotonic() + narrator.long_timeout() + 2
    answer = None
    while answer is None and time.monotonic() < deadline:
        for tag, text in narrator.poll():
            if tag == 'ask':
                answer = text
            elif tag in ('quip', 'level'):
                say_narrator(game, text)
        if answer is None:
            k = term.get_key()
            if k == 'esc':
                return
            if k is None:
                time.sleep(0.03)         # Windows get_key doesn't wait
    answer = answer or "...static. The Dungeon AI isn't answering right now."
    term.render_help([NAME, ''] + wrap('You asked: ' + question, W - 2)
                     + [''] + wrap(answer, W - 2) + ['', 'Any key returns.'])
    term.wait_key()


def play(game, term, seeded=False, narrator=None, music=None):
    """Run turns until the run ends. Returns 'won', 'died', 'quit' or
    'saved'. music: a music.Player, kept on the track for the moment."""
    log_seen = len(game.log)
    killed = {e['kind'] for e in game.log if e['what'] == 'kill'}
    if narrator is not None:
        narrator.reset()                 # nothing from an earlier run
    if narrator_on(game, narrator):
        narrator.warm_up()
        narrator.level_intro(game)
    while True:
        if narrator is not None:
            deliver(game, narrator)
        if music is not None:
            music.play(track_for(game, music.current), game.settings)
        if game.perk_picks and game.hp > 0:   # before your next turn
            pick_perks(game, term)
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
        if key == '/':
            ask_flow(game, term, narrator)
            sys.stdout.write('\x1b[2J')
            continue
        if key == 'o':
            options_menu(game.settings, term, game.set_setting,
                         option_notes(narrator, music), music)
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
        if game.opened:
            term.render(game)
            show_boxes(game, term)
        if len(game.log) > log_seen:
            log_seen = narrate_events(game, narrator, log_seen, killed,
                                      game.settings.get('narrator', True))
        if acted and narrator_on(game, narrator):
            narrator.ambient(game.turns, game)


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
        current = load_settings()        # sound is per player, not per run
        for key in ('music', 'volume'):
            game.settings[key] = current[key]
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


def option_notes(narrator, music):
    """Option descriptions to replace when a feature can't work here."""
    notes = {}
    if not narrator:
        notes['narrator'] = 'not set up (see the README)'
    if music is not None and music.kind is None:
        notes['music'] = 'no audio player found'
    return notes or None


def options_menu(settings, term, apply=None, notes=None, music=None):
    """Change settings; each change is saved. In a game, `apply` (the
    game's set_setting) makes it take effect at once. Music and volume
    changes reach the music player at once too."""
    cursor = 0
    while True:
        term.render_help(options_lines(settings, cursor, notes))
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
            if music is not None:
                music.play(music.current, settings)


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


def get_eulogy(game, term, narrator, lines):
    """The Dungeon AI's eulogy: from the model if it answers in time, else a
    canned line. None if the narrator is switched off. Only Esc or Enter
    skips the wait: you're often still pressing movement keys as you die."""
    if not game.settings.get('narrator', True):
        return None
    if narrator is not None:
        narrator.reset()                 # drop leftover quips from the run
        narrator.eulogy(lines)
        term.render_recap(lines, [NAME + ' is composing your obituary...',
                                  'Esc or Enter skips.'])
        deadline = time.monotonic() + narrator.long_timeout() + 2
        while time.monotonic() < deadline:
            for tag, text in narrator.poll():
                if tag == 'eulogy':
                    return text
            k = term.get_key()
            if k in ('esc', '\n', '\r'):
                break
            if k is None:
                time.sleep(0.03)
    return canned_eulogy() or None


def game_over(game, term, outcome, seeded, narrator=None, music=None):
    """Record the run, show the summary. Returns True to play again. The
    music stops: the silence after it cuts out is the death knell."""
    if music is not None:
        music.stop()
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
    if game.practice:                    # a --depth run never makes the table
        table, rank, error = read_scores(), None, None
    else:
        table, rank, error = record_run(entry)
    lines = recap_lines(game, cause, entry['date'])
    term.drain()
    eulogy = get_eulogy(game, term, narrator, lines)
    if eulogy:
        lines = recap_with_eulogy(lines, eulogy, RECAP_WIDTH)
    path, recap_error = save_recap(lines, game.seed)
    term.drain()
    footer = ['Could not save the recap: %s' % recap_error if recap_error
              else 'Saved to %s' % tidy_path(path),
              'Any key: high scores']
    term.render_recap(lines, footer)
    term.wait_key()
    term.render_summary(entry, table, rank, error)
    return term.wait_key(allowed={'r', 'q'}) == 'r'


def read_scores():
    """The high-score table, or an empty one if it can't be read."""
    try:
        return load_scores()
    except OSError:
        return []


def run_games(term, args, settings, cls, game=None, seeded=False,
              narrator=None, music=None):
    """Play runs until the player stops (r on the game-over screen plays
    again with the same class). Starts with `game` if given (a loaded
    save). Returns the settings, which options may have changed."""
    while True:
        if game is None:
            seeded = args.seed is not None
            seed = args.seed if seeded else random.randrange(1, 10 ** 6)
            game = Game(seed, settings, cls, args.depth)
        sys.stdout.write('\x1b[?25l\x1b[2J')
        sys.stdout.flush()
        outcome = play(game, term, seeded, narrator, music)
        stop = outcome == 'saved' or \
            not game_over(game, term, outcome, seeded, narrator, music)
        # In-game option changes were saved to the settings file; a loaded
        # save's own settings stay with that save.
        settings = load_settings()
        if stop:
            return settings
        game = None


def make_narrator():
    """The Dungeon AI if ~/.depths_narrator.json is set up, else None."""
    config = load_config()
    if config is None:
        return None
    try:
        return Narrator(config)
    except (OSError, KeyError, ValueError):   # prompts file missing/broken
        return None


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


def depth_arg(text):
    """argparse type for --depth: a practice start, 1 to 99."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('depth must be a whole number')
    if not 1 <= n <= 99:
        raise argparse.ArgumentTypeError('depth must be 1 to 99')
    return n


def main():
    ap = argparse.ArgumentParser(
        description='Depths of the Dead, a terminal roguelike.')
    ap.add_argument('--seed', type=seed_arg, metavar='1-999999',
                    help='play a specific dungeon (scored as a seeded run)')
    ap.add_argument('--depth', type=depth_arg, default=1, metavar='1-99',
                    help='start on this depth, for testing (not scored)')
    args = ap.parse_args()
    problem = terminal_problem()
    if problem:
        sys.exit('Depths of the Dead ' + problem)

    settings = load_settings()
    narrator = make_narrator()
    music = Player()
    music.prebuild()
    term = Terminal()
    try:
        while True:                      # the title screen
            music.play('title', settings)
            term.render_title()
            k = term.wait_key()
            if k in ('q', 'esc'):
                return
            if k == 'h':
                table = read_scores()
                term.render_help(['HIGH SCORES', '']
                                 + scores_lines(table)
                                 + ['', '* seeded  + custom settings',
                                    '', 'Any key returns.'])
                term.wait_key()
                continue
            if k == 'o':
                options_menu(settings, term, notes=option_notes(narrator, music),
                             music=music)
                continue
            if k == 'c':
                loaded = continue_menu(term)
                if loaded:
                    game, was_seeded = loaded
                    settings = run_games(term, args, settings, game.cls,
                                         game, was_seeded, narrator, music)
                continue
            if k != 'n':
                continue
            cls = choose_class(term)
            if cls is None:
                continue
            term.render_help(intro_lines(cls))
            term.wait_key()
            settings = run_games(term, args, settings, cls,
                                 narrator=narrator, music=music)
    except KeyboardInterrupt:
        pass
    finally:
        music.stop()
        term.close()
