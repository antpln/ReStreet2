"""The menu mods `sdk new` makes: content.json and a menu test that plays it (docs/menus.md)."""

ENTRY = "f_MAIN_i_0350"  # the menu behind Options in the main menu: a list with room to scroll


def section(name):
    import menu_content
    return menu_content.section(name)


def style(name, title):
    """A screen of the game in other colours, places and words."""
    return {"change": {ENTRY: {"clips": {"r_0": {"x": 190, "colour": "#ffcc00"}, "r_1": {"text": title}, "r_2": {"scale": 1.2}}}}}, """main menu
go MAIN 0350 f_bg_default MAIN
screen f_MAIN_0350
wait 60
expect interactive.r_1.cp_label """ + title + """
shot restyled
"""


def entry(name, title):
    """One more row in a menu of the game, leading to a small screen."""
    return {"screens": {"hello": {"title": title, "items": [{"text": "Back", "do": [{"back": True}]}],
                                  "parts": [{"text": "It works", "x": 330, "y": 330, "size": 26, "colour": "#ffffff"}]}},
            "add": {ENTRY: [{"text": title, "do": [{"open": "hello"}]}]}}, f"""main menu
go MAIN 0350 f_bg_default MAIN
screen f_MAIN_0350
wait 60
press up
wait 20
shot menu
press cross
screen f_{section(name)}_hello
wait 60
shot screen
press triangle
screen f_MAIN_0350
"""


def listing(name, title):
    """A screen with a list of the game's teams that remembers the choice, and rows that hold values."""
    return {"values": {"team": 20, "team_name": "Brazil", "music": True, "level": 1},
            "saved": ["team", "team_name", "level"],
            "texts": {"choice": {"en": "Your team: {team_name}", "fr": "Votre \u00e9quipe : {team_name}", "de": "Dein Team: {team_name}",
                                 "es": "Tu equipo: {team_name}", "it": "La tua squadra: {team_name}"}},
            "screens": {
                "main": {"title": title, "items": [
                    {"text": "Choose a team", "do": [{"open": "teams"}]},
                    {"text": "Music", "toggle": "music"},
                    {"text": "Level", "choice": {"value": "level", "options": ["Easy", "Normal", "Hard"]}},
                    {"text": "Only when hard", "if": "level == 2", "do": [{"sound": "kCMN_MENU_ACCEPT"}]}],
                    "parts": [{"text": "@choice", "x": 330, "y": 330, "colour": "#ffffff"}]},
                "teams": {"title": "TEAMS", "items": [{"each": "teams", "text": "{item_name}", "do": [{"set": {"team": "item", "team_name": "item_name"}}, {"back": True}]}]}},
            "add": {ENTRY: [{"text": title, "do": [{"open": "main"}]}]}}, f"""main menu
go {section(name)} main f_bg_default MAIN
screen f_{section(name)}_main
wait 60
shot main
press cross
screen f_{section(name)}_teams
wait 60
shot teams
press down
press cross
screen f_{section(name)}_main
expect interactive.modCursor 0
press down
press down
press right
expect interactive.modV.level 2
expect interactive.modCount 4
shot hard
"""


def match(name, title):
    """A screen that sets up a match and shows how it ended."""
    return {"values": {"played": 0},
            "screens": {
                "cup": {"title": title, "items": [
                    {"text": "Play", "do": [{"set": {"played": "played + 1"}},
                                            {"match": {"home": "Brazil", "away": "England", "stadium": "westway", "end": "goals", "target": 3, "difficulty": "medium", "then": "result"}}]},
                    {"text": "Watch", "do": [{"match": {"home": "Brazil", "away": "England", "stadium": "westway", "end": "time", "seconds": 20, "difficulty": "easy", "pads": [], "then": "result"}}]}],
                    "parts": [{"text": "Played: {played}", "x": 330, "y": 330, "colour": "#ffffff"}]},
                "result": {"title": "RESULT", "items": [
                    {"text": "Goals", "value": "{match_home_goals} - {match_away_goals}"},
                    {"text": "Shots", "value": "{match_home_shots} - {match_away_shots}"},
                    {"text": "Possession", "value": "{match_home_possession} - {match_away_possession}"},
                    {"text": "Again", "do": [{"open": "cup"}]}],
                    "parts": [{"text": "Brazil won", "if": "match_state == \"finished\" && match_winner == \"home\"", "x": 330, "y": 330, "colour": "#ffffff"}]}},
            "add": {ENTRY: [{"text": title, "do": [{"open": "cup"}]}]}}, f"""main menu
go {section(name)} cup f_bg_default MAIN
screen f_{section(name)}_cup
wait 60
shot cup
press down
press cross
screen f_INGAME_1400 1500
screen f_INGAME_1000 6000
screen f_{section(name)}_result 3000
wait 60
shot result
expect interactive.modV.match_state finished
press down
press down
press down
press cross
screen f_{section(name)}_cup
"""


TOUR_STAGES = (  # opponent, pitch, difficulty, end, what end needs, preview
    ("England", "westway", "easy", "goals", {"target": 2}, "London / First to 2"),
    ("France", "marseill", "medium", "goals", {"target": 3}, "Marseille / First to 3"),
    ("Italy", "roma", "hard", "time", {"seconds": 120}, "Rome / Two minutes"),
)


def tour(name, title):
    """A three-stage career. Only winning a new stage advances the tour."""
    stages, preview, objectives = [], [], []
    for k, (opponent, pitch, difficulty, end, need, info) in enumerate(TOUR_STAGES):
        play = [{"set": {"pending": k + 1}},
                {"match": {"home": {"value": "team"}, "away": opponent, "stadium": pitch, "end": end, **need,
                           "difficulty": difficulty, "then": "result"}}]
        state = '{stage > %d ? "Won" : (stage >= %d ? "Open" : "Locked")}' % (k, k)
        stages.append({"text": opponent, "value": state,
                       "do": play if k == 0 else [{"if": f"stage >= {k}", "then": play, "else": [{"sound": "kCMN_ERROR"}]}]})
        objectives.append({"text": info, "if": f"pending == {k + 1}", "x": 125, "y": 222, "size": 25})
        preview.extend([
            {"text": info, "if": f"cursor == {k}", "x": 95, "y": 282},
            {"picture": {"team": opponent}, "if": f"cursor == {k}", "x": 455, "y": 65, "width": 85},
            {"picture": {"stadium": pitch}, "if": f"cursor == {k}", "x": 420, "y": 165, "width": 155, "height": 116}])
    return {"values": {"stage": 0, "wins": 0, "team": 20, "team_name": "Brazil", "pending": 0, "last": 0},
            "saved": ["stage", "wins", "team", "team_name"],
            "screens": {
                "tour": {"title": title, "like": "f_RTS_i_HQ", "background": "f_bg_RTS",
                         "rows": {"x": 110, "y": 137, "count": 5, "value_x": 355}, "items": stages + [
                    {"text": "Team", "value": "{team_name}", "do": [{"open": "pick"}]},
                    {"text": "Reset", "do": [{"ask": "Forget your progress?", "answers": [
                        {"text": "~kMENU_NO"}, {"text": "~kMENU_YES", "do": [{"set": {"stage": 0, "wins": 0, "last": 0}}]}]}]}],
                    "parts": preview + [
                        {"picture": {"team": {"value": "team"}}, "if": "cursor == 3", "x": 440, "y": 90, "width": 110},
                        {"text": "Choose your team", "if": "cursor == 3", "x": 95, "y": 282},
                        {"text": "Restart the tour", "if": "cursor == 4", "x": 95, "y": 282},
                        {"text": "Cleared {stage}/3    Wins {wins}", "if": "stage < 3", "x": 95, "y": 310, "colour": "#892222"},
                        {"text": "Champion!    Wins {wins}", "if": "stage >= 3", "x": 95, "y": 310, "colour": "#892222"}]},
                # Leave out the three opponents (England, France and Italy).
                "pick": {"title": "TEAM", "rows": {"x": 125, "y": 165, "columns": 2, "column_step": 210, "count": 8},
                         "items": [{"each": "teams", "text": "{item_name}", "if": "item != 10 && item != 30 && item != 50",
                                    "do": [{"set": {"team": "item", "team_name": "item_name"}}, {"back": True}]}],
                         "parts": [{"picture": {"team": {"value": "focus_item"}}, "if": "focus_item >= 0", "x": 445, "y": 45, "width": 80},
                                   {"text": "{focus_name}", "x": 150, "y": 325, "colour": "#ffffff"}]},
                "brief": {"pause": True, "title": "TOUR GUIDE",
                          "items": [{"text": "Back to pause", "do": [{"back": True}]}],
                          "parts": objectives + [
                              {"text": "Stage {pending} of 3", "x": 125, "y": 260, "colour": "#892222"},
                              {"text": "Cleared {stage}/3    Wins {wins}", "x": 125, "y": 294}]},
                # A result counts once: pending says which stage was played and is cleared as soon as it is read,
                # so coming back to this screen, or a match the player left, changes nothing.
                "result": {"title": "RESULT", "open": [
                    {"set": {"last": "pending == 0 ? last : (match_state != \"finished\" ? 3 : (match_winner == \"home\" ? 1 : 2))"}},
                    {"if": "pending > 0 && match_state == \"finished\" && match_winner == \"home\"",
                     "then": [{"set": {"stage": "max(stage, pending)", "wins": "wins + 1"}}]},
                    {"set": {"pending": "0"}}],
                    "items": [{"text": "Continue", "do": [{"open": "tour", "replace": True}]},
                              {"text": "Score", "if": 'match_state == "finished"', "value": "{match_home_score} - {match_away_score}"}],
                    "parts": [{"text": "Stage won", "if": "last == 1", "x": 150, "y": 325, "colour": "#ffcc00"},
                              {"text": "Try again", "if": "last == 2", "x": 150, "y": 325, "colour": "#ffffff"},
                              {"text": "Match left", "if": "last == 3", "x": 150, "y": 325, "colour": "#ffffff"}]}},
            "add": {"f_MAIN_i_0100": [{"text": title, "do": [{"open": "tour"}]}],
                    "f_INGAME_i_0200": [{"text": "Tour guide", "if": "pending > 0", "do": [{"open": "brief"}]}]}}, f"""main menu
wait 60
press up
wait 20
shot entry
press cross
screen f_{section(name)}_tour
wait 60
expect interactive.modCursor 0
expect interactive.modV.stage 0
shot stage1
press down
wait 20
expect interactive.modCursor 1
shot locked
press cross
wait 60
screen f_{section(name)}_tour
expect interactive.modV.pending 0
press down
press down
wait 20
expect interactive.modCursor 3
press cross
screen f_{section(name)}_pick
wait 60
press right
wait 20
expect interactive.modCursor 1
shot pick
press cross
screen f_{section(name)}_tour
wait 60
expect interactive.modCursor 3
press down
press cross
wait 60
shot reset
press triangle
wait 30
screen f_{section(name)}_tour
expect interactive.modV.stage 0
"""


def tour_pause_test(name):
    """Play the first tour match to the pause menu and back."""
    return f"""main menu
wait 60
press up
press cross
screen f_{section(name)}_tour
wait 60
press cross
screen f_INGAME_1400 1500
screen f_INGAME_0100 2000
wait 400
press start
screen f_INGAME_0200
wait 60
press up
wait 30
shot pause
press cross
screen f_{section(name)}_brief
wait 60
expect interactive.modV.pending 1
expect interactive.modField0 London / First to 2
shot objective
press triangle
screen f_INGAME_0200
wait 50
expect interactive.modCursor 7
press start
screen f_INGAME_0100
wait 60
shot resumed
"""


KINDS = {"menu-style": style, "menu-entry": entry, "menu-list": listing, "menu-match": match, "menu-tour": tour}
