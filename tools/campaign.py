"""Last Stop: generate a data-only campaign for the native menus."""
import hashlib
import random

from campaign_events import encounters
from menu_content import section

ROLES = ("Keeper", "Anchor", "Creator", "Finisher")
STATS = ("pace", "shooting", "skill", "defence", "strength")
# Each role has four different builds. A player's style also determines the captain bonus.
BUILDS = (
    (("Sweeper", "Wall", "Distributor", "Stopper"), (1, 24, 54, 104), (44, 21, 42, 76, 74)),
    (("Interceptor", "Enforcer", "Libero", "Marker"), (3, 43, 21, 62), (63, 44, 56, 75, 68)),
    (("Winger", "Engine", "Artist", "Architect"), (15, 51, 22, 40), (70, 61, 74, 52, 52)),
    (("Runner", "Target", "Dribbler", "Poacher"), (61, 42, 29, 41), (73, 75, 67, 32, 57)))
LEAGUES = ["Back Alley", "District Cup", "City League", "Regional League", "National League"]
RIVALS = [("Australia", 0), ("Scotland", 190), ("Greece", 180), ("Mexico", 70), ("USA", 110),
          ("Cameroon", 160), ("Sweden", 170), ("Nigeria", 80), ("Portugal", 90), ("Germany", 40),
          ("Spain", 100), ("Italy", 50), ("England", 10), ("France", 30), ("Argentina", 120)]
PITCHES = [("London", "westway"), ("Marseille", "marseill"), ("New York", "newyork"), ("Berlin", "berlin"),
           ("Rome", "roma"), ("Amsterdam", "amsterda"), ("Mexico", "mexico"), ("Cameroon", "cameroon")]
CAPS = dict(energy=6, trust=6, lives=3, boost=1, risk=1)
RED = "#892222"


def put(**v): return {"set": v}
def go(key): return {"open": key, "replace": True}
def when(test, *yes, other=()): return {"if": test, "then": list(yes), "else": list(other)}
def ref(expr): return {"value": expr}
def row(label, *actions, **fields): return {"text": label, "do": list(actions), **fields}
def note(words, y, x=93, **fields): return {"text": words, "x": x, "y": y, **fields}
def art(kind, expr, y=80, size=106):
    return {"picture": {kind: ref(expr)}, "x": 432, "y": y, "width": size, "height": size if kind != "stadium" else 104}


def page(title, items, parts=(), start=(), y=137, count=5):
    return {"title": title, "like": "f_RTS_i_HQ", "background": "f_bg_RTS",
            "rows": {"x": 108, "y": y, "step": 30, "count": count, "value_x": 355},
            "open": list(start), "items": items, "parts": list(parts)}


def pool(name, tables):
    """Each installation of a named campaign gets the same class of recruits and their two trained versions."""
    seed = hashlib.sha256(name.lower().encode()).hexdigest()[:8]
    rng = random.Random(seed)
    names = rng.sample("Vega Pike Grey Silva Cruz Flint Park Kano Vale Moon Beck Lake Nash Reed Moss Shaw Wolf Hart Lima Hill Finn Ford Cole Hale".split(), 16)
    players = {}
    tables.update(names=names, builds=[], faces=[], cards=[], ratings=[], squad=[])
    for role, (builds, faces, base) in enumerate(BUILDS):
        for style, build in enumerate(builds):
            i = role * 4 + style
            tables["builds"].append(build)
            tables["faces"].append(faces[style])
            stats = [n + rng.randint(-5, 5) for n in base]
            stats[(0, 4, 2, 3 if role < 2 else 1)[style]] += 9
            for rank in range(3):
                key = f"ls_{seed}_{i}_{rank}"
                values = [min(99, v + 8 * rank) for v in stats]
                players[key] = {"like": faces[style], "first_name": ("Rookie", "Pro", "Elite")[rank], "last_name": names[i],
                                "position": ("goalkeeper", "defender", "midfielder", "forward")[role],
                                "number": i + 1, "stats": dict(zip(STATS, values))}
                tables["squad"].append({"player": key})
                tables["cards"].append("Pace %d   Shot %d   Skill %d" % tuple(values[:3]))
                tables["ratings"].append("Def %d   Power %d" % tuple(values[3:]))
    return players


def roll(**draws):
    # A small saved stream. All intermediate integers fit in the game's single-precision numbers.
    actions = []
    for key, size in draws.items():
        actions.extend([put(seed="(seed * 173 + 31) % 8192"), put(**{key: f"int(seed * {size} / 8192)"})])
    return actions


def draw():
    return roll(op=2, pitch=8, second=7, target=3, offer=4, contract=3, ball=13) + [
        put(second="(pitch + 1 + second) % 8", tier="int(wins / 3)", boss="wins % 3 == 2 ? 1 : 0",
            rival="tier * 3 + (boss ? 2 : op)", level="min(3, int((tier + boss) / 2))")]


def build(name, title):
    deck = encounters()
    t = dict(roles=list(ROLES), leagues=LEAGUES, ranks=["Rookie", "Pro", "Elite"],
             rivals=[x for x, _ in RIVALS], sides=[n for _, n in RIVALS],
             cities=[x for x, _ in PITCHES], grounds=[{"stadium": v} for _, v in PITCHES],
             perks=["Rest +1 after play", "Loss pays 2 more", "Win earns 2 more XP", "Win earns 3 more fans"],
             contracts=["Score three goals", "Concede at most one", "Fire five shots"])
    players = pool(name, t)
    v = dict(runs=0, best=0, titles=0, seed=1, active=0, drafted=0, pending=0, cash=4, trust=3, energy=6, lives=3,
             xp=0, rep=0, boost=0, risk=0, wins=0, captain=0, slot=0, streak=0, matches=0, story=0, due=0,
             op=0, pitch=0, second=0, target=0, offer=0, contract=0, ball=0, tier=0, boss=0, rival=0, level=0,
             route=0, us=0, them=0, won=0, bonus=0, last=0, trained=0, camp=0, sponsor=0, offset=0, reshuffle=0)
    for i in range(4):
        v.update({f"p{i}": 4*i, f"b{i}": 4*i+1, f"r{i}": 0, f"s{i}": 0})
    s = {}
    reset = {k: x for k, x in v.items() if k not in ("runs", "best", "titles", "seed")}
    new = [put(**reset), put(runs="runs + 1", seed="(runs * 331 + 97) % 8192", cash="4 + min(4, int(best / 3))", active=1),
           *roll(offset=4), go("draft")]
    resume = when("drafted < 4", *[when(f"drafted == {i}", go("draft" if not i else f"draft{i}")) for i in range(4)],
                  other=[when("due", go("story"), other=[go("club")])])
    s["start"] = page(title, [
        row("Continue", resume, **{"if": "active"}),
        row("New run", *new, **{"if": "!active"}),
        row("How to play", {"open": "guide"}),
        row("Retire run", {"ask": "End this run and keep your records?", "answers": [
            {"text": "Keep playing"}, {"text": "Retire", "do": [put(active=0, pending=0)]}]}, **{"if": "active"})],
        [note("Best run   {best}/15", 243), note("National titles   {titles}", 273), note("Runs   {runs}", 303, colour=RED)])
    s["guide"] = page("The climb", [row("Back", {"back": True})], [
        note("Draft four starters. Win three games per league. Three defeats end a run. Quitting costs a life.", 121, width=284, lines=4, size=20),
        note("Train with XP. Rest or rotate to avoid giving away a goal. Each promotion funds future runs.", 221, width=280, lines=4, size=20)], y=331)
    for i, role in enumerate(ROLES):
        base = i * 4
        rows = []
        for j in range(3):
            pick = f"{base} + (offset + {j}) % 4"
            actions = [put(**{f"p{i}": pick, f"b{i}": f"{base} + (offset + 3) % 4", "drafted": i+1})]
            actions += [*roll(offset=4), go(f"draft{i+1}")] if i < 3 else [*draw(), go("club")]
            rows.append(row("{names("+pick+")}", *actions, value="{builds("+pick+")}"))
        focus = f"{base} + (offset + cursor) % 4"
        s["draft" if not i else f"draft{i}"] = page(f"{i+1}/4  {role}", rows, [
            art("player", f"faces({focus})"), note("{cards(("+focus+") * 3)}", 235, size=19),
            note("{ratings(("+focus+") * 3)}", 263, size=19),
            note("{perks(("+focus+") % 4)}", 300, colour=RED, size=19)])
    s["club"] = page("{leagues(tier)}", [
        row('{boss ? "Promotion" : "Fixtures"}', go("fixtures"), value="{wins % 3}/3"),
        row("Squad", go("roster"), value="{xp} XP"), row("Clubhouse", go("camp"), value="{cash} cash"),
        row("League road", go("road"), value="{rep} fans"), row("Run menu", go("start"))],
        [art("team", "sides(rival)"), art("stadium", "grounds(pitch)", 209, 140),
         note("Lives {lives}    Energy {energy}/6", 283), note("Trust {trust}/6    Streak {streak}", 311, colour=RED)])
    s["road"] = page("League road", [
        row(league, go("club"), value='{wins >= %d ? "Won" : (tier == %d ? "Now" : "-")}' % ((i+1)*3, i)) for i, league in enumerate(LEAGUES)],
        [note("Final vs {rivals(tier * 3 + 2)}", 287), note("Wins {wins}   Played {matches}", 315, colour=RED)])
    squad(s)
    fixtures(s)
    stories(s, t, deck)
    settle(s)
    return {"players": players, "menus": {"values": v, "saved": list(v), "tables": t, "screens": s, "add": {
        "f_MAIN_i_0100": [row(title, {"open": "start"})],
        "f_INGAME_i_0200": [row("Match plan", {"open": "plan"}, **{"if": "pending"})]}}}


def squad(s):
    rows = [row(role, go(f"player{i}"), value="{names(p%d)}" % i) for i, role in enumerate(ROLES)]
    s["roster"] = page("Squad", rows + [row("Back", go("club"))],
        [note("Captain   {names(p0)}", 280, **{"if": "captain == 0"}),
         *[note("Captain   {names(p%d)}" % i, 280, **{"if": f"captain == {i}"}) for i in range(1, 4)],
         note("{xp} XP    Trust {trust}/6", 311, colour=RED)])
    for i, role in enumerate(ROLES):
        p, b, r, reserve = f"p{i}", f"b{i}", f"r{i}", f"s{i}"
        swap = [put(slot=p), put(**{p: b, b: "slot"}), put(slot=r), put(**{r: reserve, reserve: "slot"}),
                put(energy="min(6, energy + 2)", trust="max(0, trust - 1)", camp=1)]
        idx = f"({p} * 3 + {r})"
        s[f"player{i}"] = page("{names("+p+")}", [
            row("Train", when(f"{r} < 2 && xp >= 3 + {r} * 3",
                              put(**{r: f"{r} + 1", "xp": f"xp - (3 + {r} * 3)", "trained": "trained + 1"})),
                value='{'+r+' == 2 ? "Max" : (3 + '+r+' * 3) + " XP"}'),
            row("Rotate", when("!camp", *swap), value='{camp ? "Used" : names('+b+')}'),
            row("Captain", put(captain=i), value='{captain == '+str(i)+' ? "Yes" : "No"}'),
            row("Back", go("roster"))],
            [art("player", f"faces(cursor == 1 ? {b} : {p})"),
             note("{ranks("+r+")}  {builds("+p+")}  / {xp} XP", 114, size=18, colour=RED),
             note("{cards("+idx+")}", 266, size=18), note("{ratings("+idx+")}", 290, size=18),
             note("{perks("+p+" % 4)}", 316, size=18, colour=RED, **{"if": "cursor != 1"}),
             note("Swap: +2 energy, -1 trust", 316, size=18, colour=RED, **{"if": "cursor == 1"})], y=154)
    s["camp"] = page("Clubhouse", [
        row("Physio", when("cash >= 2 && energy < 6", put(cash="cash - 2", energy="min(6, energy + 3)")), value="2 cash"),
        row("Team meal", when("cash >= 2 && trust < 6", put(cash="cash - 2", trust="min(6, trust + 2)")), value="2 cash"),
        row("Drills", when("energy >= 2 && !camp", put(energy="energy - 2", xp="min(99, xp + 3)", camp=1)),
            value='{camp ? "Used" : "2 energy"}'),
        row("Fan fund", when("rep >= 6 && lives < 3", put(rep="rep - 6", lives="lives + 1")), value="6 fans"),
        row("Back", go("club"))], [
        note("{cash} cash   {rep} fans   {xp} XP", 280, size=19),
        *[note(text, 310, colour=RED, size=18, **{"if": f"cursor == {i}"}) for i, text in enumerate([
            "Energy {energy}/6    Gain 3", "Trust {trust}/6    Gain 2", "+3 XP instead of rotation", "Lives {lives}/3    Gain 1", "Drills or rotate once per game"])]])


def fixtures(s):
    def play(route):
        m = {"home": "Brazil", "away": ref("sides(rival)"), "stadium": ref("grounds(second)" if route else "grounds(pitch)"),
             "home_players": [ref(f"squad(p{i} * 3 + r{i})") for i in range(4)],
             "difficulty": ref("min(3, level + route)"), "end": "time" if route else "goals",
             "seconds": ref("90 + target * 30"), "target": ref("3 + target"), "ball": ref("ball + 1"),
             "head_start": [ref("us"), ref("them")], "then": "result"}
        return [put(route=route, pending=1), {"match": m}]
    s["fixtures"] = page("Vs {rivals(rival)}", [
        row("Local game", *play(0), value="To {3 + target}"),
        row("Spotlight", *play(1), value="{90 + target * 30} sec"),
        row("Back", go("club"))],
        [art("team", "sides(rival)"), art("stadium", "grounds(cursor == 1 ? second : pitch)", 207, 140),
         note("{cities(cursor == 1 ? second : pitch)}   Start {us} - {them}", 223, size=20),
         note("Win: {cursor == 1 ? 5 : 3} cash   CPU {min(3, level + (cursor == 1 ? 1 : 0)) + 1}/4", 252, size=19),
         note("Bonus: {contracts(contract)}", 282, size=18, colour=RED), note("Energy {energy}/6    Trust {trust}/6", 309, size=18)],
        [put(us="max(boost, trust == 6 ? 1 : 0)", them="max(risk, energy < 2 ? 1 : 0)")])
    s["plan"] = {"pause": True, "title": "MATCH PLAN", "items": [row("Back", {"back": True})],
                 "parts": [note("{leagues(tier)} vs {rivals(rival)}", 214, x=123),
                           note("Bonus: {contracts(contract)}", 250, x=123, colour=RED),
                           note("Lives {lives}   Streak {streak}", 285, x=123)]}


def stories(s, t, deck):
    # One screen per encounter keeps the native movie small. Choose the event once when the result is settled.
    for i, (title, description, choices) in enumerate(deck):
        rows, parts = [], [note(description, 118, width=280, size=18, lines=4)]
        for j, (label, effect, cond, changes) in enumerate(choices):
            changes = {key: f"min({CAPS.get(key, 99)}, max(0, {expr}))" for key, expr in changes.items()}
            tests = [f"({cond})"] if cond is not True else []
            if "lives" in changes: tests.append("lives < 3")
            test = (tests[0] + ' ? lives < 3 : false' if len(tests) > 1 else tests[0] if tests else True)
            rows.append(row(label, when(test, put(**changes), put(due=0), go("club")),
                            value="" if test is True else "{("+test+') ? "" : "N/A"}'))
            parts.append(note(effect, 300, width=282, size=17, lines=2, colour=RED, **{"if": f"cursor == {j}"}))
        s[f"e{i}"] = page(title, rows, parts, y=219)
    s["story"] = page("On the road", [row(title, go(f"e{i}"), **{"if": f"story == {i}"})
                                       for i, (title, _, _) in enumerate(deck)],
                      [note("Cash {cash}    Fans {rep}", 207), note("Trust {trust}/6    Energy {energy}/6", 239),
                       note("Lives {lives}/3    XP {xp}", 271), note("Choose what happens next", 305, size=18, colour=RED)])


def settle(s):
    perk = "captain == 0 ? p0 : (captain == 1 ? p1 : (captain == 2 ? p2 : p3))"
    reward = [
        put(pending=0, matches="matches + 1", camp=0, boost=0, risk=0, slot=f"({perk}) % 4",
            won='match_state == "finished" && match_winner == "home" ? 1 : 0',
            bonus='match_state == "finished" && (contract == 0 ? match_home_goals >= 3 : (contract == 1 ? match_away_goals <= 1 : match_home_shots >= 5)) ? 1 : 0'),
        put(wins="wins + won", lives="lives - (1 - won)", streak="won ? streak + 1 : 0", best="max(best, wins)",
            xp="min(99, xp + 1 + won + bonus * 2 + (slot == 2 ? won * 2 : 0))",
            cash="min(99, cash + (won ? 3 + route * 2 : (slot == 1 ? 3 : 1)))",
            rep="min(99, rep + won * (1 + route + (slot == 3 ? 3 : 0)) + bonus)",
            energy="min(6, max(0, energy - 2) + (slot == 0 ? 1 : 0) + boss * won * 2)",
            trust="min(6, max(0, trust + (won ? 1 : (0 - 1))))"),
        when("wins >= 15 || lives <= 0", put(active=0, titles="titles + (wins >= 15 ? 1 : 0)"),
             other=[put(due=1, last="story"), *roll(story=15), put(story="(last + story + 1) % 16"), *draw()])]
    s["result"] = page('{wins >= 15 ? "Champions" : (lives <= 0 ? "Run over" : (won ? "Victory" : "Defeat"))}', [
        row("Continue", when("active", go("story"), other=[go("start")])),
        row("Score", value="{match_home_score} - {match_away_score}", **{"if": 'match_state == "finished"'}),
        row("Forfeit", value="-1 life", **{"if": 'match_state != "finished"'}),
        row("Bonus", value='{bonus ? "+2 XP" : "Missed"}')],
        [note("Wins {wins}/15   Lives {lives}", 234), note("Cash {cash}   XP {xp}   Fans {rep}", 267, size=20),
         note('{active ? leagues(tier) : "Best run: " + best}', 302, colour=RED)], [when("pending", *reward)])


def test_steps(name):
    return f"""main menu
wait 60
press up
press cross
screen f_{section(name)}_start
wait 100
shot start
press cross
screen f_{section(name)}_draft
wait 60
shot draft
press down
press cross
screen f_{section(name)}_draft1
wait 60
press cross
screen f_{section(name)}_draft2
wait 60
press cross
screen f_{section(name)}_draft3
wait 60
press cross
screen f_{section(name)}_club
wait 60
shot club
press cross
screen f_{section(name)}_fixtures
wait 60
shot fixtures
press cross
screen f_INGAME_1400 2000
screen f_INGAME_0100 2000
wait 180
shot play
press start
screen f_INGAME_0200
wait 60
press up
press cross
screen f_{section(name)}_plan
wait 60
shot plan
"""
