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
# A build's place in its role (0 to 3) is its type. A captain of the same type as the rivals' style cancels what the style does.
TYPES = ["Quick", "Strong", "Flair", "Sharp"]
STYLES = [("Pressing", "The game costs one more energy."), ("Wall", "A win pays one cash less."),
          ("Showboats", "A defeat costs one more trust."), ("Bruisers", "Knocks are far more likely.")]
HURT = "h0 + h1 + h2 + h3"
KNOCK = 2  # games a hurt player must sit out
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
    """Each installation of a named campaign gets the same class of recruits and their trained versions."""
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
            for rank in range(4):
                key = f"ls_{seed}_{i}_{rank}"
                # Both elite paths improve the pro. Quick feet favours pace and technique, power favours finishing and duels.
                gain = [(0,) * 5, (8,) * 5, (24, 11, 23, 13, 10), (10, 21, 10, 19, 21)][rank]
                values = [min(99, v + n) for v, n in zip(stats, gain)]
                players[key] = {"like": faces[style], "first_name": ("Rookie", "Pro", "Quick", "Power")[rank], "last_name": names[i],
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
    return roll(op=2, style=4, pitch=8, second=7, target=3, offer=4, contract=3, ball=13) + [
        put(second="(pitch + 1 + second) % 8", tier="int(wins / 3)", boss="wins % 3 == 2 ? 1 : 0",
            rival="tier * 3 + (boss ? 2 : op)", level="min(3, int((tier + boss) / 2))")]


def build(name, title):
    deck = encounters()
    t = dict(roles=list(ROLES), leagues=LEAGUES, ranks=["Rookie", "Pro", "Quick", "Power"],
             rivals=[x for x, _ in RIVALS], sides=[n for _, n in RIVALS],
             cities=[x for x, _ in PITCHES], grounds=[{"stadium": v} for _, v in PITCHES],
             types=TYPES, styles=[x for x, _ in STYLES], threats=[x for _, x in STYLES],
             perks=["Rest +1 after play", "Loss pays 2 more", "Win earns 2 more XP", "Win earns 3 more fans"],
             contacts=["Nia", "Sol", "Kit", "Paz"], trades=["kit maker", "scout", "coach", "film crew"],
             stakes=["cash", "fans", "XP", "cash"], asks=["Win by two", "Keep a clean sheet", "Take six shots", "Win on Spotlight", "Score four goals", "Win with the captain"],
             contracts=["Score three goals", "Concede at most one", "Fire five shots"])
    players = pool(name, t)
    v = dict(runs=0, best=0, titles=0, seed=1, active=0, drafted=0, pending=0, cash=4, trust=3, energy=6, lives=3,
             xp=0, rep=0, boost=0, risk=0, wins=0, captain=0, slot=0, streak=0, matches=0, story=0, due=0,
             op=0, pitch=0, second=0, target=0, offer=0, contract=0, ball=0, tier=0, boss=0, rival=0, level=0,
             route=0, us=0, them=0, won=0, bonus=0, last=0, trained=0, camp=0, offset=0, actor=0, stake=1, contact=0, task=0, payout=0,
             deal=0, success=0, paid=0, bond=0, links=0, recruit=0, grade=0, fee=0, prize=0,
             style=0, knock=0, hurt=0, doctor=0, tutor=0, crowd=0, caller=0, past=0, promise=0, chain=0)
    for i in range(4):
        v.update({f"bond{i}": 0, f"p{i}": 4*i, f"b{i}": 4*i+1, f"r{i}": 0, f"s{i}": 0, f"h{i}": 0, f"k{i}": 0})
    s = {}
    reset = {k: x for k, x in v.items() if k not in ("runs", "best", "titles", "seed")}
    new = [put(**reset), put(runs="runs + 1", seed="(runs * 331 + 97) % 8192", cash="4 + min(4, int(best / 3))", active=1),
           *roll(offset=4), go("draft")]
    resume = when("drafted < 4", *[when(f"drafted == {i}", go("draft" if not i else f"draft{i}")) for i in range(4)],
                  other=[when("prize", go("prize"), other=[when("due", go("story"), other=[go("club")])])])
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
            art("player", f"faces({focus})"), note("{cards(("+focus+") * 4)}", 235, size=19),
            note("{ratings(("+focus+") * 4)}", 263, size=19),
            note("{perks(("+focus+") % 4)}", 300, colour=RED, size=19)])
    s["club"] = page("{leagues(tier)}", [
        row('{boss ? "Promotion" : "Fixtures"}', go("fixtures"), value="{wins % 3}/3"),
        row("Squad", go("roster"), value="{xp} XP"), row("Clubhouse", go("camp"), value="{cash} cash"),
        row("League road", go("road"), value="{rep} fans"), row("Run menu", go("start"))],
        [art("team", "sides(rival)"), art("stadium", "grounds(pitch)", 209, 140),
         note("Lives {lives}    Energy {energy}/6", 283), note("Trust {trust}/6    Streak {streak}", 311, colour=RED)])
    s["road"] = page("League road", [
        row(league, go("club"), value='{wins >= %d ? "Won" : (tier == %d ? "Now" : "-")}' % ((i+1)*3, i)) for i, league in enumerate(LEAGUES)],
        [note("Final vs {rivals(cursor * 3 + 2)}", 287), note("Wins {wins}   Played {matches}", 315, colour=RED)])
    squad(s)
    fixtures(s)
    stories(s, deck)
    opportunities(s)
    settle(s)
    return {"players": players, "menus": {"values": v, "saved": list(v), "tables": t, "screens": s, "add": {
        "f_MAIN_i_0100": [row(title, {"open": "start"})],
        "f_INGAME_i_0200": [row("Match plan", {"open": "plan"}, **{"if": "pending"})]}}}


def squad(s):
    rows = [row(role, go(f"player{i}"), value='{names(p%d) + (h%d ? " (hurt)" : "")}' % (i, i)) for i, role in enumerate(ROLES)]
    s["roster"] = page("Squad", rows + [row("Back", go("club"))],
        [note("Captain   {names("+select("p","captain")+")}", 280),
         note("Links {links}/3   Trust {trust}/6", 311, colour=RED, size=19)], [lineup()])
    for i, role in enumerate(ROLES):
        p, b, r, reserve = f"p{i}", f"b{i}", f"r{i}", f"s{i}"
        swap = [put(slot=p), put(**{p: b, b: "slot"}), put(slot=r), put(**{r: reserve, reserve: "slot"}),
                put(slot=f"h{i}"), put(**{f"h{i}": f"k{i}", f"k{i}": "slot"}),
                put(energy="min(6, energy + 2)", trust="max(0, trust - 1)", camp=1)]
        shown = f"(cursor == 1 ? {b} : {p})"
        rank = f"(cursor == 1 ? {reserve} : {r})"
        idx = f"({shown} * 4 + {rank})"
        s[f"elite{i}"] = page("Specialise", [
            *[row(label, when(f"{r} == 1 && xp >= 6", put(**{"xp": "xp - 6", r: grade, "trained": "trained + 1"}),
                              go(f"player{i}")), value="6 XP") for grade, label in [(2, "Quick feet"), (3, "Power")]],
            row("Cancel", go(f"player{i}"))], [
                art("player", f"faces({p})"), note("{names("+p+")}   {xp} XP", 228),
                note("{cards("+p+" * 4 + (cursor == 2 ? 1 : 2 + cursor))}", 259, size=18),
                note("{ratings("+p+" * 4 + (cursor == 2 ? 1 : 2 + cursor))}", 287, size=18),
                note("Final choice for this player", 315, size=17, colour=RED)])
        s[f"player{i}"] = page("{names("+p+")}", [
            row("Train", when(f"{r} == 0 && xp >= 3", put(**{"xp": "xp - 3", r: 1, "trained": "trained + 1"}),
                              other=[when(f"{r} == 1", go(f"elite{i}"))]),
                value='{'+r+' >= 2 ? "Max" : (3 + '+r+' * 3) + " XP"}'),
            row("Rotate", when("!camp", *swap), value='{camp ? "Used" : names('+b+')}'),
            row("Captain", put(captain=i), value='{captain == '+str(i)+' ? "Yes" : "No"}'),
            row("Back", go("roster"))],
            [art("player", f"faces(cursor == 1 ? {b} : {p})"),
             note("{ranks("+rank+")}  {builds("+shown+")}  / {xp} XP", 114, size=18, colour=RED),
             note("{cards("+idx+")}", 266, size=18), note("{ratings("+idx+")}", 290, size=18),
             note("{types("+p+" % 4)}: {perks("+p+" % 4)}", 316, size=18, colour=RED, **{"if": "cursor != 1"}),
             note('{k%d ? "Still hurt: " + k%d + " to sit out" : "Swap: +2 energy, -1 trust"}' % (i, i), 316, size=18, colour=RED, **{"if": "cursor == 1"})], y=154)
    s["camp"] = page("Clubhouse", [
        row("Physio", when(f"cash >= 2 && (energy < 6 || {HURT} > 0)", put(cash="cash - 2", energy="min(6, energy + 3)", h0=0, h1=0, h2=0, h3=0)), value="2 cash"),
        row("Team meal", when("cash >= 2 && trust < 6", put(cash="cash - 2", trust="min(6, trust + 2)")), value="2 cash"),
        row("Drills", when("energy >= 2 && !camp", put(energy="energy - 2", xp="min(99, xp + 3)", camp=1)),
            value='{camp ? "Used" : "2 energy"}'),
        row("Fan fund", when("rep >= 6 && lives < 3", put(rep="rep - 6", lives="lives + 1")), value="6 fans"),
        row("Back", go("club"))], [
        note("{cash} cash   {rep} fans   {xp} XP", 280, size=19),
        *[note(text, 310, colour=RED, size=18, **{"if": f"cursor == {i}"}) for i, text in enumerate([
            "Energy {energy}/6    Gain 3, heal knocks", "Trust {trust}/6    Gain 2", "+3 XP instead of rotation", "Lives {lives}/3    Gain 1", "Drills or rotate once per game"])]])


def lineup():
    # A common football style links the captain to other starters.
    count = " + ".join(f"(p{i} % 4 == slot ? 1 : 0)" for i in range(4))
    return put(slot=f"({select('p', 'captain')}) % 4", links=count + " - 1")


def fixtures(s):
    def play(route):
        m = {"home": "Brazil", "away": ref("sides(rival)"), "stadium": ref("grounds(second)" if route else "grounds(pitch)"),
             "home_players": [ref(f"squad(p{i} * 4 + r{i})") for i in range(4)],
             "difficulty": ref("min(3, level + route)"), "end": "time" if route else "goals",
             "seconds": ref("90 + target * 30"), "target": ref("3 + target"), "ball": ref("ball + 1"),
             "head_start": [ref("us"), ref("them")], "then": "result"}
        return [put(route=route, pending=1), {"match": m}]
    s["fixtures"] = page("Vs {rivals(rival)}", [
        row("Local game", *play(0), value="To {3 + target}"),
        row("Spotlight", *play(1), value="{90 + target * 30} sec"),
        row("Scouting", go("scout"), value="{styles(style)}"),
        row("Back", go("club"))],
        [art("team", "sides(rival)"), art("stadium", "grounds(cursor == 1 ? second : pitch)", 207, 140),
         note("{cities(cursor == 1 ? second : pitch)}   Start {us} - {them}", 243, size=18),
         note("Win: {(cursor == 1 ? 5 : 3) - (style == 1 ? (slot == 1 ? 0 : 1) : 0)} cash   CPU {min(3, level + (cursor == 1 ? 1 : 0)) + 1}/4", 266, size=18),
         note("Bonus: {contracts(contract)}", 289, size=18, colour=RED), note('{deal ? asks(task) : "Energy " + energy + "/6   Trust " + trust}', 312, size=18)],
        [lineup(), put(us="max(boost, trust + links >= 6 ? 1 : 0)", them="max(risk, energy < 2 ? 1 : 0) + (deal == 2 ? 1 : 0) + (%s > 0 ? 1 : 0)" % HURT)], y=122)
    s["scout"] = page("{styles(style)}", [row("Back", go("fixtures")), row("Change captain", go("roster"))], [
        note("{threats(style)}", 205, size=19, width=280, lines=2),
        note("A {types(style)} captain cancels it, and a win earns one more XP.", 246, size=18, width=280, lines=2),
        note('{names('+select("p", "captain")+')}: {types(slot)}{slot == style ? ", ready" : ""}', 290, size=19, colour=RED),
        note('{'+HURT+' > 0 ? "A hurt starter: rivals start +1" : ""}', 315, size=17),
        art("team", "sides(rival)")], [lineup()])
    s["plan"] = {"pause": True, "title": "MATCH PLAN", "items": [row("Back", {"back": True})],
                 "parts": [note("{leagues(tier)} vs {rivals(rival)}", 214, x=123),
                           note("Bonus: {contracts(contract)}", 250, x=123, colour=RED),
                           note('{deal ? asks(task) : "Lives " + lives + "   Streak " + streak}', 285, x=123)]}


def stories(s, deck):
    # One screen per encounter keeps the native movie small. Choose the event once when the result is settled.
    for i, (title, description, choices) in enumerate(deck):
        rows, parts = [], [note(description, 118, width=280, size=18, lines=4)]
        for j, (label, effect, cond, changes) in enumerate(choices):
            changes = {key: f"min({CAPS.get(key, 99)}, max(0, {expr}))" for key, expr in changes.items()}
            test = cond
            if "lives" in changes: test = f"({cond}) ? lives < 3 : false"
            rows.append(row(label, when(test, put(**changes), put(due=0), go("club")),
                            value="" if test is True else "{("+test+') ? "" : "N/A"}'))
            parts.append(note(effect, 300, width=282, size=17, lines=2, colour=RED, **{"if": f"cursor == {j}"}))
        parts.append(art("player", "faces(actor)"))
        s[f"e{i}"] = page(title, rows, parts, y=219)
    s["story"] = page("One stop only", [row(title, go(f"e{i}"), **{"if": f"story == {i}"})
                                       for i, (title, _, _) in enumerate(deck)] + [
        row("Side deal", go("deal"), value="{contacts(contact)}"),
        row("Trialist", go("trial"), value="{names(recruit)}")],
        [note("Cash {cash}   Fans {rep}   XP {xp}", 230, size=19),
         note("Trust {trust}   Energy {energy}   Lives {lives}", 259, size=19),
         note('{knock ? names('+select("p", "hurt")+') + " is hurt" : "In " + cities(pitch) + " with " + names(actor)}', 301, size=18, colour=RED),
         art("player", "faces(cursor == 2 ? recruit : actor)")])


def select(prefix, key):
    return f"{key} == 0 ? {prefix}0 : ({key} == 1 ? {prefix}1 : ({key} == 2 ? {prefix}2 : {prefix}3))"


def opportunities(s):
    # A contact has a persistent relationship, a speciality, and a new request each time they return.
    s["deal"] = page("{contacts(contact)} calls", [
        row("Make a promise", put(deal=1, due=0, promise="captain"), go("club")),
        row("Double stakes", put(deal=2, due=0, promise="captain"), go("club")),
        row("Other stops", go("story"))], [
        note("The {trades(contact)} wants a favour against {rivals(rival)}. Bond {bond}/3.", 112, width=270, lines=3, size=18),
        note("{asks(task)}", 172, colour=RED, size=20),
        note("Earn {payout * (cursor == 1 ? 2 : 1)} {stakes(contact)} or lose {cursor == 1 ? 2 : 1} trust", 295, size=18),
        note("Double: rivals start +1", 320, size=16, colour=RED),
        art("team", "sides(rival)")], y=208)
    hires = [when(f"offer == {i}", put(**{f"b{i}": "recruit", f"s{i}": "grade", f"k{i}": 0})) for i in range(4)]
    s["trial"] = page("Trial day", [
        row("Sign", when("cash >= fee", *hires, put(cash="cash - fee", due=0), go("roster")), value="{fee} cash"),
        row("Other stops", go("story"))], [
        art("player", "faces(recruit)"), note("{names(recruit)}   {ranks(grade)} {builds(recruit)}", 121, size=19),
        note("{cards(recruit * 4 + grade)}", 151, size=18), note("{ratings(recruit * 4 + grade)}", 178, size=18),
        note("Replaces {names("+select("b", "offer")+")} on bench", 290, size=18, colour=RED),
        note("Cash {cash}   Rotate to start", 315, size=17)], y=220)
    s["prize"] = page("Promoted", [
        row("Physio van", put(doctor="doctor + 1", prize=0), go("story"), value="Lv {doctor}"),
        row("Academy", put(tutor="tutor + 1", prize=0), go("story"), value="Lv {tutor}"),
        row("Fan club", put(crowd="crowd + 1", prize=0), go("story"), value="Lv {crowd}")],
        [note("Choose a lasting benefit", 119, colour=RED),
         *[note(text, 270, size=19, width=263, lines=3, **{"if": f"cursor == {i}"}) for i, text in enumerate([
             "Recover one extra energy after each game.", "Gain one extra XP after each game.", "Earn two more fans with every win."]) ]], y=172)


def next_stop():
    # No rerolls on Back. Draw all routes and the trialist from the same saved stream.
    return [put(due=1, last="story"), *roll(story=15), put(story="(last + story + 1) % 16"), *draw(),
            *roll(stake=3, contact=4, task=6, actor=4, recruit=4, grade=2),
            put(stake="stake + 1", actor=select("p", "actor"), bond=select("bond", "contact"),
                payout="stake + 2 + bond + tier + min(2, chain)", grade="min(3, int(tier / 2) + grade)", fee="2 + grade * 2 + stake",
                recruit="offer * 4 + recruit"),
            *[when(f"recruit == ({select('p', 'offer')}) || recruit == ({select('b', 'offer')})",
                   put(recruit="offer * 4 + (recruit + 1) % 4")) for _ in range(2)]]


def payment():
    conditions = ["match_home_score >= match_away_score + 2", "match_away_goals == 0", "match_home_shots >= 6",
                  "route && won", "match_home_goals >= 4", "captain == promise && won"]
    success = " || ".join(f"(task == {i} && {cond})" for i, cond in enumerate(conditions))
    return [put(paid=0, caller="contact", past="deal"),
            when("deal > 0",
                 put(success=f'match_state == "finished" && ({success}) ? 1 : 0', paid="success * payout * deal"),
                 when("success", put(chain="chain + 1", bond="min(3, bond + 1)"),
                      other=[put(chain=0, trust="max(0, trust - deal)", bond="max(0, bond - 1)")]),
                 *[when(f"contact == {i}", put(**{f"bond{i}": "bond", resource: f"min(99, {resource} + paid)"}))
                   for i, resource in enumerate(("cash", "rep", "xp", "cash"))],
                 put(deal=0))]


def knocks():
    # Tired teams get hurt. Players on the bench recover, a hurt one who plays on does not.
    return [put(**{f"k{i}": f"max(0, k{i} - 1)" for i in range(4)}), *roll(knock=12, hurt=4),
            put(knock="match_state == \"finished\" && knock < 1 + (energy < 2 ? 2 : 0) + (style == 3 && slot != 3 ? 4 : 0) ? 1 : 0"),
            *[when(f"knock && hurt == {i}", put(**{f"h{i}": KNOCK})) for i in range(4)]]


def settle(s):
    reward = [
        lineup(),
        put(pending=0, matches="matches + 1", camp=0, boost=0, risk=0,
            won='match_state == "finished" && match_winner == "home" ? 1 : 0',
            bonus='match_state == "finished" && (contract == 0 ? match_home_goals >= 3 : (contract == 1 ? match_away_goals <= 1 : match_home_shots >= 5)) ? 1 : 0'),
        put(wins="wins + won", lives="lives - (1 - won)", streak="won ? streak + 1 : 0", best="max(best, wins)",
            xp="min(99, xp + 1 + tutor + won + bonus * 2 + (slot == 2 ? won * 2 : 0) + (slot == style ? won : 0))",
            cash="min(99, cash + (won ? 3 + route * 2 - (style == 1 && slot != 1 ? 1 : 0) : (slot == 1 ? 3 : 1)))",
            rep="min(99, rep + won * (1 + crowd * 2 + route + (slot == 3 ? 3 : 0)) + bonus)",
            energy="min(6, max(0, energy - 2 - (style == 0 && slot != 0 ? 1 : 0)) + (slot == 0 ? 1 : 0) + doctor + boss * won * 2)",
            trust="min(6, max(0, trust + (won ? 1 : (style == 2 && slot != 2 ? 0 - 2 : 0 - 1))))"),
        *payment(),
        *knocks(),
        put(prize="won && boss && wins < 15 ? 1 : 0"),
        when("wins >= 15 || lives <= 0", put(active=0, titles="titles + (wins >= 15 ? 1 : 0)"),
             other=next_stop())]
    s["result"] = page('{wins >= 15 ? "Champions" : (lives <= 0 ? "Run over" : (won ? "Victory" : "Defeat"))}', [
        row("Continue", when("active", when("prize", go("prize"), other=[go("story")]), other=[go("start")])),
        row("Score", value="{match_home_score} - {match_away_score}", **{"if": 'match_state == "finished"'}),
        row("Forfeit", value="-1 life", **{"if": 'match_state != "finished"'}),
        row("Bonus", value='{bonus ? "+2 XP" : "Missed"}')],
        [note("Wins {wins}/15   Lives {lives}", 234), note("Cash {cash}   XP {xp}   Fans {rep}", 267, size=20),
         note('{active ? leagues(tier) : "Best run: " + best}', 302, colour=RED, **{"if": "!past"}),
         note('{contacts(caller)}: {paid ? "+" + paid + " " + stakes(caller) : "lost " + past + " trust"}', 302, colour=RED, size=18, **{"if": "past"})], [when("pending", *reward)])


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
