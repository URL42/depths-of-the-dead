"""The narrator, with a stub transport: no network in tests."""
from __future__ import annotations

import json
import os
import time

from helpers import _blank_game, _carve_row

from depths.narrator import (
    MAJOR,
    NAME,
    QUIP_CHARS,
    QUIP_GAP,
    Narrator,
    canned_eulogy,
    clean,
    event_text,
    load_config,
    load_prompts,
    recap_with_eulogy,
    visible_facts,
    wrap,
)

CFG = {'base_url': 'http://model.test/v1', 'model': 'm', 'api_key_env': None,
       'timeout': 1}


class Stub:
    """Records requests; answers with `reply`, or raises if it's an error."""
    def __init__(self, reply='Splendid carnage!'):
        self.reply = reply
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, body, timeout))
        if isinstance(self.reply, Exception):
            raise self.reply
        return {'choices': [{'message': {'content': self.reply}}]}


def wait_for(n, tag, seconds=2.0):
    end = time.monotonic() + seconds
    got = []
    while time.monotonic() < end:
        got += n.poll()
        if any(t == tag for t, _ in got):
            return got
        time.sleep(0.01)
    return got


def test_clean():
    assert clean('<think>plan the joke</think> "**Ha!** Die."', 99) == 'Ha! Die.'
    assert clean('He said "run".', 99) == 'He said "run".', 'inner quotes kept'
    assert clean('<think>never closed', 99) == ''
    assert clean('Good line. And then the token limit hit and', 99) == 'Good line.'
    long = 'One sentence here. ' * 20
    out = clean(long, 60)
    assert len(out) <= 60 and out.endswith('.')
    assert clean('word ' * 50, 30).endswith('...')


def test_wrap_and_message_fit():
    lines = wrap('x' * 10 + ' ' + 'y' * 40 + ' ' + 'z' * 40, 63, NAME + ': ')
    assert lines[0].startswith(NAME + ': ') and all(len(ln) <= 63 for ln in lines)
    # a full-length quip fits the two message lines after the name
    quip = clean('blood ' * 60, QUIP_CHARS)
    assert len(wrap(quip, 63, NAME + ': ')) <= 2


def test_load_config(tmp_path):
    p = tmp_path / 'n.json'
    assert load_config(str(p)) is None                 # missing
    p.write_text('{"base_url": "http://x/v1/", "model": "q"}')
    cfg = load_config(str(p))
    assert cfg['base_url'] == 'http://x/v1' and cfg['timeout'] > 0
    p.write_text('{"model": "q"}')
    assert load_config(str(p)) is None                 # no base_url
    p.write_text('not json')
    assert load_config(str(p)) is None
    assert load_config() is None                       # HOME is a temp dir


def test_prompts_file():
    prompts = load_prompts()
    for section in ('system', 'quip', 'level', 'eulogy', 'ask'):
        assert prompts[section], section
    assert len(prompts['canned']) >= 3 and canned_eulogy()


def test_quip_and_rate_limit():
    stub = Stub()
    n = Narrator(CFG, transport=stub)
    g = _blank_game()
    assert n.quip(100, 'the player killed their first orc', g) is True
    got = wait_for(n, 'quip')
    assert ('quip', 'Splendid carnage!') in got
    url, headers, body, timeout = stub.calls[0]
    assert url == 'http://model.test/v1/chat/completions' and body['model'] == 'm'
    assert 'Authorization' not in headers
    assert n.quip(101, 'another orc', g) is False, 'no rate limit'
    assert n.quip(102, 'a vault', g, major=True) is True, 'major moments skip it'
    assert n.quip(102 + QUIP_GAP, 'later', g) is False, 'one already pending'
    wait_for(n, 'quip')
    for _ in range(100):                 # let the worker finish its bookkeeping
        if not n.pending:
            break
        time.sleep(0.01)
    assert n.quip(102 + QUIP_GAP, 'later', g) is True


def test_requests_go_one_at_a_time():
    import threading
    active, peak = [0], [0]
    lock = threading.Lock()

    def slow(url, headers, body, timeout):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return {'choices': [{'message': {'content': 'Ok.'}}]}

    n = Narrator(CFG, transport=slow)
    g = _blank_game()
    n.warm_up()
    n.level_intro(g)
    n.eulogy(['x'])
    n.ask('q?', g, 'rules')
    got = wait_for(n, 'ask', 3)
    assert peak[0] == 1, 'requests overlapped'
    assert {t for t, _ in got} == {'level', 'eulogy', 'ask'}, got


def test_api_key_comes_from_the_named_env_var(monkeypatch):
    monkeypatch.setenv('DEPTHS_TEST_KEY', 'sekrit')
    stub = Stub()
    n = Narrator(dict(CFG, api_key_env='DEPTHS_TEST_KEY'), transport=stub)
    n.level_intro(_blank_game())
    wait_for(n, 'level')
    assert stub.calls[0][1]['Authorization'] == 'Bearer sekrit'


def test_failures_stay_quiet():
    n = Narrator(CFG, transport=Stub(OSError('offline')))
    n.eulogy(['recap'])
    time.sleep(0.1)
    assert n.poll() == [] and n.pending == 0


def test_ask_only_sees_what_you_see():
    g = _blank_game()
    _carve_row(g, 10, 1, 30)
    g.px, g.py = 2, 10
    g.tiles[10][8] = '#'                       # a wall hides the far orc
    near = g._make_monster('vampire', 5, 10)
    far = g._make_monster('lich', 12, 10)
    shade = g._make_monster('shade', 6, 10)   # in view but hidden
    g.monsters += [near, far, shade]
    g.compute_fov()
    facts = visible_facts(g)
    assert 'vampire' in facts and 'lich' not in facts and 'shade' not in facts
    stub = Stub('Run.')
    n = Narrator(CFG, transport=stub)
    n.ask('should I fight?', g, 'rules text')
    wait_for(n, 'ask')
    sent = json.dumps(stub.calls[0][2])
    assert 'lich' not in sent and 'should I fight?' in sent


def test_event_text():
    assert event_text({'what': 'kill', 'kind': 'orc'}, first_kill=True)
    assert event_text({'what': 'kill', 'kind': 'rat'}, first_kill=True) is None
    assert event_text({'what': 'kill', 'kind': 'orc'}) is None
    assert 'vampire' in event_text({'what': 'kill', 'kind': 'vampire'})
    assert 'level 2' in event_text({'what': 'level', 'level': 2})
    assert '12 damage' in event_text({'what': 'big_hit', 'kind': 'orc',
                                      'dmg': 12})
    assert 'whetstone' in event_text({'what': 'pickup', 'kind': 'whetstone'})
    assert event_text({'what': 'unlock'})
    assert event_text({'what': 'depth'}) is None
    assert set(MAJOR) == {'vault', 'amulet', 'big_hit', 'achievement', 'phoenix'}


def test_recap_with_eulogy():
    lines = ['DEPTHS', 'Result x', 'Killed y', '', 'Highlights', '  a']
    out = recap_with_eulogy(lines, 'You died. Gloriously. ' * 5, 62)
    assert out.index(NAME + ' says:') < out.index('Highlights')
    assert all(len(line) <= 62 for line in out)


def test_no_config_means_no_narrator():
    from depths.app import make_narrator
    assert make_narrator() is None
    assert not os.path.exists(os.path.join(os.environ['HOME'],
                                           '.depths_narrator.json'))


def test_reset_drops_old_results_and_quip_timer():
    import threading
    gate = threading.Event()

    def slow(url, headers, body, timeout):
        gate.wait(2)
        return {'choices': [{'message': {'content': 'Old news.'}}]}

    n = Narrator(CFG, transport=slow)
    g = _blank_game()
    assert n.quip(500, 'something', g) is True
    n.level_intro(g)                         # queued behind the quip
    n.reset()                                # a new run starts
    gate.set()
    time.sleep(0.2)
    assert n.poll() == [], 'results from before the reset leaked through'
    for _ in range(100):
        if not n.pending:
            break
        time.sleep(0.01)
    assert n.quip(40, 'new game, early turn', g) is True, \
        'quip timer carried over from the last game'


def test_clean_more_reasoning_formats():
    assert clean('I should be mean.</think>You smell like loot.', 99) == \
        'You smell like loot.'
    assert clean('Took Amulet #2 and the shade_lord.', 99) == \
        'Took Amulet #2 and the shade_lord.'
    out = clean('blah ' * 100, 50)
    assert len(out) <= 50 and out.endswith('...')


def test_bad_prompts_and_config_fail_at_startup(tmp_path):
    import pytest

    from depths.narrator import check_prompts
    good = load_prompts()
    check_prompts(good)
    for broken in (dict(good, quip='{oops}'), {k: v for k, v in good.items()
                                              if k != 'ask'}):
        with pytest.raises(ValueError):
            check_prompts(broken)
        with pytest.raises(ValueError):
            Narrator(CFG, prompts=broken, transport=Stub())
    p = tmp_path / 'n.json'
    p.write_text('{"base_url": "http://x/v1", "model": "q", "api_key_env": 5}')
    assert load_config(str(p)) is None
    p.write_text('{"base_url": "http://x/v1", "model": "q", "timeout": true}')
    assert load_config(str(p))['timeout'] == 8


def test_name_is_dungeon_ai():
    assert NAME == 'Dungeon AI'
    assert 'Dungeon AI' in load_prompts()['system']


def test_ambient_remark_after_a_quiet_stretch():
    from depths.narrator import AMBIENT_GAP, situation_text
    stub = Stub('Boring. Do something.')
    n = Narrator(CFG, transport=stub)
    g = _blank_game()
    _carve_row(g, 10, 1, 30)
    g.px, g.py = 2, 10
    g.tiles[10][8] = '#'                       # hides the lich
    lich = g._make_monster('lich', 12, 10)
    lich['awake'] = True
    g.monsters.append(lich)
    g.compute_fov()
    assert n.ambient(AMBIENT_GAP, g) is True                   # first one
    wait_for(n, 'quip')
    for _ in range(100):
        if not n.pending:
            break
        time.sleep(0.01)
    turn = n.last_quip_turn
    assert n.ambient(turn + AMBIENT_GAP - 1, g) is False, 'too soon'
    assert n.ambient(turn + AMBIENT_GAP, g) is True
    wait_for(n, 'quip')
    sent = json.dumps([c[2] for c in stub.calls])
    assert 'lich' not in sent, 'ambient remark leaked a hidden monster'
    assert 'nothing in sight' in situation_text(g)
    orc = g._make_monster('orc', 4, 10)
    orc['awake'] = True
    g.monsters.append(orc)
    assert 'hunted by an orc' in situation_text(g)


def test_big_hits_do_not_stack_up_quips():
    import threading
    gate = threading.Event()

    def held(url, headers, body, timeout):
        gate.wait(2)
        return {'choices': [{'message': {'content': 'Ouch.'}}]}

    n = Narrator(CFG, transport=held)
    g = _blank_game()
    assert n.quip(10, 'a big hit', g, major=True) is True
    assert n.quip(11, 'another big hit', g, major=True) is False, \
        'majors queued up behind an in-flight request'
    gate.set()


def test_level_intro_counts_as_speaking_and_grammar():
    from depths.narrator import AMBIENT_GAP, situation_text
    n = Narrator(CFG, transport=Stub())
    g = _blank_game()
    g.turns = 500
    n.level_intro(g)
    assert n.last_quip_turn == 500
    assert n.ambient(500 + AMBIENT_GAP - 1, g) is False
    _carve_row(g, 10, 1, 20)
    g.px, g.py = 2, 10
    for x in (4, 5, 6):
        g.monsters.append(g._make_monster('orc', x, 10))
    g.monsters.append(g._make_monster('rat', 7, 10))
    g.compute_fov()
    text = situation_text(g)
    assert '3 orcs and a rat that are still asleep' in text, text
