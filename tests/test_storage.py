"""Storage: the score table and the score/settings files."""
from __future__ import annotations

import os

from depths.rules import DEFAULT_SETTINGS
from depths.storage import (
    MAX_SCORES,
    insert_score,
    load_scores,
    load_settings,
    record_run,
    save_settings,
)


def test_settings_file_io():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'settings.json')
        assert load_settings(p) == DEFAULT_SETTINGS
        st = dict(DEFAULT_SETTINGS, fog=False, difficulty='hard')
        assert save_settings(st, p) is None
        assert load_settings(p) == st, 'settings round trip failed'
        with open(p, 'w') as f:
            f.write('{"fog": "maybe", "difficulty": "easy"')   # corrupt
        assert load_settings(p) == DEFAULT_SETTINGS
        with open(p, 'w') as f:
            f.write('{"fog": "maybe", "difficulty": "easy"}')  # one bad value
        assert load_settings(p) == dict(DEFAULT_SETTINGS, difficulty='easy')


def test_score_table():
    t = []
    for s in (50, 10, 30):
        t, _ = insert_score(t, {'score': s})
    assert [e['score'] for e in t] == [50, 30, 10]
    t, rank = insert_score(t, {'score': 40})
    assert rank == 1, 'rank %r' % rank
    big = [{'score': 100 + i} for i in range(10)]
    t, rank = insert_score(big, {'score': 1})
    assert rank is None and len(t) == MAX_SCORES


def test_score_file_io():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'scores.json')
        assert load_scores(p) == [], 'missing file should be empty'
        entry = {'score': 5, 'depth': 1, 'level': 1, 'kills': 0, 'seed': 7,
                 'cause': 'quit', 'seeded': False, 'date': '2026-12-04'}
        table, rank, err = record_run(entry, p)
        assert err is None and rank == 0
        assert load_scores(p) == [entry], 'round trip failed'
        with open(p, 'w') as f:
            f.write('{not json')
        assert load_scores(p) == [], 'corrupt file should load empty'
        assert os.path.exists(p + '.bak'), 'corrupt file not backed up'
        # unreadable (here: a directory) must be left alone, not .bak'd
        q = os.path.join(d, 'locked')
        os.mkdir(q)
        table, rank, err = record_run(entry, q)
        assert err and rank == 0, 'unreadable file should report an error'
        assert os.path.isdir(q) and not os.path.exists(q + '.bak'), \
            'unreadable score file was moved or overwritten'


def test_default_paths_follow_home(tmp_path):
    # conftest points HOME at a temp folder; the defaults must land there.
    import os

    from depths.storage import load_scores, record_run
    entry = {'score': 1, 'depth': 1, 'level': 1, 'kills': 0, 'seed': 1,
             'cause': 'quit', 'seeded': False, 'date': '2026-12-05'}
    record_run(entry)
    assert os.path.exists(os.path.join(os.environ['HOME'], '.depths_scores.json'))
    assert load_scores() == [entry]


def test_save_recap_goes_to_home():
    import os

    from depths.storage import save_recap
    path, err = save_recap(['line one', 'line two'], 42)
    assert err is None
    assert path.startswith(os.path.join(os.environ['HOME'], '.depths_runs'))
    assert path.endswith('-42.txt')
    with open(path) as f:
        assert f.read() == 'line one\nline two\n'


def test_save_slots():
    import os

    from depths.storage import (
        delete_slot,
        read_slot,
        saves_dir,
        slot_summaries,
        write_slot,
    )
    assert slot_summaries() == [None, None, None]
    from depths.rules import Game, game_to_dict
    data = {'state': game_to_dict(Game(1)), 'seeded': False}
    assert write_slot(2, data, {'name': 'Rogue', 'depth': 3}) is None
    assert slot_summaries() == [None, {'name': 'Rogue', 'depth': 3}, None]
    assert read_slot(2)['seeded'] is False
    old = dict(data, state=dict(data['state'], version=0))
    write_slot(1, old, {'name': 'Old'})
    assert slot_summaries()[0] == 'unreadable', 'old save listed as fine'
    assert write_slot(1, {'bad': {1, 2}}, {'name': 'x'}) is not None
    assert not os.path.exists(os.path.join(saves_dir(), 'slot1.json.tmp'))
    with open(os.path.join(saves_dir(), 'slot3.json'), 'w') as f:
        f.write('{broken')
    assert slot_summaries()[2] == 'unreadable'
    assert delete_slot(2) is None and delete_slot(2) is None  # twice is fine
    delete_slot(1)
    assert slot_summaries()[:2] == [None, None]
    assert saves_dir().startswith(os.environ['HOME'])
