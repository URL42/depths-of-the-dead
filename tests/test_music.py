"""Music: songs, the synth and the player (a fake runner: no sound)."""
import time

from depths import music
from depths.music import (
    SONGS,
    Player,
    find_player,
    note_name,
    note_number,
    parse,
    render,
    song_hash,
    song_steps,
    track_for,
)
from depths.rules import Game

TINY = {'t1': dict(bpm=240, voices=dict(lead='A4:4 r:4', bass='A2:8',
                                        harmony='r:8', drums='k:4 s:4')),
        't2': dict(bpm=240, voices=dict(lead='C5:8', bass='C3:8',
                                        harmony='r:8', drums='h:8'))}


def test_notes():
    assert note_number('A4') == 69 and note_number('C#5') == 73
    assert note_number('Bb3') == 58 and note_name(58) == 'A#3'
    assert parse('A4:2 | r:4 k:1') == [('A4', 2), (None, 4), ('k', 1)]


def test_every_song_parses_and_its_voices_line_up():
    for name, song in SONGS.items():
        steps = set(song_steps(song).values())
        assert len(steps) == 1, (name, song_steps(song))
        assert steps.pop() % 16 == 0, name           # whole bars
        for voice, text in song['voices'].items():
            for what, n in parse(text):
                assert n > 0
                if what is not None and voice != 'drums':
                    note_number(what)
                elif what is not None:
                    assert what in 'ksh'
    assert set(music.BUILD_ORDER) == set(SONGS)


def test_render_is_deterministic_and_in_range():
    a, b = render(TINY['t1']), render(TINY['t1'])
    assert a == b
    seconds = 8 * 60 / 240 / 4
    assert abs(len(a) - seconds * music.RATE) <= 2
    assert -32768 < min(a) and max(a) < 32768 and max(a) > 1000
    loud = render(SONGS['depths3'])
    assert max(abs(min(loud)), max(loud)) <= 30000
    song = SONGS['depths1']                      # a real song's length too
    seconds = max(music.song_steps(song).values()) * 60 / song['bpm'] / 4
    assert abs(len(render(song)) - seconds * music.RATE) <= 2


def test_hash_changes_with_the_song():
    changed = dict(TINY['t1'], bpm=200)
    assert song_hash(TINY['t1']) != song_hash(changed)
    assert song_hash(TINY['t1']) == song_hash(dict(TINY['t1']))


def test_track_for():
    assert track_for(None) == 'title'
    g = Game(1)
    assert track_for(g) == 'depths1'
    for depth, want in ((7, 'depths1'), (9, 'depths2'), (15, 'depths2'),
                        (17, 'depths3'), (40, 'depths3')):
        g.depth = depth
        assert track_for(g) == want, depth
    g.depth = 8
    g.monsters = [g._make_monster('lich', 1, 1)]
    assert track_for(g) == 'lich'
    g.monsters = []
    assert track_for(g) == 'depths1', 'lich dead: back to the depths'
    g.max_hp, g.hp = 40, 10
    assert track_for(g) == 'danger'
    g.hp = 20
    assert track_for(g, prev='danger') == 'danger', 'stays until above half'
    assert track_for(g, prev='depths1') == 'depths1'
    g.hp = 21
    assert track_for(g, prev='danger') == 'depths1'
    g.hp = 0
    assert track_for(g) is None
    g.hp, g.escaped = 10, True
    assert track_for(g) is None


def test_find_player():
    assert find_player(lambda k: k == 'afplay', 'darwin') == 'afplay'
    assert find_player(lambda k: k == 'aplay', 'linux') == 'aplay'
    assert find_player(lambda k: None, 'linux') is None
    assert find_player(lambda k: None, 'win32') == 'winsound'


class FakeProc:
    def __init__(self, cmd, log):
        self.cmd, self.log, self.done = cmd, log, False
        log.append(self)

    def wait(self):
        while not self.done:
            time.sleep(0.01)
        return 0

    def terminate(self):
        self.done = True


def _until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_player_plays_switches_and_stops(tmp_path):
    procs = []
    p = Player('afplay', lambda cmd: FakeProc(cmd, procs), TINY, str(tmp_path))
    on = {'music': True, 'volume': 'medium'}
    p.play('t1', on)
    assert _until(lambda: len(procs) == 1)
    assert procs[0].cmd[:3] == ['afplay', '-v', '0.60']
    assert procs[0].cmd[3].endswith('.wav')
    p.play('t1', on)                                  # same: nothing new
    time.sleep(0.05)
    assert len(procs) == 1
    p.play('t2', on)                                  # switch
    assert _until(lambda: len(procs) == 2) and procs[0].done
    p.play('t2', dict(on, volume='high'))             # volume: restart
    assert _until(lambda: len(procs) == 3) and procs[1].done
    assert procs[2].cmd[2] == '1.00'
    p.play('t2', dict(on, music=False))               # off: silence
    assert procs[2].done and p.current is None
    p.play('t1', on)
    assert _until(lambda: len(procs) == 4)
    p.stop()
    p.stop()                                          # twice is fine
    assert procs[3].done and p.current is None


def test_player_loops_the_track(tmp_path, monkeypatch):
    monkeypatch.setattr(music, 'FAIL_FAST', 0.05)
    procs = []

    class Short(FakeProc):
        def wait(self):
            time.sleep(0.1)                            # one "loop" ends
            return 0

    p = Player('afplay', lambda cmd: Short(cmd, procs), TINY, str(tmp_path))
    p.play('t1', {'music': True})
    assert _until(lambda: len(procs) >= 2, timeout=4), 'did not loop'
    p.stop()


def test_player_gives_up_on_a_failing_player(tmp_path):
    procs = []

    class Broken(FakeProc):
        def wait(self):
            return 1                                   # exits at once

    p = Player('afplay', lambda cmd: Broken(cmd, procs), TINY, str(tmp_path))
    p.play('t1', {'music': True})
    time.sleep(0.3)
    assert len(procs) == 1, 'restarted a failing player in a tight loop'
    p.stop()


def test_no_player_is_silent(tmp_path):
    procs = []
    p = Player(None, lambda cmd: FakeProc(cmd, procs), TINY, str(tmp_path))
    p.play('t1', {'music': True})
    time.sleep(0.05)
    assert procs == [] and p.current is None
    p.prebuild()
    p.stop()


def test_cache_builds_once(tmp_path):
    p = Player('afplay', None, TINY, str(tmp_path))
    path = p.ensure('t1')
    stamp = path and (tmp_path / path.split('/')[-1]).stat().st_mtime_ns
    assert path and p.ensure('t1') == path
    assert (tmp_path / path.split('/')[-1]).stat().st_mtime_ns == stamp


