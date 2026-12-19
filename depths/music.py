"""Dark chiptune music: songs as note lists, a tiny synthesizer, a player.

The game builds its own NES-style audio with the standard library (square
and triangle waves plus LFSR noise drums, written as WAV files with `wave`)
and plays it with the operating system's audio player: `afplay` on macOS,
`paplay` or `aplay` on Linux, `winsound` on Windows. With no player, or
music switched off, the game is silent and otherwise unchanged
(ARCHITECTURE R10, ADR-0002).

Built tracks are cached in ~/.depths_music/<track>-<hash>.wav. The hash
covers the notes and the synth, so editing a song rebuilds only that file.
"""
from __future__ import annotations

import array
import atexit
import hashlib
import math
import operator
import os
import shutil
import subprocess
import sys
import threading
import time
import wave

from .rules import BOSS_EVERY, is_boss_depth

RATE = 22050             # samples per second (mono, 16-bit)
SYNTH_VERSION = 1        # bump when the synth changes how anything sounds

# ---- notes -------------------------------------------------------------------

NAMES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def note_number(name):
    """MIDI note number: 'A4' -> 69, 'C#5' -> 73, 'Bb3' -> 58."""
    n = NAMES[name[0]]
    rest_ = name[1:]
    while rest_ and rest_[0] in '#b':
        n += 1 if rest_[0] == '#' else -1
        rest_ = rest_[1:]
    return n + 12 * (int(rest_) + 1)


def note_name(number):
    return '%s%d' % (SHARP_NAMES[number % 12], number // 12 - 1)



# ---- songs -------------------------------------------------------------------
#
# A voice is a string of tokens, `<note>:<steps>`, where a step is a 16th note
# (16 per bar). Notes are names like A4, C#5 or Bb3; `r` is a rest. Drum
# voices use k (kick), s (snare) and h (hi-hat). `|` marks bars and is
# ignored. Every voice of a song must last the same number of steps.

ARP = {          # broken chords for the harmony voice, one 8th note each
    'Am': 'A3 C4 E4 C4', 'F': 'F3 A3 C4 A3', 'Dm': 'D3 F3 A3 F3',
    'E': 'E3 G#3 B3 G#3', 'Bb': 'Bb3 D4 F4 D4', 'Gm': 'G3 Bb3 D4 Bb3',
    'A': 'A3 C#4 E4 C#4', 'Dm4': 'D4 F4 A4 F4',
}
ROOT = {'Am': 'A2', 'F': 'F2', 'Dm': 'D2', 'E': 'E2', 'Bb': 'Bb2',
        'Gm': 'G2', 'A': 'A2', 'Dm4': 'D2'}

# The main theme (A minor) and its chords, 8 bars. A bar with two chords
# changes halfway.
THEME = ('A4:4 C5:4 B4:4 E4:4 | A4:6 G4:2 F4:4 E4:4 | D4:4 F4:4 E4:4 C4:4 | '
         'B3:8 E4:8 | A4:4 C5:4 E5:4 D5:4 | C5:6 B4:2 A4:4 G#4:4 | '
         'A4:4 F4:4 E4:4 D4:4 | C4:4 B3:4 A3:8')
THEME_CHORDS = ['Am', 'F', 'Dm', 'E', 'Am', 'F E', 'Dm F', 'E Am']

# The deep variant: the flat second (Bb) darkens it.
DEEP = ('A4:2 Bb4:2 A4:4 E4:4 F4:4 | Bb4:4 A4:4 F4:4 D4:4 | '
        'E4:4 F4:2 E4:2 C4:4 A3:4 | B3:4 C4:4 G#3:8 | '
        'A4:2 Bb4:2 C5:4 A4:4 F4:4 | D5:6 C5:2 Bb4:4 A4:4 | '
        'G#4:4 B4:4 E5:4 D5:4 | C5:4 B4:2 G#4:2 A4:8')
DEEP_CHORDS = ['Am', 'Bb', 'Am', 'E', 'F', 'Bb', 'E', 'E Am']

# The title overture: its own slow, mournful melody, alone over a drone
# at first, then answered by the harmony.
OVERTURE = ('E5:8 D5:4 C5:4 | B4:12 A4:4 | C5:8 B4:4 G#4:4 | A4:16 | '
            'E5:4 F5:4 E5:4 D5:4 | C5:8 A4:8 | D5:4 C5:4 B4:4 G#4:4 | A4:16 | '
            'A4:4 B4:4 C5:4 E5:4 | F5:8 E5:4 D5:4 | E5:6 D5:2 C5:4 B4:4 | '
            'C5:8 B4:8 | A4:4 C5:4 F5:4 E5:4 | D5:8 C5:4 B4:4 | '
            'G#4:8 B4:8 | A4:16')
OVERTURE_CHORDS = ['Am', 'F', 'E', 'Am',            # bars 5-8 (1-4: drone)
                   'Am', 'F', 'Am E', 'Am E', 'Am F', 'Dm E', 'E', 'Am']

# The lich (D minor): its own melody.
LICH = ('D5:4 F5:4 E5:2 D5:2 C#5:4 | D5:4 A4:4 Bb4:4 A4:4 | '
        'G4:4 Bb4:4 A4:2 G4:2 F4:4 | E4:8 A4:4 C#5:4 | '
        'D5:2 E5:2 F5:4 G5:4 F5:4 | E5:4 D5:4 Bb4:8 | '
        'G4:4 A4:4 Bb4:4 D5:4 | C#5:8 A4:8')
LICH_CHORDS = ['Dm4', 'Dm4', 'Gm', 'A', 'Dm4', 'Bb', 'Gm', 'A']


def _semis(note, n):
    """A note name moved by n semitones, e.g. ('A2', 12) -> 'A3'."""
    return note_name(note_number(note) + n)


def arpeggio(chords, step=2):
    """The harmony: each chord's ARP, repeated to fill its share of the bar."""
    out = []
    for bar in chords:
        parts = bar.split()
        span = 16 // len(parts)
        for chord in parts:
            notes = ARP[chord].split()
            out += ['%s:%d' % (notes[i % len(notes)], step)
                    for i in range(span // step)]
    return ' '.join(out)


def bassline(chords, style):
    """The triangle bass: whole notes, 8th pulses, octave 8ths or 16th pumps."""
    out = []
    for bar in chords:
        parts = bar.split()
        span = 16 // len(parts)
        for chord in parts:
            r = ROOT[chord]
            if style == 'whole':
                out.append('%s:%d' % (r, span))
            elif style == 'pulse':
                out += ['%s:2' % r] * (span // 2)
            elif style == 'octave':
                out += ['%s:2 %s:2' % (r, _semis(r, 12))] * (span // 4)
            else:                                   # 'pump'
                out += ['%s:1 %s:1 %s:1 %s:1' % (r, r, _semis(r, 12), r)] \
                    * (span // 4)
    return ' '.join(out)


def rest(bars):
    return 'r:%d' % (16 * bars)


SONGS = {
    'title': dict(bpm=76, voices=dict(
        lead=OVERTURE,
        harmony=rest(4) + ' ' + arpeggio(OVERTURE_CHORDS[:4], step=4) + ' '
        + arpeggio(OVERTURE_CHORDS[4:]),
        bass=' '.join(['A1:16'] * 4) + ' ' + bassline(OVERTURE_CHORDS, 'whole'),
        drums=rest(8) + ' ' + ' '.join(['k:16'] * 8))),
    'depths1': dict(bpm=96, voices=dict(     # the theme at once, then a breather
        lead=THEME + ' ' + rest(8),
        harmony=arpeggio(THEME_CHORDS * 2),
        bass=bassline(THEME_CHORDS * 2, 'pulse'),
        drums=' '.join(['k:4 h:4 r:4 h:4'] * 16))),
    'depths2': dict(bpm=120, voices=dict(
        lead=THEME + ' ' + THEME,
        harmony=arpeggio(THEME_CHORDS * 2, step=1),
        bass=bassline(THEME_CHORDS * 2, 'octave'),
        drums=' '.join(['k:2 h:2 s:2 h:2'] * 32))),
    'depths3': dict(bpm=138, voices=dict(
        lead=DEEP + ' ' + DEEP,
        harmony=arpeggio(DEEP_CHORDS * 2, step=1),
        bass=bassline(DEEP_CHORDS * 2, 'pump'),
        drums=' '.join(['k:2 h:1 h:1 s:2 h:2 k:1 k:1 h:2 s:2 h:2'] * 16))),
    'lich': dict(bpm=132, voices=dict(
        lead=LICH + ' ' + LICH,
        harmony=arpeggio(LICH_CHORDS * 2, step=1),
        bass=bassline(LICH_CHORDS * 2, 'pump'),
        drums=' '.join(['k:2 h:2 s:2 h:2 k:2 k:2 s:2 h:2'] * 16))),
    'danger': dict(bpm=100, voices=dict(   # a heartbeat and a creeping half-step
        lead=rest(4),
        harmony=' '.join(['E4:2 r:6 F4:2 r:6'] * 4),
        bass=' '.join(['A1:3 r:1 A1:3 r:9'] * 4),
        drums=' '.join(['k:3 k:13'] * 4))),
}
# The order tracks are built in the background: likeliest first.
BUILD_ORDER = ['title', 'depths1', 'danger', 'lich', 'depths2', 'depths3']

# voice: (wave shape, duty, gain). Gains keep the mix under full scale.
VOICES = {'lead': ('square', 0.25, 0.16), 'harmony': ('square', 0.5, 0.07),
          'bass': ('triangle', 0, 0.30), 'drums': ('noise', 0, 0.20)}


# ---- which track, when -------------------------------------------------------

def track_for(g, prev=None):
    """The track for this moment. No game (title screens) is 'title'; dead
    or escaped is silence (None). Low HP plays 'danger' from 25% until
    you're back above 50%; a living lich plays 'lich'. prev is the track
    playing now, for that 25%/50% hysteresis."""
    if g is None:
        return 'title'
    if g.hp <= 0 or g.escaped:
        return None
    if g.hp * 4 <= g.max_hp or (prev == 'danger' and g.hp * 2 <= g.max_hp):
        return 'danger'
    if is_boss_depth(g.depth) and g.boss_alive():
        return 'lich'
    tier = min(2, (g.depth - 1) // BOSS_EVERY)
    return ('depths1', 'depths2', 'depths3')[tier]


# ---- synthesis (pure) --------------------------------------------------------

def parse(voice):
    """[(note or None for a rest, or a drum letter, steps)]."""
    out = []
    for tok in voice.replace('|', ' ').split():
        what, _, steps = tok.partition(':')
        out.append((None if what == 'r' else what, int(steps or 1)))
    return out


def song_steps(song):
    return {name: sum(s for _, s in parse(v))
            for name, v in song['voices'].items()}


def _noise_table(n=8192):
    """Deterministic NES-like noise from a 15-bit LFSR, as +1/-1."""
    reg, out = 1, []
    for _ in range(n):
        bit = (reg ^ (reg >> 1)) & 1
        reg = (reg >> 1) | (bit << 14)
        out.append(1.0 if reg & 1 else -1.0)
    return out


NOISE = _noise_table()


def _tone(shape, duty, freq, n, gain):
    inc = freq / RATE
    if shape == 'square':
        vals = [gain if (i * inc) % 1.0 < duty else -gain for i in range(n)]
    else:                                                  # triangle
        vals = [gain * (4 * abs((i * inc) % 1.0 - 0.5) - 1) for i in range(n)]
    attack = min(n, int(0.004 * RATE))
    release = min(n - attack, int(0.03 * RATE))
    for i in range(attack):
        vals[i] *= i / attack
    for i in range(release):
        vals[n - 1 - i] *= i / release
    return vals


def _drum(kind, gain):
    if kind == 'k':                       # a falling sine thump
        n, out, phase = int(0.16 * RATE), [], 0.0
        for i in range(n):
            t = i / n
            phase += (110 * (1 - t) + 40) / RATE
            out.append(gain * 1.6 * math.sin(2 * math.pi * phase) * (1 - t) ** 2)
        return out
    if kind == 's':
        n, decay = int(0.12 * RATE), 0.035
        return [gain * NOISE[i] * math.exp(-i / (decay * RATE))
                for i in range(n)]
    n, decay = int(0.04 * RATE), 0.008                     # hi-hat
    return [gain * 0.5 * (NOISE[i] - NOISE[i - 1]) * math.exp(-i / (decay * RATE))
            for i in range(1, n)]


def render(song):
    """A song as 16-bit mono samples (an array('h')). Pure and
    deterministic: the same song always gives the same samples."""
    step = 60.0 / song['bpm'] / 4
    total = int(max(song_steps(song).values()) * step * RATE) + 1
    buf = [0.0] * (total + int(0.2 * RATE))   # room for a drum's tail
    for name, voice in song['voices'].items():
        shape, duty, gain = VOICES[name]
        t = 0
        for what, steps in parse(voice):
            start = int(t * step * RATE)
            t += steps
            if what is None:
                continue
            if shape == 'noise':
                vals = _drum(what, gain)
            else:
                n = int(steps * step * RATE * 0.9)   # a little gap: articulation
                vals = _tone(shape, duty, 440.0 * 2 ** ((note_number(what) - 69)
                                                        / 12), n, gain)
            end = start + len(vals)
            buf[start:end] = map(operator.add, buf[start:end], vals)
    # The tail past the loop point wraps to the start, so it loops cleanly.
    for i, v in enumerate(buf[total:]):
        buf[i] += v
    return array.array('h', (int(30000 * math.tanh(1.2 * v))
                             for v in buf[:total]))


def song_hash(song):
    key = repr((SYNTH_VERSION, RATE, VOICES, song)).encode()
    return hashlib.sha1(key).hexdigest()[:10]


def write_wav(samples, path):
    tmp = '%s.%d.tmp' % (path, os.getpid())   # two games may build at once
    with wave.open(tmp, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        if sys.byteorder == 'big':
            samples = array.array('h', samples)
            samples.byteswap()
        w.writeframes(samples.tobytes())
    os.replace(tmp, path)


# ---- playback ----------------------------------------------------------------

VOLUMES = {'low': 0.3, 'medium': 0.6, 'high': 1.0}
FAIL_FAST = 1.0   # a player that ends sooner than this is broken: no retry


def music_dir():
    return os.path.join(os.path.expanduser('~'), '.depths_music')


def find_player(which=shutil.which, platform=sys.platform):
    """Which audio player this machine has, or None."""
    if platform.startswith('win'):
        return 'winsound'
    for kind in ('afplay', 'paplay', 'aplay'):
        if which(kind):
            return kind
    return None


def player_cmd(kind, path, volume):
    v = VOLUMES.get(volume, VOLUMES['medium'])
    if kind == 'afplay':
        return ['afplay', '-v', '%.2f' % v, path]
    if kind == 'paplay':
        return ['paplay', '--volume=%d' % int(65536 * v), path]
    return ['aplay', '-q', path]


def _popen(cmd):
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


class Player:
    """Plays one looping track at a time in the background. play() is
    cheap to call every frame: the same track and volume does nothing.

    kind: 'afplay', 'paplay', 'aplay', 'winsound' or None (silent); found
    automatically by default. runner starts a player process (tests pass a
    fake). songs defaults to SONGS."""

    def __init__(self, kind='auto', runner=_popen, songs=None, cache_dir=None):
        self.kind = find_player() if kind == 'auto' else kind
        self.runner = runner
        self.songs = songs or SONGS
        self.cache_dir = cache_dir
        self.current = None      # the track that should be playing
        self.volume = None
        self._gen = 0            # bumped on every change; old loops quit
        self._proc = None
        self._lock = threading.Lock()
        self._build_lock = threading.Lock()
        atexit.register(self.stop)

    def path(self, track):
        folder = self.cache_dir or music_dir()
        return os.path.join(folder, '%s-%s.wav'
                            % (track, song_hash(self.songs[track])))

    def ensure(self, track):
        """Build the track's WAV if it isn't cached. Returns its path, or
        None if it can't be written."""
        path = self.path(track)
        with self._build_lock:
            if not os.path.exists(path):
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    write_wav(render(self.songs[track]), path)
                except OSError:
                    return None
        return path

    def prebuild(self):
        """Build every track in the background, likeliest first."""
        if self.kind is None:
            return
        order = [t for t in BUILD_ORDER if t in self.songs]
        threading.Thread(target=lambda: [self.ensure(t) for t in order],
                         daemon=True).start()

    def play(self, track, settings):
        """Make `track` the one playing (None: silence), honouring the
        music and volume settings."""
        if not settings.get('music', True) or self.kind is None:
            track = None
        volume = settings.get('volume', 'medium')
        if track == self.current and (track is None or volume == self.volume):
            return
        self.stop()
        if track is None:
            return
        with self._lock:
            self.current, self.volume = track, volume
            gen = self._gen
        threading.Thread(target=self._loop, args=(track, volume, gen),
                         daemon=True).start()

    def _loop(self, track, volume, gen):
        path = self.ensure(track)
        if path is None:
            return
        if self.kind == 'winsound':
            import winsound
            with self._lock:
                if gen == self._gen:
                    winsound.PlaySound(path, winsound.SND_FILENAME |
                                       winsound.SND_ASYNC | winsound.SND_LOOP)
            return
        while True:
            with self._lock:
                if gen != self._gen:
                    return
                try:
                    proc = self.runner(player_cmd(self.kind, path, volume))
                except OSError:
                    return
                self._proc = proc
            started = time.monotonic()
            proc.wait()
            if time.monotonic() - started < FAIL_FAST:   # failing: give up
                return

    def stop(self):
        """Silence, at once. Safe to call any time, and more than once."""
        with self._lock:
            self._gen += 1
            self.current = None
            proc, self._proc = self._proc, None
        if self.kind == 'winsound':
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except (ImportError, RuntimeError):
                pass
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass


def jukebox(argv=None):
    """`python3 -m depths.music [track ...]`: listen to tracks, 20 seconds
    each (all of them by default). Ctrl-C skips to the end."""
    tracks = (argv if argv is not None else sys.argv[1:]) or list(SONGS)
    unknown = [t for t in tracks if t not in SONGS]
    if unknown:
        sys.exit('Unknown track: %s. Tracks: %s' % (', '.join(unknown),
                                                     ', '.join(SONGS)))
    p = Player()
    if p.kind is None:
        sys.exit('No audio player found (afplay, paplay or aplay).')
    try:
        for t in tracks:
            print('%s (%d BPM)' % (t, SONGS[t]['bpm']))
            p.play(t, {'music': True, 'volume': 'medium'})
            time.sleep(20)
    except KeyboardInterrupt:
        pass
    finally:
        p.stop()


if __name__ == '__main__':
    jukebox()
