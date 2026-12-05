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
