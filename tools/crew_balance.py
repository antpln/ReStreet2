"""Compare Street Run shops over the same starting seeds. Run with python tools/crew_balance.py [runs].

Each crew gets all 15 fixtures, winning with 4,000 style points. This measures roster strength,
not win probability. Only the buyer's choices differ. Rerolls consume the game's random stream.
"""
from collections import Counter
from functools import lru_cache
from random import Random
from statistics import mean
import re
import sys

import crew_run as C


def expression(source):
    """Translate conditional expressions in the built-in deal actions, inside out."""
    tokens = iter(re.split(r'([()?:])', str(source)))

    def group():
        parts = ['']
        for token in tokens:
            if token == ')': break
            if token == '(': parts[-1] += '(' + group() + ')'
            elif token in ('?', ':'): parts.append('')
            else: parts[-1] += token
        if len(parts) == 1: return parts[0]
        test, yes, no = parts
        return f'({yes} if {test} else {no})'

    return re.sub('!(?!=)', ' not ', group().replace('&&', ' and ').replace('||', ' or ')).strip()


def program(actions, indent=''):
    """Compile only crew_run's internal actions. Screen transitions are handled by the buyer."""
    lines = [indent + 'pass']
    for a in actions:
        if 'set' in a:
            lines.extend(f'{indent}{k} = {expression(v)}' for k, v in a['set'].items())
        elif 'if' in a:
            lines += [indent + 'if ' + expression(a['if']) + ':', program(a['then'], indent + '    ')]
            if a['else']: lines += [indent + 'else:', program(a['else'], indent + '    ')]
        elif 'random' in a:
            lines += [indent + 'seed = advance(seed)', f"{indent}{a['random']} = seed * {a['of']} >> 32"]
        elif 'shuffle' in a:
            lines.append(indent + 'seed = ((frame ^ 0x9E3779B9) * 2654435761) % 2**32 or 1')
        elif not ('open' in a or 'back' in a): raise ValueError(a)
    return '\n'.join(lines)


def advance(x):
    x ^= (x << 13) & 0xffffffff
    x ^= x >> 17
    return x ^ ((x << 5) & 0xffffffff)


MODE = C.Mode('street_run', 'Street Run')
SHOP = MODE.screens()['shop']['items']
ACTIONS = dict(start=MODE.new_run(), win=MODE.settle(), swap=MODE.swap(),
               **{str(i): item['do'] for i, item in enumerate(SHOP)})
TABLES = {key: table.__getitem__ for key, table in MODE.tables.items()}


@lru_cache(None)
def script(key):
    return compile(program(ACTIONS[key]), '<Street Run>', 'exec')


def act(v, key):
    exec(script(str(key)), {'advance': advance, **TABLES}, v)


def start(frame):
    v = dict(MODE.values, frame=frame, match_state='finished', match_winner='home', match_home_points=4000)
    act(v, 'start')
    return v


def rating(v, p, slot):
    total = sum(v[p + s] for s in C.S) if slot else v[p + 'd'] * 3 + v[p + 'e'] * 2
    return int(total / 5 + .5)


def team(v, four):
    return int(sum(rating(v, p, i) for i, p in enumerate(four)) / 4 + .5)


HABITS = ('careful', 'careless', 'saving', 'gambling')


def buy(v, habit, rng, counts):
    """Compare visible gains per bill. A saver reserves the last two purses before a star.
    A gambler takes mystery cards first. A careless buyer chooses both card and place at random.
    """
    def offers(rerolled=False):
        for d in C.CARDS:
            kind = v[d+'kind']
            if kind and v[d+'cost'] <= v['bills'] and not (rerolled and kind == C.STAR):
                counts['affordable ' + C.KINDS[kind]] += 1

    offers()
    while True:
        reserve = habit == 'saving' and v['wins'] % C.BOSS >= C.BOSS - 2 and v['wins'] < C.WINS - 2
        budget = v['bills'] - (500 * (v['wins'] % C.BOSS - 2) if reserve else 0)
        options = []
        for i, d in enumerate(C.CARDS):
            kind, cost = v[d+'kind'], v[d+'cost']
            if not kind or cost > budget: continue
            if kind in (C.UPGRADE, C.RESHAPE): slots = [v[d+'who']]
            elif habit == 'careless': slots = [rng.randrange(4)]
            elif kind == C.UNKNOWN: slots = range(1, 4)
            else: slots = range(4)
            for slot in slots:
                old = rating(v, C.CREW[slot], slot)
                if habit == 'careless': score = rng.random()
                elif kind == C.UNKNOWN:
                    score = 200 - old if habit == 'gambling' else (v['level'] - 3 - old) / cost
                else:
                    score = (rating(v, d, slot) - old) / cost
                    if habit == 'saving' and kind == C.STAR and score > 0: score += 1
                if score > 0: options.append((score, i, slot, kind))
        if not options:
            if habit in ('careful', 'gambling') and v['roll'] == C.REROLL and budget >= v['roll'] + 500:
                act(v, 3)
                counts['roll'] += 1
                offers(rerolled=True)
                continue
            return
        _, i, slot, kind = max(options)
        counts[C.KINDS[kind]] += 1
        act(v, i)
        if kind in (C.TRADE, C.UNKNOWN, C.STAR):
            v['drop'] = slot
            before = rating(v, C.CREW[slot], slot)
            act(v, 'swap')
            if kind == C.UNKNOWN:
                change = rating(v, C.CREW[slot], slot) - before
                counts['better' if change > 0 else 'worse' if change < 0 else 'same'] += 1


def runs(n, habit):
    counts, unique, gaps, cash = Counter(), {}, [[] for _ in range(C.WINS)], []
    for frame in range(1000, 1000 + n):
        rng, v = Random(frame), start(frame)
        grounds, names, formats = [], set(), []
        for fixture in gaps:
            fixture.append(team(v, C.CREW) - team(v, C.RIVAL))
            grounds.append(v['ground'])
            counts['repeat format'] += bool(formats and formats[-1] == v['format'])
            formats.append(v['format'])
            for key in ('foe', 'style', 'ground', 'format'):
                unique.setdefault(key, set()).add(v[key])
            if v['boss']:
                for key in ('star', 'style', 'format'):
                    unique.setdefault('boss ' + key, set()).add(v[key])
            for p in C.RIVAL:
                names.add(v[p+'n'])
                unique.setdefault('people', set()).add(v[p+'n'])
            act(v, 'win')
            if not v['active']: break
            unique.setdefault('shops', set()).add(tuple(v[d+'kind'] for d in C.CARDS))
            buy(v, habit, rng, counts)
            cash.append(v['bills'])
            act(v, 4)
        unique.setdefault('routes', set()).add(tuple(grounds))
        counts['names'] += len(names)
    return [mean(g) for g in gaps], mean(cash), counts, {k: len(s) for k, s in unique.items()}


if __name__ == '__main__':
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    for habit in HABITS:
        gaps, cash, counts, unique = runs(n, habit)
        print(habit, 'rating gaps', ' '.join(f'{v:+.1f}' for v in gaps), 'mean cash left', round(cash))
        print('per run', {k: round(x/n, 2) for k, x in counts.items()})
        print('distinct', unique)
