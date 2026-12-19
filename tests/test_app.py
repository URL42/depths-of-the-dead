"""App flows driven by a fake terminal that replays scripted keys."""
from __future__ import annotations

from depths.app import choose_class, continue_menu, play, save_menu
from depths.rules import Game
from depths.storage import slot_summaries


class FakeTerm:
    def __init__(self, keys):
        self.keys = list(keys)
        self.screens = []

    def wait_key(self, allowed=None):
        while self.keys:
            k = self.keys.pop(0)
            if allowed is None or k in allowed:
                return k
        raise AssertionError('ran out of scripted keys')

    def render_help(self, lines):
        self.screens.append(lines)

    def render(self, game, look=None):
        pass

    def get_key(self):
        return self.keys.pop(0) if self.keys else 'q'


def test_save_then_continue_consumes_the_slot():
    g = Game(9, cls='scout')
    g.score, g.depth = 321, 4
    assert save_menu(g, FakeTerm(['2']), seeded=False) is True
    summary = slot_summaries()[1]
    assert summary['name'] == 'Scout' and summary['score'] == 321
    loaded, seeded = continue_menu(FakeTerm(['1', '2']))  # 1 is empty: ignored
    assert loaded.score == 321 and loaded.cls == 'scout' and seeded is False
    assert slot_summaries() == [None, None, None], 'loading must consume it'
    assert continue_menu(FakeTerm(['esc'])) is None


def test_unreadable_slot_never_crashes_continue():
    import os

    from depths.storage import saves_dir, write_slot
    write_slot(1, {'state': {'version': 999}}, {'name': 'Rogue'})
    assert continue_menu(FakeTerm(['1', 'esc'])) is None
    assert os.path.exists(os.path.join(saves_dir(), 'slot1.json')), \
        'a save that failed to load must not be deleted'


def test_quit_prompt_keys():
    g = Game(1, cls='warrior')
    assert play(g, FakeTerm(['q', 'x', 'q', 'q'])) == 'quit'
    assert any('Back into the dark' in text for text, _ in g.msgs)
    g = Game(1, cls='warrior')
    assert play(g, FakeTerm(['q', 's', '3'])) == 'saved'
    assert slot_summaries()[2]['name'] == 'Warrior'


def test_class_select_keys():
    assert choose_class(FakeTerm(['esc'])) is None
    assert choose_class(FakeTerm(['j', 'j', '\r'])) == 'scout'
    assert choose_class(FakeTerm(['k', '\r'])) == 'scout'
    assert choose_class(FakeTerm(['2', ' '])) == 'rogue'


def test_narrator_lines_reach_the_message_area():
    from depths.app import deliver, narrate_events, say_narrator
    from depths.narrator import NAME, Narrator

    class Instant:
        def __init__(self):
            self.asked = []

        def __call__(self, url, headers, body, timeout):
            self.asked.append(body['messages'][1]['content'])
            return {'choices': [{'message': {'content': 'Delicious.'}}]}

    g = Game(1, cls='rogue')
    say_narrator(g, 'word ' * 60)
    assert g.msgs[-1][1] == 'narrator' and g.msgs[-2][0].startswith(NAME)
    stub = Instant()
    n = Narrator({'base_url': 'http://x/v1', 'model': 'm', 'timeout': 1},
                 transport=stub)
    g.log_event('vault')
    narrate_events(g, n, 0, set())
    import time
    for _ in range(100):
        deliver(g, n)
        if g.msgs[-1][0] == NAME + ': Delicious.':
            break
        time.sleep(0.01)
    assert g.msgs[-1] == (NAME + ': Delicious.', 'narrator')
    assert 'vault' in stub.asked[0]
    g.settings['narrator'] = False             # switched off: nothing shown
    g.log_event('amulet', count=1)
    n.quip(999, 'x', g, major=True)
    time.sleep(0.1)
    deliver(g, n)
    assert g.msgs[-1] == (NAME + ': Delicious.', 'narrator')


class Answers:
    """Stub transport: replies 'answer to <question>' for asks."""
    def __call__(self, url, headers, body, timeout):
        user = body['messages'][-1]['content']
        q = user.rsplit('Their question: ', 1)[-1].split('\n')[0] \
            if 'Their question' in user else 'other'
        import time
        time.sleep(0.05)
        return {'choices': [{'message': {'content': 'Answer to %s.' % q}}]}


def _narrator(transport):
    from depths.narrator import Narrator
    return Narrator({'base_url': 'http://x/v1', 'model': 'm', 'timeout': 1},
                    transport=transport)


class LineTerm(FakeTerm):
    def __init__(self, lines, keys=()):
        super().__init__(keys)
        self.lines = list(lines)

    def read_line(self, header, limit=100):
        return self.lines.pop(0)

    def get_key(self):
        return self.keys.pop(0) if self.keys else None


def test_ask_flow_shows_the_answer_to_this_question():
    from depths.app import ask_flow
    n = _narrator(Answers())
    g = Game(1, cls='rogue')
    term = LineTerm(['first?'], keys=['esc'])     # give up on the first
    ask_flow(g, term, n)
    term = LineTerm(['second?'], keys=[])
    term.keys = []
    term.wait_key = lambda allowed=None: ' '
    ask_flow(g, term, n)
    answer = term.screens[-1]
    assert any('Answer to second?' in line for line in answer), answer
    assert not any('first' in line for line in answer if 'Answer' in line)


def test_narrate_events_first_kills_and_catch_up():
    from depths.app import narrate_events

    class Count:
        def __init__(self):
            self.quips, self.intros = [], 0

        def quip(self, turn, text, game, major=False):
            self.quips.append(text)

        def level_intro(self, game):
            self.intros += 1

    g = Game(1)
    c = Count()
    for kind in ('orc', 'orc', 'rat', 'wraith'):
        g.log_event('kill', kind=kind)
    g.log_event('depth')
    killed = set()
    start = narrate_events(g, c, 0, killed)
    c.quips = [q for q in c.quips if 'achievement' not in q]
    assert c.quips == ['the player killed their first orc',
                       'the player killed their first wraith'] and c.intros == 1
    for _ in range(3):                       # narrator off: only catch up
        g.log_event('depth')
    start = narrate_events(g, c, start, killed, speak=False)
    assert c.intros == 1 and start == len(g.log), 'replayed old events'


def test_get_eulogy_skip_and_off():
    from depths.app import get_eulogy

    def never(url, headers, body, timeout):
        import time
        time.sleep(2)
        raise OSError('slow')

    g = Game(1)
    term = LineTerm([], keys=['l', 'l', 'esc'])   # moves ignored, Esc skips
    term.render_recap = lambda lines, footer: None
    import time
    t = time.monotonic()
    text = get_eulogy(g, term, _narrator(never), ['Highlights'])
    assert time.monotonic() - t < 1 and text, 'skip should fall back to canned'
    g.settings['narrator'] = False
    assert get_eulogy(g, term, None, ['x']) is None


def test_get_eulogy_ignores_movement_keys():
    # Dying mid-fight, you're still pressing keys: they must not skip it.
    from depths.app import get_eulogy

    def slowish(url, headers, body, timeout):
        import time
        time.sleep(0.3)
        return {'choices': [{'message': {'content': 'You died nobly-ish.'}}]}

    g = Game(1)
    term = LineTerm([], keys=['l', 'l', 'j'])
    term.render_recap = lambda lines, footer: None
    assert get_eulogy(g, term, _narrator(slowish), ['x']) == \
        'You died nobly-ish.', 'a movement key skipped the eulogy'
    assert term.keys == [], 'the keys should have been read and ignored'


def test_major_events_route_through_narrate_events():
    from depths.app import narrate_events

    class Spy:
        def __init__(self):
            self.calls = []

        def quip(self, turn, text, game, major=False):
            self.calls.append((text, major))

        def level_intro(self, game):
            pass

    g = Game(1)
    g.log_event('level', level=2)
    g.log_event('big_hit', kind='orc', dmg=9)
    g.log_event('unlock')
    spy = Spy()
    narrate_events(g, spy, 0, set())
    spy.calls = [c for c in spy.calls if 'achievement' not in c[0]]
    assert [m for _, m in spy.calls] == [False, True, False]
    assert 'level 2' in spy.calls[0][0] and 'orc' in spy.calls[1][0]


def test_box_screen_shows_after_the_stairs():
    g = Game(3, cls='warrior')
    g.boxes = ['bronze', 'gold']
    sx, sy = g.px + 1, g.py
    g.tiles[sy][sx] = '>'
    g.monsters = [m for m in g.monsters if (m['x'], m['y']) != (sx, sy)]
    term = FakeTerm(['l', ' ', 'q', 'q'])     # step on >, dismiss, quit
    assert play(g, term) == 'quit'
    boxes = [s for s in term.screens if s and s[0] == 'LOOT BOXES!']
    assert len(boxes) == 1 and any(x.startswith('GOLD BOX') for x in boxes[0])
    assert g.depth == 2 and not g.opened and not g.boxes


def test_loaded_save_follows_your_music_settings():
    """Music and Volume belong to the player, not to the saved run."""
    from depths.storage import load_settings, save_settings
    g = Game(3, cls='warrior')
    g.settings.update(music=True, volume='high')
    assert save_menu(g, FakeTerm(['1']), seeded=False) is True
    save_settings(dict(load_settings(), music=False, volume='low'))
    loaded, _ = continue_menu(FakeTerm(['1']))
    assert loaded.settings['music'] is False
    assert loaded.settings['volume'] == 'low'


def test_practice_run_never_reaches_the_high_scores():
    from depths.app import game_over
    from depths.storage import load_scores

    class Term(FakeTerm):
        def drain(self):
            pass

        def render_recap(self, lines, footer):
            pass

        def render_summary(self, entry, table, rank, error):
            self.summary = (entry, rank)

    g = Game(5, cls='warrior', depth=9)
    g.score, g.hp, g.killer = 500, 0, 'orc'
    term = Term(['x', 'q'])
    assert game_over(g, term, 'quit', seeded=False) is False
    assert load_scores() == []
    assert term.summary[0]['practice'] and term.summary[1] is None


def test_level_up_asks_for_perks_before_the_next_turn():
    g = Game(3, cls='warrior')
    g.gain_xp(g.xp_next + 20)                 # two level-ups at once
    assert g.perk_picks == 2
    term = FakeTerm(['x', '2', '1', 'q', 'q'])  # x isn't a choice: ignored
    assert play(g, term) == 'quit'
    picks = [s for s in term.screens if s and s[0].startswith('LEVEL')]
    assert len(picks) == 2 and g.perk_picks == 0 and len(g.perks) == 2
