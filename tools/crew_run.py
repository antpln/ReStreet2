"""Street Run: a crew of four, a shop between matches, two lives, fifteen wins. Generates the mod's players and menus as plain data.

A run is dealt while it is played, from one saved row of random numbers: people (a name, a look, abilities), rival crews (a name, a style, a
strip, four people), the ground, the ball and what decides the match, and the shop's cards. The mod adds eight players to the game, four for
each side, who become the people of the next match (the action dress); the player's own teams and save are not touched.
"""
import math

import crew_names
from menu_content import section

STATS = ("pace", "shooting", "skill", "defence", "strength")
S = "abcde"  # the abilities in the names of values: a pace ... e strength
WINS, LIVES, BOSS = 15, 2, 5  # wins that end a run, lives, and every how many matches a star's crew waits
CREW, RIVAL = [f"c{i}" for i in range(4)], [f"r{i}" for i in range(4)]
CARDS = [f"d{k}" for k in range(3)]
UPGRADE, TRADE, RESHAPE, UNKNOWN, STAR = 1, 2, 3, 4, 5
KINDS = ["", "Upgrade", "Trade", "Reshape", "Unknown", "Star"]

# What a person is good at, around the level of the moment. The last four are goalkeepers: only defence and strength count in goal.
TYPES = [
    (18, -2, 2, -12, -6), (-2, 19, 0, -12, -5), (4, 0, 19, -15, -8), (-10, -14, -5, 20, 9), (-12, 0, -10, 5, 17), (0, 0, 0, 0, 0),
    (13, -6, 11, -10, -8), (9, 14, -3, -15, -5), (9, -8, -2, 7, -6), (-6, -7, 11, 13, -11), (-2, 9, -15, -5, 13), (22, -12, -12, -10, 12),
    (-12, 13, 12, -8, -5), (6, 4, 4, -20, 6), (-8, -6, -8, 11, 11), (3, -14, 16, 6, -11),
    (15, -14, -9, 12, -4), (-8, 14, -8, 13, -11), (-15, -8, 15, -4, 12), (10, 9, -16, 5, -8),
    (6, -16, 5, -9, 14), (-14, 5, 6, 12, -9), (-4, 15, -7, -17, 13), (7, -10, 9, 6, -12),
    (-34, -40, -32, 4, -5), (-30, -40, -34, -2, 4), (-36, -40, -32, 10, -15), (-27, -37, -35, -8, 12)]
KEEPER_TYPES = 4
FIELD = len(TYPES) - KEEPER_TYPES
# How a crew plays: what everybody has more or less of, and how far its best stands out from the others. crew_names.CREWS has their names.
STYLES = [
    ((12, -3, 2, -6, -5), 0), ((-9, -1, -8, 6, 12), 0), ((2, 0, 13, -9, -6), 0), ((-6, -9, -2, 14, 3), 0), ((-1, 13, -1, -7, -4), 0),
    ((0, 0, 0, 0, 0), 18), ((0, 0, 0, 0, 0), 0), ((0, 0, 0, 0, 0), 9), ((-3, 2, -7, 1, 7), 5), ((5, 5, 3, -9, -4), 6),
    ((8, -7, 8, -3, -6), 3), ((-4, -10, -4, 9, 9), 4), ((-3, 9, -6, -7, 7), 7),
    ((7, 6, -2, -6, -5), 15), ((-5, 3, 10, -7, -1), 14), ((-7, -6, 2, 7, 4), 16)]
BOSS_STYLES = (5, 13, 14, 15)
# Team, the player whose strip its crew wears, its goalkeeper's, and the strip's colour: two crews of one colour never meet.
WHITE, YELLOW, RED, BLUE, GREEN = range(5)
SIDES = [(120, 263, 263, WHITE), (0, 15, 1, YELLOW), (20, 22, 24, YELLOW), (160, 341, 343, RED), (150, 320, 321, WHITE), (140, 301, 305, RED),
         (10, 51, 44, WHITE), (30, 62, 64, BLUE), (40, 81, 82, WHITE), (180, 370, 363, WHITE), (50, 101, 104, BLUE), (70, 147, 152, GREEN),
         (80, 170, 160, GREEN), (90, 181, 185, RED), (130, 281, 285, BLUE), (190, 402, 400, BLUE), (60, 122, 132, RED), (100, 210, 209, RED),
         (170, 381, 383, YELLOW), (110, 220, 227, BLUE), (240, 601, 613, GREEN), (220, 421, 429, RED), (230, 441, 448, BLUE)]
# A star leads each boss crew under their own name, and can then be had in the next shop.
STARS = [(42, "Rooney", 11), (61, "Henry", 0), (80, "Ballack", 5), (22, "Ronaldinho", 6), (40, "Beckham", 12), (62, "Vieira", 14), (26, "Cafu", 8),
         (51, "Gerrard", 5), (69, "Makelele", 3), (262, "Tevez", 6), (33, "Adriano", 10), (340, "Eto'o", 7), (21, "R. Carlos", 1), (210, "Raul", 7),
         (322, "Nedved", 12), (260, "Riquelme", 2), (381, "Ibrahimovic", 12), (52, "Lampard", 1), (65, "Zidane", 2), (600, "Zico", 2),
         (601, "Sanchez", 7), (602, "Cantona", 12), (603, "Beckenbauer", 14), (604, "Baresi", 3), (605, "Gascoigne", 12), (609, "Voller", 7),
         (611, "Hagi", 12), (612, "Koeman", 9), (615, "Papin", 1),
         (20, "Ronaldo", 7), (23, "Kaka", 6), (41, "Owen", 7), (100, "Totti", 12), (103, "Del Piero", 12), (111, "Pirlo", 9),
         (181, "Deco", 15), (182, "C. Ronaldo", 6), (187, "Figo", 2), (201, "Torres", 7), (380, "Larsson", 10), (614, "Brehme", 8)]
GOALKEEPERS = [1, 14, 24, 35, 44, 54, 64, 75, 82, 95, 104, 109, 132, 133, 140, 152, 160, 175, 185, 194, 209, 211, 227, 229, 269, 270, 285, 295, 305,
               315, 321, 323, 343, 355, 363, 375, 383, 395, 400, 415, 429]
LOOKS = [n for first, end in ((0, 16), (20, 36), (40, 56), (60, 76), (80, 96), (100, 116), (120, 136), (140, 156), (160, 176), (180, 196), (200, 216),
                              (220, 236), (260, 276), (280, 296), (300, 316), (320, 336), (340, 356), (360, 376), (380, 396), (400, 416), (420, 431), (440, 450)) for n in range(first, end)]
GROUNDS = ["marseill", "newyork", "brazil", "cameroon", "amsterda", "roma", "berlin", "barra", "mexico", "westway"]
# What decides a match: the game's end, its target or seconds, and how the screen before the match says it.
FORMATS = [("goals", 3, "To 3 goals"), ("goals", 4, "To 4 goals"), ("goals", 5, "To 5 goals"), ("time", 120, "2 minutes"), ("time", 180, "3 minutes"),
           ("time", 240, "4 minutes"), ("goal difference", 2, "Lead by 2"), ("goal difference", 3, "Lead by 3"),
           ("goals", 6, "To 6 goals"), ("time", 90, "90 seconds"), ("time", 150, "150 seconds")]
BOSS_FORMATS = (2, 4, 5, 6, 8)
UP, DOWN, INK, PAPER = "#1c6e1c", "#a01c14", "#000000", "#ffffff"
LOOK = {"like": "f_RTS_i_Swap", "background": "f_bg_RTS"}


def put(**v): return {"set": v}
def go(key, **more): return {"open": key, "replace": True, **more}
def when(test, *yes, other=()): return {"if": test, "then": list(yes), "else": list(other)}
def ref(expr): return {"value": expr}
def pull(name, of): return {"random": name, "of": of, "stream": "seed"}
def row(label, *actions, **fields): return {"text": label, "do": list(actions), **fields}


def one_of(which, values):
    """One of these values by number: the menus' expressions have no lists of values."""
    *first, last = values
    return "".join(f"{which} == {k} ? {v} : (" for k, v in enumerate(first)) + str(last) + ")" * len(first)


def prime(n):
    """The largest prime up to n: any step through that many things meets each before it meets one twice."""
    return next(p for p in range(n, 1, -1) if all(p % d for d in range(2, math.isqrt(p) + 1)))


def average(p): return f"int(({' + '.join(p + s for s in S)}) / 5 + 0.5)"
def in_goal(p): return f"int(({p}d * 3 + {p}e * 2) / 5 + 0.5)"
def best(p): return f"max({average(p)}, {in_goal(p)})"
def whole(four): return f"int(({in_goal(four[0])} + {' + '.join(average(p) for p in four[1:])}) / 4 + 0.5)"


class Mode:
    def __init__(self, name, title):
        self.name, self.title = name, title
        stars = {n for n, _, _ in STARS}
        faces = [n for n in LOOKS if n not in stars and n not in GOALKEEPERS]
        self.faces, self.keepers, self.people = faces[:prime(len(faces))], GOALKEEPERS[:prime(len(GOALKEEPERS))], crew_names.PEOPLE[:prime(len(crew_names.PEOPLE))]
        half = lambda things, n: things[200 * n:200 * n + 200]
        self.tables = {
            "people1": half(self.people, 0), "people2": half(self.people, 1), "people3": half(self.people, 2) or ["Kano"], "fronts": crew_names.FRONT,
            "faces1": half(self.faces, 0), "faces2": half(self.faces, 1) or [self.faces[0]], "keepers": self.keepers,
            "adjectives": [w for line in crew_names.CREWS for w in line], "gangs": crew_names.GANGS,
            "sides": [t for t, *_ in SIDES], "strips": [p for _, p, _, _ in SIDES], "gloves": [p for _, _, p, _ in SIDES], "colours": [c for *_, c in SIDES],
            "stars": [p for p, _, _ in STARS], "starnames": [n for _, n, _ in STARS], "startypes": [t for *_, t in STARS],
            "grounds": [{"stadium": g} for g in GROUNDS], "formats": [t for *_, t in FORMATS], "kinds": KINDS, "gaps": [g for _, g in STYLES],
            **{f"type{s}": [t[k] for t in TYPES] for k, s in enumerate(S)}, **{f"style{s}": [t[k] for t, _ in STYLES] for k, s in enumerate(S)}}
        person = lambda p: {f"{p}n": "", f"{p}l": 0, **{p + s: 0 for s in S}}
        self.values = {"seed": "", **{f"e{k}{x}": 0 for k in range(3) for x in S}, "nkind": 0, "ncost": 0, "best": 0, "runs": 0, "titles": 0, "active": 0, "at": 0, "wins": 0, "lives": 0, "bills": 0, "roll": 0, "home": 0, "side": 0,
                       "met": 0, "namestep": 1, "facestep": 1, "sidestep": 1, "keepermet": 0, "starstep": 1, "star": 0, "foe": "", "style": 0, "ground": 0, "route": 0, "flips": 0, "groundstep": 1, "ball": 1,
                       "format": 0, "boss": 0, "level": 0, "won": 0, "pay": 0, "flair": 0, "x": 0, "y": 0, "z": 0, "drop": 1, "pick": 0, "played": 0,
                       **{k: v for p in (*CREW, *RIVAL, *CARDS, "o", "n") for k, v in person(p).items()},
                       **{f"{d}{k}": 0 for d in CARDS for k in ("kind", "who", "stat", "gain", "cost")}}

    # -- what is dealt
    def person(self, p, level, place="any", style=""):
        """A new person in the values of p: for the goal, the field, or whatever they turn out to be good at. Names and faces go through their
        whole lists before one comes back."""
        names, faces = len(self.people), len(self.faces)
        out = [put(met="met + 1"), put(x=f"(met * namestep) % {names}"), pull("y", 5 * len(crew_names.FRONT)),
               put(**{p + "n": f'(y < {len(crew_names.FRONT)} ? fronts(y) + " " : "") + (x < 200 ? people1(x) : (x < 400 ? people2(x - 200) : people3(x - 400)))'})]
        face = [put(x=f"(met * facestep) % {faces}"), put(**{p + "l": "x < 200 ? faces1(x) : faces2(x - 200)"})]
        glove = [put(keepermet="keepermet + 1"), put(**{p + "l": f"keepers((keepermet * facestep) % {len(self.keepers)})"})]
        if place == "goal": out += [pull("z", KEEPER_TYPES), put(z=f"z + {FIELD}"), *glove]
        elif place == "field": out += [pull("z", FIELD), *face]
        else: out += [pull("z", len(TYPES)), when(f"z >= {FIELD}", *glove, other=face)]
        return out + self.abilities(p, level, "z", style)

    def abilities(self, p, level, kind, style=""):
        # one number of 0 to 59048 is five of 0 to 8
        noise = lambda k: f"(int(y / {9 ** k}) % 9 - 4)"
        return [pull("y", 9 ** 5), put(**{p + s: f"min(99, max(5, int({level} + type{s}({kind}) + {noise(k)} + {f'style{s}({style})' if style else 0})))" for k, s in enumerate(S)})]

    def rivals(self):
        """The next crew, its strip, the ground, the ball and what decides the match."""
        def choose(key, pool, bosses):
            # Skip the previous entry without retrying a draw. Boss pools may overlap it too.
            return [when("boss", pull("x", len(bosses)), put(y=one_of("x", bosses)),
                         when(f"y == {key}", put(y=one_of("x", bosses[1:] + bosses[:1]))), put(**{key: "y"}),
                         other=[when("played == 1", pull(key, len(pool)), other=[
                             pull("x", len(pool) - 1), put(**{key: f"({key} + 1 + x) % {len(pool)}"})])])]

        out = [put(boss=f"wins % {BOSS} == {BOSS - 1} ? 1 : 0", played="played + 1"), *choose("style", STYLES, BOSS_STYLES),
               pull("x", 8), pull("y", len(crew_names.GANGS)), put(foe='adjectives(style * 8 + x) + " " + gangs(y)'),
               *[when("!%d || side == home || colours(side) == colours(home)" % (k > 0), put(side=f"(side + sidestep) % {len(SIDES)}")) for k in range(12)],
               when(f"played == {len(GROUNDS) + 1}", pull("x", 3),
                    put(groundstep="x == 0 ? 10 - groundstep : (x == 1 ? (groundstep * 3) % 10 : (groundstep * 7) % 10)")),
               # A five-bit draw swaps the grounds of each opposite pair, preserving the full circuit.
               put(route=f"(route + groundstep) % {len(GROUNDS)}"),
               put(x=one_of("route % 5", (1, 2, 4, 8, 16))), put(ground="(route + 5 * (int(flips / x) % 2)) % 10"),
               pull("ball", 13), put(ball="ball + 1"),
               *choose("format", FORMATS, BOSS_FORMATS),
               put(level=RIVAL_LEVEL)]
        for i, p in enumerate(RIVAL):
            out += self.person(p, f"level + gaps(style) * {('0', '1', '(0 - 0.3)', '(0 - 0.3)')[i]}", "field" if i else "goal", "style")
        return out + [when("boss", put(star=f"(star + starstep) % {len(STARS)}"), put(r1n="starnames(star)", r1l="stars(star)"), *self.abilities("r1", STAR_LEVEL, "startypes(star)"))]

    def shop(self):
        """Three cards. What is dealt gets riskier as the run goes on; a star nobody bought stays until the next match."""
        out = []
        for d in CARDS:
            t = f"{d}kind"
            capped = one_of(d + "who", [f"({' + '.join(p + s for s in stats)} == {99 * len(stats)})"
                                        for p, stats in zip(CREW, ("de", S, S, S))])
            deal = [pull("x", 100), put(**{t: f"x < {ODDS[0]} ? {UPGRADE} : (x < {ODDS[1]} ? {TRADE} : (x < {ODDS[2]} ? {RESHAPE} : {UNKNOWN}))"}),
                    when(f"{t} == {UPGRADE} || {t} == {RESHAPE}",
                         pull(f"{d}who", 4), pull(f"{d}stat", 5), when(f"{d}who == 0", put(**{f"{d}stat": f"3 + {d}stat % 2"})), pull("x", 8),
                         put(**{f"{d}gain": f"{t} == {UPGRADE} ? {UPGRADE_GAIN} : {RESHAPE_GAIN}"}), put(**{f"{d}cost": f"{t} == {UPGRADE} ? {UPGRADE_COST.format(gain=d + 'gain')} : {RESHAPE_COST}"}),
                         when(capped, put(**{t: TRADE}))),
                    when(f"{t} == {TRADE}", pull("x", 13), put(**{f"{d}gain": "x"}), put(**{f"{d}cost": TRADE_COST.format(gain=d + "gain")}), *self.person(d, TRADE_LEVEL.format(gain=d + "gain"))),
                    when(f"{t} == {UNKNOWN}", pull("x", 100), put(**{f"{d}gain": UNKNOWN_GAIN}), put(**{f"{d}cost": UNKNOWN_COST}), *self.person(d, f"level + {d}gain"))]
            out.append(when(f"{t} != {STAR}", *deal))
        return [*out, *self.refresh(), put(at=1)]

    def refresh(self):
        """An upgrade is for a place in the crew: its card shows who stands there now, what they are (e0a) and what they would become (d0a)."""
        out = []
        for d in CARDS:
            change = {s: f"({d}stat == {k} ? {d}gain : ({d}kind == {RESHAPE} && ({d}stat == {(k + 4) % 5} || {d}stat == {(k + 2) % 5}) ? 0 - int({d}gain * {RESHAPE_LOSS}) : 0))" for k, s in enumerate(S)}
            old = d.replace("d", "e")
            # A second purchase can cap the ability on a card still for sale. Try the other
            # abilities in order, staying within defence and strength for the keeper.
            target = one_of(d + "stat", [old + s for s in S])
            rotate = put(**{d + "stat": f"{d}who ? ({d}stat + 1) % 5 : 7 - {d}stat"})
            out.append(when(f"{d}kind == {UPGRADE} || {d}kind == {RESHAPE}",
                            *[when(f"{d}who == {i}", put(**{old + s: p + s for s in S}, **{d + "n": p + "n", d + "l": p + "l"})) for i, p in enumerate(CREW)],
                            *[when(f"({target}) == 99", rotate) for _ in range(4)],
                            when(f"({target}) == 99", put(**{d + "kind": 0}),
                                 other=[put(**{d + s: f"min(99, max(5, {old}{s} + {change[s]}))" for s in S})]),
                            other=[put(**{old + s: d + s for s in S})]))
        return out

    def new_run(self):
        out = [put(active=1, at=0, wins=0, lives=LIVES, bills=0, roll=REROLL, played=0, met=0, keepermet=0, boss=0, won=0, runs="runs + 1", level=START_LEVEL), {"shuffle": "seed"},
               pull("met", len(self.people)), pull("keepermet", len(self.keepers)),  # where the lists begin; up to a hundred people come after
               pull("namestep", len(self.people) - 1), pull("facestep", len(self.keepers) - 1), pull("sidestep", len(SIDES) - 1), pull("starstep", len(STARS) - 1),
               pull("home", len(SIDES)), pull("side", len(SIDES)), pull("star", len(STARS)), pull("route", len(GROUNDS)), pull("flips", 32), pull("x", 4),
               put(groundstep=one_of("x", (1, 3, 7, 9)), namestep="namestep + 1", facestep="facestep + 1", sidestep="sidestep + 1", starstep="starstep + 1")]
        for i, p in enumerate(CREW):
            out += self.person(p, START_LEVEL, "field" if i else "goal")
        return out + self.rivals()

    # -- what is seen
    def card(self, name, look, head, number, red=False, own=None, hidden=None, price=None, keeper=None):
        """The game's card, around the middle of its top edge."""
        back = {"x": -49, "y": 0, "width": 98, "height": 172}
        out = [{"art": "blue card", **back, "if": own}, {"art": "red card", **back, "if": f"!{own}"}] if own else [{"art": "red card" if red else "blue card", **back}]
        face = {"picture": {"player": ref(look)}, "x": -42, "y": 16, "width": 84, "height": 84}
        out += [face] if hidden is None else [{**face, "if": f"!({hidden})"}, {"text": "?", "x": -42, "y": 14, "width": 84, "align": "centre", "size": 76, "colour": PAPER, "if": hidden}]
        out += [{"art": "wood", "x": -43, "y": 122, "width": 86, "height": 42}, {"art": "tape", "x": -55, "y": 97, "width": 110, "height": 26},
                {"text": name, "x": -55, "y": 98, "width": 110, "align": "centre", "size": 19, "colour": INK},
                {"art": "brush", "x": -56, "y": -14, "width": 112, "height": 32},
                {"text": head, "x": -55, "y": -11, "width": 110, "align": "centre", "size": 19, "colour": PAPER},
                {"text": number, "x": -43, "y": 122, "width": 86, "align": "centre", "size": 34, "colour": INK}]
        if keeper: out.append({"art": "keeper icon", "x": -44, "y": 20, "width": 24, "height": 24, "if": keeper})
        if price:
            out += [{"art": "tag", "x": -36, "y": 158, "width": 72, "height": 32}]
            out += [{"text": "{" + price + "}", "x": -36, "y": 162, "width": 72, "align": "centre", "size": 21, "colour": c, "if": t} for c, t in ((INK, f"{price} <= bills"), (DOWN, f"{price} > bills"))]
        return out

    def panel(self, now, was=None, hidden="0"):
        """The five abilities on the game's paper: the bar goes from what was to what is, and the number says which way."""
        was = was or now
        out = [{"art": "panel", "x": 402, "y": 108, "width": 190, "height": 244}]
        icons = (("speed icon", 30, 27), ("shot icon", 34, 19), ("tricks icon", 21, 32), ("defence icon", 27, 29), ("power icon", 26, 27))
        for k, (icon, w, h) in enumerate(icons):
            y, n, o = 139 + k * 43, now(S[k]), was(S[k])
            out += [{"art": icon, "x": 430 - w / 2, "y": y - h / 2, "width": w, "height": h}, {"bar": f"({hidden}) ? 0 : ({n})", "from": f"({hidden}) ? 0 : ({o})", "x": 449, "y": y, "width": 92}]
            number = {"text": "{" + n + "}", "x": 540, "y": y - 13, "width": 36, "align": "centre", "size": 20}
            tests = [(INK, f"({n}) == ({o})")] + ([(UP, f"({n}) > ({o})"), (DOWN, f"({n}) < ({o})")] if was is not now else [])
            out += [{**number, "colour": c, "if": f"!({hidden}) && ({t})" if hidden != "0" else t} for c, t in tests]
            if hidden != "0": out.append({**number, "text": "?", "colour": INK, "if": hidden})
        return out

    def purse(self):
        return [{"art": "tag", "x": 478, "y": 60, "width": 108, "height": 44}, {"text": "{bills}", "x": 478, "y": 65, "width": 108, "align": "centre", "size": 32, "colour": INK}]

    def score(self, test="1"):
        """Wins and lives, on the paper beside the rows and in line with them."""
        base = {"x": 138, "width": 100, "size": 25, "colour": "#333333", "if": test}
        return [{**base, "text": "{wins}/%d" % WINS, "y": 360}, {**base, "text": '{lives} {lives == 1 ? "life" : "lives"}', "y": 389}]

    def rows(self, cards=0, **more): return {"x": 280, "y": 374, "step": 29, "count": 2, "value_x": 480, "cards": cards, **more}

    def beside(self, at, k, words, short="0"):
        """What a row costs, at its right end: white on the game's brush while the cursor is on it, which is at `at` then."""
        base = {"text": words, "x": 420, "y": 360 + 29 * k, "width": 80, "align": "right", "size": 25}
        return [{**base, "colour": PAPER, "if": f"cursor == {at}"}, {**base, "colour": "#333333", "if": f"cursor != {at} && !({short})"}, {**base, "colour": DOWN, "if": f"cursor != {at} && ({short})"}]

    # -- what the rows do
    def play(self):
        """The eight people of the match become players of the game, and it starts."""
        out = [put(at=2)]
        for side, four, strip in (("c", CREW, "home"), ("r", RIVAL, "side")):
            for i, p in enumerate(four):
                out.append({"dress": {"player": self.player(side, i), "like": ref(p + "l"), "kit": ref(f"{'strips' if i else 'gloves'}({strip})"), "last_name": "{%sn}" % p, "number": f"{p}l % 88 + 11" if i else 1,
                                      "position": i, "stats": {n: p + x for n, x in zip(STATS, S)}}})
        for k, (end, amount, _) in enumerate(FORMATS):
            m = {"home": ref("sides(home)"), "away": ref("sides(side)"), "stadium": ref("grounds(ground)"), "home_players": [self.player("c", i) for i in range(4)], "away_players": [self.player("r", i) for i in range(4)],
                 "difficulty": ref(DIFFICULTY), "end": end, "seconds" if end == "time" else "target": amount, "ball": ref("ball"), "then": "result"}
            out.append(when(f"format == {k}", {"match": m}))
        return out

    def player(self, side, i): return f"{self.name}_{side}{i}"

    def settle(self):
        """What the match is worth, once."""
        star = CARDS[2]
        won = [put(wins="wins + 1", pay=WIN_PAY, flair=STYLE_PAY, roll=REROLL), put(bills="bills + pay + flair", best="max(best, wins)"),
               when(f"wins >= {WINS}", put(active=0, titles="titles + 1", at=0),
                    other=[put(**{star + "kind": 0}), when("boss", put(**{star + "kind": STAR, star + "cost": STAR_COST, **{star + x: f"r1{x}" for x in "nl" + S}})), *self.shop()])]
        return [put(won='match_state == "finished" && match_winner == "home" ? 1 : 0', at=0),
                when("won", *won, other=[put(lives="lives - 1", pay=0, flair=0), when("lives <= 0", put(active=0), other=self.rivals())])]

    def buy(self, k):
        d = CARDS[k]
        now = [when(f"{d}who == {i}", put(**{p + x: d + x for x in S})) for i, p in enumerate(CREW)]
        return when(f"{d}cost <= bills",
                    when(f"{d}kind == {UPGRADE} || {d}kind == {RESHAPE}", put(bills=f"bills - {d}cost"), *now, put(**{f"{d}kind": 0}), *self.refresh(),
                         other=[put(pick=k, drop=1, nkind=f"{d}kind", ncost=f"{d}cost", **{"n" + x: d + x for x in "nl" + S}), {"open": "swap"}]))

    def swap(self):
        return [put(bills="bills - ncost"), *[when(f"drop == {i}", put(**{"o" + x: p + x for x in "nl" + S}), put(**{p + x: "n" + x for x in "nl" + S})) for i, p in enumerate(CREW)],
                *[when(f"pick == {k}", put(**{f"{d}kind": 0})) for k, d in enumerate(CARDS)], *self.refresh(), when(f"nkind == {UNKNOWN}", go("reveal"), other=[{"back": True}])]

    def screens(self):
        s = {}
        grow = lambda k, big, small, n: {"scale": ref(f"cursor == {k} ? {big} : {small}"), "opacity": ref(f"cursor == {k} || cursor >= {n} ? 100 : 72")}

        # the crew: four cards, and into the next match
        crew_cards = lambda known: [self.card('{%s ? %sn : "?"}' % (known, p), p + "l", "Keeper" if i == 0 else "Player", '{%s ? %s : "?"}' % (known, average(p) if i else in_goal(p)), hidden=None if known == "1" else f"!{known}")
                              for i, p in enumerate(CREW)]
        crew = [{"group": card, "x": 100 + 84 * i, "y": ref(f"cursor == {i} ? 150 : 162"), **grow(i, 92, 80, 4)} for i, card in enumerate(crew_cards("active"))]
        mean = lambda x: f"int((c0{x} + c1{x} + c2{x} + c3{x}) / 4 + 0.5)"
        show = lambda x: f"cursor > 3 ? {mean(x)} : ({one_of('cursor', [p + x for p in CREW])})"
        s["start"] = {"title": self.title, **LOOK, "rows": self.rows(4, first=4),
                      "items": [*[row(f"{i + 1}", **{"if": "active"}) for i in range(4)],
                                row('{active ? "Continue" : "New run"}', when("active", when("at == 1", go("shop"), other=[go("match")]), other=self.new_run())),
                                row('{active ? "Give up" : "How to play"}', when("active", {"ask": "End this run?", "answers": [{"text": "Keep playing"}, {"text": "Give up", "do": [put(active=0)]}]}, other=[{"open": "guide"}]))],
                      "parts": [*crew, *self.panel(show, hidden="!active"), *self.score("active"), *[{"text": t, "x": 138, "y": 360 + 29 * k, "width": 100, "size": 25, "colour": "#333333", "if": "!active"} for k, t in enumerate(("Best", "{best}/%d" % WINS))]]}
        s["guide"] = {"title": "How to play", **LOOK, "rows": self.rows(), "items": [row("Back", {"back": True})], "parts": [
            {"text": t, "x": 104, "y": 130 + 42 * k, "width": 420, "size": 23, "colour": INK} for k, t in enumerate((
                f"Win {WINS} matches with a crew of four.", "Every win pays. Style pays more.", "Spend it all in the shop, or save it.", f"Two defeats end the run.", "Every fifth crew has a star."))]}

        # the match: the game's own line-up
        parts = []
        for side, four, x in (("home", CREW, 240), ("away", RIVAL, 353)):
            for i, p in enumerate(four):
                parts += [{"text": "{%sn}" % p, "in": f"{side}lineup_mc/player{i}_txt"}, {"text": "{%s}" % (in_goal(p) if i == 0 else average(p)), "in": f"{side}lineup_mc/rating{i}_txt", "outline": True},
                          {"picture": {"face": ref(p + "l")}, "x": x, "y": 142 + 71 * i, "width": 52, "height": 58}]
            parts += [{"text": "{%s}" % whole(four), "in": f"{side}rating_mc/{side}rating_txt"}]
        parts += [{"text": self.title, "in": "hometeam_text"}, {"text": "{foe}", "in": "awayteam_text"}, {"text": "{wins + 1}/%d" % WINS, "in": "home_fg"}, {"text": "{formats(format)}", "in": "away_fg"},
                  {"picture": {"team": ref("sides(home)")}, "x": 46, "y": 112, "width": 38, "height": 26}, {"picture": {"team": ref("sides(side)")}, "x": 553, "y": 114, "width": 38, "height": 26},
                  {"text": '{lives} {lives == 1 ? "life" : "lives"}', "x": 114, "y": 86, "width": 80, "size": 22, "colour": INK}]
        s["match"] = {"title": "Starting Four", "like": "f_GAME_i_0200", "background": "f_bg_RTS", "rows": {"x": 268, "y": 600, "count": 1}, "items": [row("Play", *self.play())], "parts": parts}

        # what the match paid
        def line(k, words, amount, test):
            return {"group": [{"art": "tape", "x": 0, "y": 0, "width": 262, "height": 36}, {"text": words, "x": 20, "y": 4, "width": 150, "size": 24, "colour": INK},
                              {"text": amount, "x": 112, "y": 4, "width": 128, "align": "right", "size": 24, "colour": INK}], "x": 108, "y": 138 + 46 * k, "if": test}
        s["result"] = {"title": '{active ? (won ? "Victory" : "Defeat") : (won ? "Champions" : "Run over")}', **LOOK, "rows": {**self.rows(), "count": 1},
                       "open": [when("at == 2", *self.settle())],
                       "items": [row('{active ? (won ? "Shop" : "Next match") : "Done"}', when("active", when("won", go("shop", save=True), other=[go("match", save=True)]), other=[go("start", save=True)]))],
                       "parts": [line(0, "Score", "{match_home_score} - {match_away_score}", 'active && match_state == "finished"'),
                                 line(0, "Match left", "", 'active && match_state != "finished"'), line(1, "Win", "+{pay}", "active && won"), line(2, "Style", "+{flair}", "active && won"),
                                 line(3, "{r1n}", "{d2cost}", "active && won && boss"),
                                 *[{"group": card, "x": 142 + 116 * i, "y": 134, "scale": 108, "if": "!active"} for i, card in enumerate(crew_cards("1"))],  # how far they got
                                 *self.purse(), *self.score()]}

        # the shop
        parts = []
        for k, d in enumerate(CARDS):
            t, slot = f"{d}kind", f"({d}kind == {UPGRADE} || {d}kind == {RESHAPE})"
            parts.append({"group": self.card('{%s == %d ? "?" : %sn}' % (t, UNKNOWN, d), d + "l", "{kinds(%s)}" % t,
                                             '{%s == %d ? "?" : (%s ? (%swho ? %s : %s) : %s)}' % (t, UNKNOWN, slot, d, average(d), in_goal(d), best(d)),
                                             own=slot, hidden=f"{t} == {UNKNOWN}", price=f"{d}cost", keeper=f"{t} != {UNKNOWN} && ({slot} ? {d}who == 0 : {in_goal(d)} > {average(d)})"),
                          "x": 124 + 108 * k, "y": ref(f"cursor == {k} ? 124 : 136"), **grow(k, 112, 98, 3), "if": f"{t} > 0"})
        s["shop"] = {"title": "Shop", **LOOK, "rows": self.rows(3),
                     "items": [*[row(f"{k + 1}", self.buy(k), **{"if": f"{d}kind > 0"}) for k, d in enumerate(CARDS)],
                               row("Reroll", when("bills >= roll", put(bills="bills - roll", roll=f"roll + {REROLL}"), *self.shop())), row("Next match", put(at=0), *self.rivals(), go("match"))],
                     "parts": [*parts, *self.panel(lambda x: one_of("cursor", [d + x for d in CARDS] + [mean(x)]), lambda x: one_of("cursor", [f"e{k}{x}" for k in range(3)] + [mean(x)]),
                                                   hidden=one_of("cursor", [f"{d}kind == {UNKNOWN}" for d in CARDS] + ["0"])),
                               *self.beside(3, 0, "{roll}", "roll > bills"), *self.purse(), *self.score()]}

        # who makes room for a newcomer
        old = lambda x: one_of("drop", [p + x for p in CREW])
        rating = lambda x: f"drop ? {average(x)} : {in_goal(x)}"
        two = lambda dropped, number, hidden: [
            {"group": self.card("{%s}" % dropped("n"), dropped("l"), "Drop", number, keeper="!drop"), "x": 162, "y": 130, "scale": 112},
            {"group": self.card('{%s ? "?" : nn}' % hidden, "nl", "Add", '{%s ? "?" : (%s)}' % (hidden, rating("n")), red=True, hidden=hidden, keeper=f"!drop && !({hidden})"), "x": 320, "y": 130, "scale": 112}]
        unseen = f"nkind == {UNKNOWN}"
        turn = [put(drop="(drop + by + 4) % 4"), {"sound": "kCMN_MENU_FOCUS"}]
        s["swap"] = {"title": "Who goes?", **LOOK, "rows": self.rows(),
                     "items": [row("Swap", *self.swap(), turn=turn), row("Don't swap", {"back": True}, turn=turn)],
                     "parts": [*two(old, "{%s}" % one_of("drop", [in_goal(CREW[0]), *(average(p) for p in CREW[1:])]), unseen),
                               *[{"art": "arrow", "x": x, "y": 200, "width": 30, "height": 24, "turn": a} for x, a in ((74, 90), (222, -90))],
                               *self.panel(lambda x: f"{unseen} ? {old(x)} : n{x}", old), *self.beside(0, 0, "{ncost}"), *self.purse(), *self.score()]}
        s["reveal"] = {"title": "Unknown", **LOOK, "rows": {**self.rows(), "count": 1}, "items": [row("Continue", {"back": True})],
                       "parts": [*two(lambda x: "o" + x, "{%s}" % rating("o"), "0"), *self.panel(lambda x: "n" + x, lambda x: "o" + x), *self.purse(), *self.score()]}
        for d in s.values():  # the game's paper behind the buttons
            if d["like"] == LOOK["like"]: d["parts"].insert(0, {"art": "prompt bar", "x": 0, "y": 410, "width": 613, "height": 41})
        return s

    def content(self):
        players = {self.player(side, i): {"like": 14 if i == 0 else 15, "first_name": f"QF{side}{i}ABCDEFGHIJKLMNOP".upper(), "last_name": f"QL{side}{i}ABCDEFGHIJKLMNOP".upper(), "number": i + 1,
                                          "position": ("goalkeeper", "defender", "midfielder", "forward")[i], "stats": dict.fromkeys(STATS, 50)} for side in "cr" for i in range(4)}
        return {"players": players, "menus": {"values": self.values, "saved": list(self.values), "tables": self.tables, "screens": self.screens(),
                                              "add": {"f_MAIN_i_0100": [row(self.title, {"open": "start"})]}}}


# The numbers a run is balanced by. `level` is that of the crew just met.
REROLL = 100
START_LEVEL = 47
RIVAL_LEVEL = "44 + wins * 2.7 + boss * 2"
STAR_LEVEL = "min(88, level + 13)"
DIFFICULTY = "min(3, int((wins + 1) / 4))"
WIN_PAY = "340 + wins * 15"
STYLE_PAY = "int(400 * match_home_points / (match_home_points + 4000) / 10) * 10"
ODDS = ("max(26, 44 - wins * 2)", "max(56, 74 - wins * 2)", "max(76, 90 - wins)")  # below: an upgrade, a trade, a reshape; above: an unknown
UPGRADE_GAIN, UPGRADE_COST = "8 + x", "({gain} * 16 + wins * 8)"
RESHAPE_GAIN, RESHAPE_COST, RESHAPE_LOSS = "20 + x", "(180 + wins * 8)", 0.36
TRADE_LEVEL, TRADE_COST = "level - 4 + {gain}", "250 + {gain} * 35 + wins * 10"
UNKNOWN_GAIN, UNKNOWN_COST = "x < 40 ? 6 + int(x / 4) : int((x - 40) / 6) - 14", "300 + wins * 10"
STAR_COST = "800 + wins * 32"


def build(name, title): return Mode("".join(c if c.isalnum() else "_" for c in name.lower()), title).content()


def test_steps(name):
    at = f"f_{section(name)}_"
    return f"""main menu
wait 60
press up
press cross
screen {at}start
wait 100
press cross
wait 60
shot crew
press cross
screen {at}match
wait 100
shot match
press cross
screen f_INGAME_1400 2000
screen f_INGAME_0100 3000
wait 180
shot play
"""
