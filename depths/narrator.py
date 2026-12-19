"""The Dungeon AI: the optional narrator.

It talks to any OpenAI-compatible chat API (`POST {base_url}/chat/completions`)
using only the standard library, so it works with Ollama, LM Studio, vLLM or a
hosted provider. Config lives in ~/.depths_narrator.json:

    {"base_url": "http://localhost:11434/v1", "model": "qwen4:35b-a3b",
     "api_key_env": "OPENAI_API_KEY", "timeout": 8}

`api_key_env` names an environment variable holding the key (the key itself
never goes in the file). Requests run in background threads and their results
are collected with poll(), so the game never waits on the model. With no
config, or a model that doesn't answer, the game plays exactly as without it.

Prompts live in depths/prompts/dungeon_ai.md, not in this code.
"""
from __future__ import annotations

import json
import os
import queue
import random
import re
import threading
import time
import urllib.request

from .progress import ACHIEVEMENTS, RELICS, perk_counts
from .rules import ABILITY_NAMES, CLASSES, is_boss_depth, plural, with_article

NAME = 'Dungeon AI'
QUIP_GAP = 20         # turns between ordinary quips; big moments skip the wait
AMBIENT_GAP = 60      # after this many quiet turns, one remark on the situation
STALE = 15            # seconds a queued quip or level intro stays worth saying
# Token budgets are generous on purpose: reasoning models (qwen, deepseek...)
# spend tokens thinking before they answer, and that counts against the
# limit. The visible text is trimmed to QUIP_CHARS / LONG_CHARS anyway.
QUIP_TOKENS = 400
LONG_TOKENS = 900
QUIP_CHARS = 95       # fits, after the name, in the two 63-column message lines
LONG_CHARS = 420      # answers
EULOGY_CHARS = 300    # leaves room for the recap's highlights
DEFAULT_TIMEOUT = 8   # seconds; a cold model can take ~6 s to load


def config_path():
    return os.path.join(os.path.expanduser('~'), '.depths_narrator.json')


def load_config(path=None):
    """The narrator config, or None if missing or unusable."""
    try:
        with open(path or config_path(), encoding='utf-8') as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None
    if not (isinstance(cfg, dict) and isinstance(cfg.get('base_url'), str)
            and isinstance(cfg.get('model'), str)):
        return None
    timeout = cfg.get('timeout', DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or timeout <= 0:
        timeout = DEFAULT_TIMEOUT
    key_env = cfg.get('api_key_env')
    if key_env is not None and not isinstance(key_env, str):
        return None
    return {'base_url': cfg['base_url'].rstrip('/'), 'model': cfg['model'],
            'api_key_env': key_env, 'timeout': timeout}


def load_prompts(path=None):
    """Sections of the prompts file: {name: text}, plus 'canned' as a list."""
    path = path or os.path.join(os.path.dirname(__file__), 'prompts',
                                'dungeon_ai.md')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    sections = {}
    for chunk in re.split(r'^## ', text, flags=re.M)[1:]:
        name, _, body = chunk.partition('\n')
        sections[name.strip()] = body.strip()
    def bullets(name):
        return [line[2:].strip() for line in
                sections.pop(name, '').splitlines() if line.startswith('- ')]
    sections['canned'] = bullets('canned eulogies')
    sections['canned cheers'] = bullets('canned cheers')
    return sections


def clean(text, limit):
    """Tidy a model reply: drop <think> blocks, markdown and wrapping quotes,
    squash whitespace, and cut to `limit` at a sentence end if possible."""
    text = text.split('</think>')[-1]       # some templates omit <think>
    text = re.sub(r'<think>.*', '', text, flags=re.S)       # unclosed
    text = re.sub(r'[*`]', '', text)                        # bold, code
    text = ' '.join(text.split()).strip().strip('"“”')
    if text and text[-1] not in '.!?':          # cut off by the token limit
        end = max(text.rfind('. '), text.rfind('! '), text.rfind('? '))
        if end > 0:
            text = text[:end + 1]
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    if end > limit // 2:
        return cut[:end + 1]
    cut = cut[:limit - 3]
    return cut[:cut.rfind(' ')].rstrip(',;:') + '...'


def wrap(text, width, first_prefix=''):
    """Word-wrap into lines of at most `width`, the first one prefixed."""
    lines, line = [], first_prefix
    for word in text.split():
        sep = '' if not line or line == first_prefix else ' '
        if len(line) + len(sep) + len(word) > width and line.strip():
            lines.append(line)
            line, sep = '', ''
        line += sep + word
    if line.strip():
        lines.append(line)
    return lines


def http_transport(url, headers, body, timeout):
    """POST JSON, return the parsed JSON reply. Raises on any failure."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


# ---- what the narrator is told (only what the player could know) ----------

def player_facts(g):
    name = CLASSES[g.cls]['name'] if g.cls else 'adventurer'
    pack = ['%d %s' % (n, plural(what, n)) for what, n in
            (('potion', g.potions), ('dagger', g.daggers), ('key', g.keys),
             ('amulet', g.amulets)) if n]
    ability = ''
    if g.ability:
        wait = g.ability_wait()
        ability = '; %s %s' % (ABILITY_NAMES[g.ability],
                               'ready' if not wait else 'ready in %d turns' % wait)
    extras = ''
    if g.relics:
        extras = '; relics: ' + ', '.join(RELICS[r][0] for r in g.relics)
    if g.perks:
        extras += '; perks: ' + ', '.join(perk_counts(g))
    return ('%s, level %d, HP %d/%d, damage %d, depth %d; carrying %s%s%s'
            % (name, g.level, max(g.hp, 0), g.max_hp, g.p_dmg, g.depth,
               ', '.join(pack) or 'nothing', ability, extras))


def visible_facts(g):
    """Everything on screen the player can see, as plain text. Monsters out
    of sight and unexplored map never appear here."""
    seen = [m for m in g.monsters if g.can_see_monster(m)]
    mons = ['%s (%d/%d HP, %s, %d tiles away)'
            % (m['kind'], m['hp'], m['max_hp'],
               'awake' if m['awake'] else 'asleep',
               max(abs(m['x'] - g.px), abs(m['y'] - g.py)))
            for m in sorted(seen, key=lambda m: max(abs(m['x'] - g.px),
                                                    abs(m['y'] - g.py)))]
    items = sorted({it['kind'] for it in g.items
                    if (it['x'], it['y']) in g.visible})
    recent = [text for text, _ in g.msgs[-3:] if text]
    return '\n'.join([
        'Player: ' + player_facts(g),
        'Monsters in view: ' + ('; '.join(mons) or 'none'),
        'Items in view: ' + (', '.join(items) or 'none'),
        'Stairs in view: ' + ('yes' if g.stairs and g.stairs in g.visible
                              else 'no'),
        'Recent messages: ' + (' / '.join(recent) or 'none'),
    ])


def event_text(e, first_kill=False):
    """A log event as a sentence for a quip, or None if it isn't worth one."""
    what = e['what']
    if what == 'kill' and first_kill and e['kind'] != 'rat':
        return 'the player killed their first %s' % e['kind']
    if what == 'kill' and e['kind'] in ('vampire', 'lich'):
        return 'the player destroyed a %s' % e['kind']
    if what == 'close_call':
        return 'the player is barely alive on %d HP' % e['hp']
    if what == 'vault':
        return 'the player unlocked a treasure vault and woke its guardians'
    if what == 'amulet':
        return 'the player took Amulet number %d from a dead lich' % e['count']
    if what == 'level':
        return 'the player just reached experience level %d' % e['level']
    if what == 'big_hit':
        return 'a %s just hit the player for %d damage in a single blow' % (
            e['kind'], e['dmg'])
    if what == 'unlock':
        return 'the player unlocked a locked room with a key'
    if what == 'achievement':
        aname, _, how = ACHIEVEMENTS[e['id']]
        return ('the player earned the achievement "%s" (%s) and a %s loot '
                'box' % (aname, how, e['tier']))
    if what == 'box':
        return 'the player opened a %s loot box and got: %s' % (
            e['tier'], '; '.join(e['got']))
    if what == 'phoenix':
        return ('the player died, but their Phoenix Feather burned up and '
                'brought them back')
    if what == 'pickup':
        return 'the player found a %s (%s)' % (
            e['kind'], '+1 damage' if e['kind'] == 'whetstone' else '+2 max HP')
    return None


MAJOR = ('vault', 'amulet', 'big_hit', 'achievement', 'phoenix')


def situation_text(g):
    """What's going on right now, for a remark after a quiet stretch. Only
    what the player can see."""
    def group(awake):
        counts = {}
        for m in g.monsters:
            if g.can_see_monster(m) and m['awake'] == awake:
                counts[m['kind']] = counts.get(m['kind'], 0) + 1
        parts = [with_article(k) if n == 1 else '%d %s' % (n, plural(k, n))
                 for k, n in sorted(counts.items())]
        return ' and '.join(parts), sum(counts.values())

    awake, _ = group(True)
    asleep, n_asleep = group(False)
    if awake:
        return 'the player is being hunted by %s in plain sight' % awake
    if g.hp * 10 < g.max_hp * 4:
        return ('nothing is attacking right now, but the player is limping '
                'around depth %d on %d HP' % (g.depth, g.hp))
    if asleep:
        return 'the player is creeping past %s that %s still asleep' % (
            asleep, 'is' if n_asleep == 1 else 'are')
    return ('it has been quiet for a while; the player is exploring depth '
            '%d, nothing in sight' % g.depth)


def level_feeling(g):
    parts = []
    if is_boss_depth(g.depth):
        parts.append("A lich guards an Amulet on this level.")
    if g.vault:
        parts.append("A locked treasure vault is hidden somewhere here.")
    return ' '.join(parts) or "Nothing special is known about this level."


class Narrator:
    """Asks the model for lines in the background, one request at a time
    (a local model server usually runs them one by one anyway, so firing
    several at once just makes them all time out). poll() hands back what's
    arrived as (tag, text) pairs: tags are quip, level, eulogy and ask."""

    def __init__(self, config, prompts=None, transport=http_transport):
        self.config = config
        self.prompts = prompts or load_prompts()
        check_prompts(self.prompts)          # fail now, not mid-game
        self.generation = 0
        self.transport = transport
        self.results = queue.Queue()
        self.last_quip_turn = -QUIP_GAP
        self.pending = 0
        self._lock = threading.Lock()
        self._jobs = queue.Queue()
        self._worker = None

    # -- plumbing --

    def _messages(self, section, **fields):
        return [{'role': 'system', 'content': self.prompts['system']},
                {'role': 'user',
                 'content': self.prompts[section].format(**fields)}]

    def long_timeout(self):
        """Answers and eulogies think longer than quips."""
        return self.config['timeout'] * 3

    def _call(self, messages, max_tokens, timeout=None):
        cfg = self.config
        headers = {'Content-Type': 'application/json'}
        key = os.environ.get(cfg['api_key_env']) if cfg.get('api_key_env') \
            else None
        if key:
            headers['Authorization'] = 'Bearer ' + key
        body = {'model': cfg['model'], 'messages': messages,
                'max_tokens': max_tokens, 'temperature': 0.9}
        reply = self.transport(cfg['base_url'] + '/chat/completions', headers,
                               body, timeout or cfg['timeout'])
        return reply['choices'][0]['message']['content']

    def _start(self, tag, messages, max_tokens, limit):
        with self._lock:
            self.pending += 1
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True)
                self._worker.start()
        self._jobs.put((self.generation, time.monotonic(), tag, messages,
                        max_tokens, limit))

    def reset(self):
        """Forget everything in flight: queued jobs are skipped, late
        results dropped. Call at the start of a run, before a question and
        at game over, so nothing from before shows up after."""
        with self._lock:
            self.generation += 1
            self.last_quip_turn = -QUIP_GAP
        self.poll()

    def _work(self):
        while True:
            gen, queued_at, tag, messages, max_tokens, limit = self._jobs.get()
            text = ''
            fresh = time.monotonic() - queued_at < STALE
            current = gen == self.generation
            if current and (fresh or tag in ('eulogy', 'ask')):
                try:
                    timeout = self.long_timeout() \
                        if tag in ('eulogy', 'ask') else None
                    text = clean(self._call(messages, max_tokens, timeout) or '',
                                 limit)
                except Exception:        # offline, timeout, odd reply: quiet
                    text = ''
            with self._lock:
                self.pending -= 1
            if text and tag != 'warmup' and gen == self.generation:
                self.results.put((tag, text))

    def poll(self):
        out = []
        while True:
            try:
                out.append(self.results.get_nowait())
            except queue.Empty:
                return out

    # -- what the game asks for --

    def warm_up(self):
        """A tiny request so the model is loaded before the first real line."""
        self._start('warmup', [{'role': 'user', 'content': 'ok'}], 1, 1)

    def ambient(self, turn, g):
        """After AMBIENT_GAP quiet turns, one remark on the situation.
        Returns True if a request was started."""
        if turn - self.last_quip_turn < AMBIENT_GAP:
            return False
        return self.quip(turn, situation_text(g), g)

    def quip(self, turn, event, g, major=False):
        """Comment on an event, at most once per QUIP_GAP turns. Big moments
        skip that wait, but nothing queues behind a request already in
        flight (a long fight full of big hits mustn't stack up quips).
        Returns True if a request was started."""
        if self.pending or (not major and
                            turn - self.last_quip_turn < QUIP_GAP):
            return False
        self.last_quip_turn = turn
        self._start('quip', self._messages('quip', event=event,
                                           player=player_facts(g)),
                    QUIP_TOKENS, QUIP_CHARS)
        return True

    def level_intro(self, g):
        self.last_quip_turn = g.turns     # an intro counts as speaking
        self._start('level', self._messages('level', depth=g.depth,
                                            feeling=level_feeling(g)),
                    QUIP_TOKENS, QUIP_CHARS)

    def eulogy(self, recap):
        self._start('eulogy', self._messages('eulogy', recap='\n'.join(recap)),
                    LONG_TOKENS, EULOGY_CHARS)

    def ask(self, question, g, rules):
        self._start('ask', self._messages('ask', facts=visible_facts(g),
                                          rules=rules, question=question),
                    LONG_TOKENS, LONG_CHARS)


REQUIRED = {'system': {}, 'quip': {'event': '', 'player': ''},
            'level': {'depth': 1, 'feeling': ''}, 'eulogy': {'recap': ''},
            'ask': {'facts': '', 'rules': '', 'question': ''}}


def check_prompts(prompts):
    """Raise ValueError if a section is missing or won't fill in, so a
    hand-edited prompts file fails at startup instead of mid-game."""
    for name, fields in REQUIRED.items():
        try:
            prompts[name].format(**fields)
        except (KeyError, IndexError, ValueError, AttributeError) as e:
            raise ValueError('prompts section %r: %r' % (name, e))


def canned_eulogy(prompts=None, rng=random):
    """A built-in eulogy for when no model answers."""
    return canned_line('canned', prompts, rng)


def canned_line(section, prompts=None, rng=random):
    """A random built-in line from a canned section ('canned' = eulogies,
    'canned cheers' = achievements and loot boxes), or '' if none."""
    try:
        lines = (prompts or load_prompts()).get(section, [])
    except OSError:
        return ''
    return rng.choice(lines) if lines else ''


def recap_with_eulogy(lines, text, width):
    """Put the eulogy into a recap, just above the Highlights."""
    at = lines.index('Highlights') - 1 if 'Highlights' in lines else len(lines)
    block = [NAME + ' says:'] + ['  ' + ln for ln in wrap(text, width - 2)]
    return lines[:at] + [''] + block + lines[at:]
