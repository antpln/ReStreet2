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
                                 "es": "Tu equipo: {team_name}", "it": "La tua squadra: {team_name}", "nl": "Jouw team: {team_name}"}},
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
screen f_INGAME_1000 15000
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


KINDS = {"menu-style": style, "menu-entry": entry, "menu-list": listing, "menu-match": match}
