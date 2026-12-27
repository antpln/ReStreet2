# Menus

A mod can change the game's menus, add rows to them and bring screens of its own. All of it is data in `content.json`: no programs, no knowledge of the
file format, no change to the engine.

## Your first menu

```sh
./restreet sdk new menu-entry my-menu        # also: menu-style, menu-list, menu-match
./restreet sdk check my-menu
./restreet sdk menu test ~/.local/share/restreet/mods/my-menu/test.menu my-menu --out /tmp/my-menu
```

The first line prints the folder it made. The last one plays the game without a window, walks through your menu and writes pictures; open `sheet.png`.
`./restreet play` shows it for real: Options in the main menu now has one more row.

| Template | Shows |
|---|---|
| `menu-style` | a screen of the game with other colours, places and words |
| `menu-entry` | a new row in a menu of the game, and the screen it opens |
| `menu-list` | a list of teams, a choice that is remembered, a toggle, six languages |
| `menu-match` | a match set up from a menu, and its result |

## The menus section

```json
{"menus": {
  "version": 1,
  "values": {"wins": 0, "team_name": "Brazil"},
  "screens": {"club": {"title": "MY CLUB", "items": [
    {"text": "Win", "value": "{wins}", "do": [{"set": {"wins": "wins + 1"}}]},
    {"text": "Back", "do": [{"back": true}]}]}},
  "add": {"f_MAIN_i_0350": [{"text": "My club", "do": [{"open": "club"}]}]}}}
```

| Field | Holds |
|---|---|
| `version` | the version of this section, 1 |
| `values` | what your menus remember: a number, `true` or `false`, or a text each starts as |
| `saved` | the names of the values that go with the player's save, such as `["wins"]` |
| `texts` | texts in several languages |
| `rulesets` | named match settings shared by this mod's screens |
| `screens` | your screens, by name: lowercase letters and digits, up to 16 |
| `add` | rows after the last one of a menu of the game |
| `change` | changes to what a screen of the game shows |
| `on` | actions done when something happens in the game |

`./restreet sdk schema` prints all of it as a JSON Schema for your editor.

### Screens

| Field | Holds |
|---|---|
| `title` | the title at the top |
| `items` | the rows, up to 200; the list scrolls, and an arrow shows where there are more |
| `tabs` | groups of rows in place of `items`, see [Tabs](#tabs) |
| `parts` | texts, pictures of the game or of yours, bars and cards anywhere on the screen, see below |
| `like` | the screen of the game whose picture yours takes; `f_MAIN_i_0350` unless you say so |
| `background` | a background of the game, such as `f_bg_default`, or [a picture of yours](#your-own-pictures) |
| `rows` | where the rows are: `x`, `y`, `step` between two, `count` on the screen at once, `value_x` for the right edge of the values, `scroll_x` for the arrows; `columns` makes [a grid](#a-grid) |
| `open` | actions done each time the screen opens, also when Back returns to it: an `open` in there leads on again, so put it in an `if` |
| `prompts` | the words next to the buttons: `select`, `back` |
| `in_match` | `true` for a screen that opens from the pause menu, see [A screen during a match](#a-screen-during-a-match) |

The screen is 640 wide and 480 high. The top left corner is 0, 0. Colours are `#rrggbb`, or `#rrggbbaa` with an opacity.

A part is a text (`text`, `x`, `y`, and if you like `width`, `size`, `lines`, `colour`, `align`, `if`; with `lines` above 1 it wraps between words, inside `width`) or a picture (`picture`, `x`, `y`, and if you like
`width`, `height`, `if`). The game's own pictures can be shown: a team's badge, a player's face or a stadium. Say which one by its name, by its number, or by a
value, and the picture changes with the value:

```json
{"menus": {"values": {"team": 20}, "screens": {"club": {"title": "Club",
  "items": [{"each": "teams", "text": "{item_name}", "do": [{"set": {"team": "item"}}]}],
  "parts": [{"picture": {"team": {"value": "team"}}, "x": 440, "y": 60, "width": 90},
            {"text": "Your team", "x": 440, "y": 40}]}}}}
```

A bar shows how much of `max` a number is. It has `bar` and `max` (numbers or expressions), `x`, `y`, and if you like `width`, `height`, `colour`, `back` (the colour
behind it) and `if`. Below 0 it is empty and above `max` it is full.

A card shows a player or a team: the picture, the name, and a bar for each of the main stats. It has `card` (`{"player": ...}` or `{"team": ...}`, said as for a picture),
`x`, `y`, and if you like `width` (200 unless you say so), `colour` for its words, `if`, and `stats`, the stats to show in your order: `speed`, `shot`, `tricks`,
`defence`, `power`, `rating` for a player; `attack`, `defence`, `rating` for a team. A card is as high as its picture, at most 64, and 20 for each stat.

### Your own pictures

Put PNG files into your mod's folder, for example in `pictures/`, and name them by their path from that folder:

```json
{"menus": {"values": {"wins": 0}, "screens": {"club": {"title": "Club", "background": {"image": "pictures/back.png"},
  "items": [{"text": "Win", "do": [{"set": {"wins": "wins + 1"}}]}],
  "parts": [{"image": "pictures/logo.png", "x": 460, "y": 60},
            {"image": "pictures/cup.png", "x": 460, "y": 220, "width": 64, "if": "wins > 2"}]}}}}
```

An `image` has `x` and `y`, the top left corner, and if you like `width`, `height` and `if`. Without a size it is shown as large as it is; with one of the two the other
keeps its shape. Clear and half clear pixels work. Later parts are drawn over earlier ones, and all of them over the rows.

A `background` lies behind the whole screen, in place of the game's: make it 4:3, such as 512x384. In widescreen it is stretched to the sides. The screen's own paper stays
on top of it. Like any background it stays when a screen without one opens.

| | Part | Background |
|---|---|---|
| Largest PNG | 256x256 | 640x480 |
| Memory while the screen is open | width x height + 4 KB: 20 KB for 128x128, 68 KB for 256x256 | the same: 196 KB for 512x384, and the game's own (about 260 to 410 KB) is not loaded |

A screen can show 16 different pictures, together up to 262144 pixels (four of 256x256). Showing one twice costs nothing more. PNGs have 8 bits per channel. A picture is stored with 256
colours: with more it is reduced, which shows most where many colours also fade out. Widths that are a multiple of 8 and heights that are a multiple of 4 stay as sharp as they are.
Two mods can have pictures of the same name.

### Tabs

L1 and R1 change between groups of rows. The name of the group on the screen is dark and underlined. Each tab keeps its cursor, and the way back leads to the tab
you left.

```json
{"menus": {"values": {"team": 20, "player": 100}, "screens": {"squad": {"title": "Squad", "rows": {"count": 3},
  "tabs": [
    {"text": "Teams", "items": [{"each": "teams", "text": "{item_name}", "do": [{"set": {"team": "item"}}]}]},
    {"text": "Players", "items": [{"each": {"players": {"value": "team"}}, "text": "{item_name}", "value": "{player_rating(item)}", "do": [{"set": {"player": "item"}}]}]}],
  "parts": [
    {"card": {"team": {"value": "team"}}, "x": 30, "y": 285, "width": 190, "colour": "#ffffff"},
    {"card": {"player": {"value": "player"}}, "x": 250, "y": 285, "width": 200, "colour": "#ffffff", "stats": ["speed", "shot", "tricks"]},
    {"text": "Rating {player_rating(player)}", "x": 470, "y": 300, "colour": "#ffffff"},
    {"bar": "player_rating(player)", "max": 100, "x": 470, "y": 330, "width": 120}]}}}}
```

A screen has 2 to 6 tabs, each with `text` and `items`, and no `items` of its own. `rows.tabs_y` is where the names are (50 above the first row unless you say so) and
`rows.tabs_colour` their colour. The rows of a tab are made each time it is shown: in the example, Players has those of the team chosen in Teams.

### A grid

`columns` in `rows` puts the rows side by side, from left to right and then down. `count` is then the number of lines on the screen, and `column_step` the distance
between two columns. There can be 24 rows on the screen at once.
The paper of the usual picture goes from about 120 to 530; take another with `like` for a wider grid, and look at it with `sdk menu test`.

```json
{"menus": {"values": {"team": 20, "music": 1}, "screens": {"teams": {"title": "Teams", "rows": {"x": 150, "columns": 2, "column_step": 150, "count": 4},
  "items": [{"text": "Music", "toggle": "music"}, {"each": "teams", "text": "{item_name}", "do": [{"set": {"team": "item"}}]}]}}}}
```

Up, down, left and right move the cursor: past the end of a line to its start, past the last line to the first one, and back. So they cannot change a value. In a grid the
select button changes a `toggle` or a `choice`, which then has no `do`, and a `slider` is refused.

### Rows

Every row has a `text`. It can also have:

- `if`: the row is there only while this is true.
- `do`: actions for the select button.
- `value`: a text on the right.
- `toggle`: the name of a value to turn on and off.
- `choice`: `{"value": "level", "options": ["Easy", "Hard"]}`. The value is the place in the list, from 0. Left and right change it.
- `slider`: `{"value": "speed", "min": 0, "max": 100, "step": 5}`.
- `each`: one row for each thing of a list: `"teams"`, `"stadiums"` (those that are unlocked) or `{"players": "Brazil"}`. In such a row `item` is the thing's
  number and `item_name` its name. Created teams are not in the list.

### Texts

`"Wins: {wins}"` puts an expression between other words. `"@hello"` takes a text from `texts`:

```json
{"menus": {"texts": {"hello": {"en": "Welcome", "fr": "Bienvenue", "de": "Willkommen", "es": "Bienvenido", "it": "Benvenuto"}}}}
```

The game's disc has these languages: English `en`, French `fr`, German `de`, Spanish `es`, Italian `it` and Dutch `nl`. The player chooses one in Options, Select Language.
English must be there. It is shown for each language you leave out, text by text, while the game's own words stay in the player's language. A text that starts with `~k` is one of the game's own, in all its languages: `~kBUTTON_BACK`.
A text has up to 200 characters, only letters of western European languages, and no `&`.

A text that is too wide is made smaller, down to seven tenths of its size. When that is not enough, it is shortened and ends with `...`. This is so for rows, values, titles,
tabs and parts; a part with `lines` uses all of them first. A row and its value share the line: the value gets what the words leave, and half of the line in any case.
Give a part a `width` that ends before what is next to it.

### Expressions

Numbers, `"texts"`, `true`, `false`, the names of your values, `+ - * / %`, `< > <= >= == !=`, `&& || !`, `a ? b : c`, brackets, `min(a, b)`, `max(a, b)`
and `int(a)`. There are no loops, so a menu always comes to an end.

These read the game, in screens and rows but not in `on`. A value of yours with the same name comes first.

| Word | Is |
|---|---|
| `player_name(p)`, `player_position(p)` | texts, for the player with the number `p`: `item` in a row for each player, or a value |
| `player_speed(p)`, `player_shot(p)`, `player_tricks(p)`, `player_defence(p)`, `player_power(p)`, `player_rating(p)` | 0 to 100 |
| `team_name(t)` | a text, for the team with the number `t` |
| `team_attack(t)`, `team_defence(t)`, `team_rating(t)` | 0 to 100 |
| `setting_music`, `setting_effects`, `setting_ambience`, `setting_display` | the volumes and the match display in Options, 0 to 10 |
| `setting_widescreen` | 1 or 0 |
| `setting_difficulty`, `setting_end`, `setting_target`, `setting_seconds`, `setting_ball` | the rules that are set, as numbers ([what they mean](menu-commands.md#rulessubgetrules)) |

A player's or a team's stats are asked for once while a screen is open. They can only be read.

### What is remembered

Every value lasts while the game runs, and is part of a quick save. The ones in `saved` are also written when the game saves, to `card.restreet` beside the
memory card, and come back when that save is loaded:

- They always match the save they were written with. Another save has other values, and a new one starts with yours from `values`.
- They stay when your mod is updated or turned off. A value you no longer declare is dropped at the next save, so do not rename them.
- The game's own save is not touched. A change made after the last save is lost when the game is closed, as the game's own progress is.

### Actions

| Action | Does |
|---|---|
| `{"open": "club"}` | opens a screen of yours, or one of the game's: `{"open": "f_MAIN_i_0300", "background": "f_bg_options"}` |
| `{"back": true}` | goes back to the screen before, with the cursor where it was. The back button does this too |
| `{"set": {"wins": "wins + 1"}}` | changes values |
| `{"random": "luck", "of": 6}` | a whole number from 0 to 5. The same steps give the same numbers |
| `{"sound": "kCMN_MENU_ACCEPT"}` | plays one of the game's sounds ([names](menu-commands.md#audiosfx)) |
| `{"if": "wins > 3", "then": [], "else": []}` | one or the other |
| `{"match": {}}` | starts a match, see below |
| `{"ask": "Start again?", "answers": []}` | the game's dialog with one to three answers, each with `text` and `do`. It must be the last action; back closes it and does nothing |

```json
{"menus": {"values": {"wins": 3}, "screens": {"club": {"title": "Club", "items": [
  {"text": "Start again", "do": [{"ask": "Forget your {wins} wins?", "answers": [
    {"text": "~kMENU_NO"}, {"text": "~kMENU_YES", "do": [{"set": {"wins": "0"}}]}]}]}]}}}}
```

## A match from a menu

```json
{"menus": {
  "values": {"wins": 0},
  "rulesets": {
    "street": {"end": "time", "seconds": 180, "difficulty": {"value": "min(wins, 3)"}}
  },
  "screens": {
    "cup": {"title": "Cup", "items": [
      {"text": "Play", "do": [{"match": {"home": "Brazil", "away": "England",
        "stadium": "westway", "ruleset": "street", "then": "result"}}]}
    ]},
    "result": {"title": "Result", "open": [
      {"if": "match_state == \"finished\" && match_winner == \"home\"", "then": [{"set": {"wins": "wins + 1"}}]}
    ], "items": [{"text": "Continue", "do": [{"open": "cup"}]}]}
  }
}}
```

| Field | Holds |
|---|---|
| `ruleset` | optional name from `menus.rulesets` |
| `home`, `away` | a team by name, by its key in your `teams`, or by number |
| `then` | the screen of yours that opens after the match |
| `stadium` | a stadium (`sdk list stadiums`) or your own by its key; without it, any |
| `home_players`, `away_players` | four players, the goalkeeper first |
| `end` | `time`, `goals`, `gamebreaker points`, `trick points`, `goal difference`, `back to basics` or `panna` |
| `hooks` | live match actions, currently a goal counter for each side |
| `decide_by` | optional ordered list of final stats that decide the mode winner |
| `target`, `seconds` | what `end` needs |
| `difficulty` | `easy`, `medium`, `hard` or `super hard` |
| `head_start` | goals to begin with, `[home, away]` |
| `ball` | 1 to 13 |
| `pads` | the side of each controller, `home`, `away` or `none`. `["home"]` unless you say so. A side without one is the computer's |

Use a ruleset to share `hooks`, `decide_by`, `end`, `seconds`, `target`, `difficulty`, `ball` and `head_start` across matches.
Settings on a match override its preset for that match alone. Switching to a different `end`
uses the new ending's default target unless the match provides one. Keep the teams, squads, stadium, controllers
and result screen on the match. A preset belongs to one mod and cannot refer to another preset.
Names begin with a lowercase letter and contain up to 32 lowercase letters, digits or underscores.

The example plays three-minute matches. Each home win raises the next match's difficulty one level,
up to super hard. The clock ends the match. Expressions run when the match starts, so keep difficulty
between 0 and 3. Rulesets use the game's existing match rules.

Where a number can stand, `{"value": "an expression"}` can too: `"home": {"value": "team"}`.

Afterwards these can be read in expressions and texts: `match_state` (`finished`, or `left` when the player quit), `match_winner` (`home`, `away`, `draw`),
`match_time`, and for each side, `match_home_...` and `match_away_...`: `goals`, `shots`, `points`, `beats`, `possession`, `attempted_beats`, `blocked_beats`,
`gamebreakers`, `combo`, `combo_value`.

### Deciding who advances

Add `"decide_by": ["beats", "possession"]` to a match or ruleset to reward beating opponents.
The higher beats count wins. If both sides have the same count, higher possession wins.
If every comparison ties, the mode result is `draw`. Use any of the final stats above or `score`, each at most once.
A match's list replaces its preset's list.

Use `match_rule_winner` in the result screen or a `match_ended` handler to read `home`, `away` or `draw`.
It is empty when a match starts or the player leaves it. Without a list or a complete stats table,
it follows `match_winner`. The game still uses its own ending condition, scoreboard and winner.
Check `match_state == "finished"` before awarding progress.

In a match without controllers nobody can pause or skip. The screen after it goes on by itself.

## When something happens

A match or ruleset can use `hooks.goal` to change an integer while the ball is in play.
For example, start both sides with four slots. Each goal costs the scoring side one slot,
down to a minimum of two. Use `"ruleset": "slots"` on a match to enable the hook.
The counters track the allowance for a mode. All players stay on the pitch.

The separate `on` handlers below count goals and wins when the menus run again.

```json
{"menus": {
  "values": {"goals": 0, "won": 0, "home_slots": 4, "away_slots": 4}, "saved": ["won"],
  "rulesets": {"slots": {"end": "time", "seconds": 180, "hooks": {
    "goal": {"side": "scoring", "home": "home_slots", "away": "away_slots", "add": -1, "min": 2, "max": 4}
  }}},
  "on": {
    "goal": [{"set": {"goals": "goals + 1"}}],
    "match_ended": [{"if": "match_winner == \"home\"", "then": [{"set": {"won": "won + 1"}}]}]}}}
```

Use `scoring` or `conceding` for `side`. Name two distinct integer values from this mod.
The first score sample initializes both counters from their declared defaults, ignoring head starts.
A score decrease resets them. A score increase applies `add` once per side, even for a multi-point
goal. The result stays between `min` and `max`. All three numbers must be integers between
−1,000,000 and 1,000,000. The minimum must be below the maximum.

A pause screen or result screen can display `{home_slots}` and `{away_slots}`. A queued `on.goal`
handler reads the latest counters, even when several goals occurred since the previous pause.
The hook ends when the match finishes or the player leaves. Look for `[goal-hook]` in the menu
test log to check the frame and updated counter.

| Event | When | Can be read |
|---|---|---|
| `screen_opened`, `screen_closed` | any screen, the game's or a mod's, comes or goes | `event_screen`, its name, such as `f_MAIN_i_0350` |
| `match_started` | the score is on the screen for the first time | |
| `match_paused`, `match_resumed` | the pause menu opens, and the match goes on | |
| `goal` | a goal was scored | `event_side` (`home` or `away`), `event_home_goals`, `event_away_goals`: the score then |
| `match_ended` | the match has a winner or is a draw, whoever started it | the results, `match_...` as above |

- Every mod that waits for an event gets it, in the order of `priority`. Actions here are `set`, `random`, `sound` and `if`: an event cannot take the player
  to another screen.
- The menus stand still while the ball is in play. So `goal` is told at the next pause or at the end, each goal in its order, before `match_paused` or
  `match_ended`. Goals after a side's 99th are not told.
- A match the player quits has no `match_ended`. Matches that end without the game's result screen, such as juggling, have none either.

## Changing a screen of the game

```json
{"menus": {"change": {"f_MAIN_i_0350": {
  "clips": {"r_1": {"text": "Lessons", "x": 170, "colour": "#ffcc00"}, "r_2": {"visible": false}},
  "texts": {"~kTITLE_MYFIFASTREET2ZONE": "MY ZONE"}}}}}
```

`clips` changes a named clip: `x`, `y`, `scale`, `colour`, `visible`, `text`. `texts` replaces a text wherever the screen has it. To find both:

```sh
./restreet sdk menu list OPTIONS          # screens, with what each is for
./restreet sdk menu show f_MAIN_i_0350    # its clips, texts and script
./restreet sdk menu find "Tutorials"      # which screens have a text, clip or command
./restreet sdk menu preview f_MAIN_i_0350 my-menu --out /tmp/look      # a picture of it, with your mod
```

Use `change` on existing `f_INGAME_i_` screens too. For example, replace the first label on the pause menu.
The button still resumes the match. Run `./restreet sdk menu show f_INGAME_i_0200` to find the labels and clips.

```json
{"menus": {"change": {"f_INGAME_i_0200": {"texts": {"~kMENU_RESUMEGAME": "Back to Play"}}}}}
```

`add` works for front-end menus that are plain lists and for the regular pause menu.

### Adding a pause setting

This example adds a toggle after the last pause row. Press Up from Resume Game to reach it.
Cross or Left and Right change the setting. Start or Back still resumes play. Pause again to
check the value. The toggle stores a preference for your mod to read. It does not display tips by itself.

```json
{"menus": {
  "values": {"tips": 0},
  "add": {"f_INGAME_i_0200": [{"text": "Show Tips", "toggle": "tips"}]}
}}
```

Use individual rows with `toggle`, `choice`, `slider`, or a `do` action. Actions can use `set`, `if`, `random`
and `sound`, and `open` one of your screens made for a match (below). A pause row cannot show a question, start a match or use `each`.
The juggling mini-game keeps its own shorter menu.

### A screen during a match

Give a screen `"in_match": true` and open it from a pause row. It looks like the game's own pause screens. Back returns to the screen before it, Start goes back to the match.

```json
{"menus": {
  "values": {"pressing": 0, "power": 40},
  "add": {"f_INGAME_i_0200": [{"text": "Coach", "do": [{"open": "coach"}]}]},
  "screens": {"coach": {"in_match": true, "title": "Coach",
    "items": [{"text": "Pressing", "toggle": "pressing"},
              {"text": "Power", "slider": {"value": "power", "min": 0, "max": 100, "step": 10}}],
    "parts": [{"bar": "power", "max": 100, "x": 150, "y": 330, "width": 120}]}}
}}
```

Rows, tabs, grids, texts, bars, questions, values and other `in_match` screens work as in the menus. Not there during a match: `like` and `background`, pictures and cards
(their files would be read from the disc while the match needs it), the `team_` words, lists other than `"teams"`, and starting another match. The checks say so.
A screen is for the menus or for a match, not both. Online, such a screen has not been tried on two computers yet.

## Several mods

- Any number of mods can add rows to the same menu. They come in the order of the mods' `priority`.
- Two mods that change the same thing of the same clip are refused, and the message names both and the thing. `overrides` in `mod.json` allows it on purpose.
- Values belong to their mod. Another mod cannot read or change them.
- With a mod turned off the menus are the game's own again: its files are never changed.

## Testing

Preview a native match screen with a temporary card. For example, open the pause menu and move down one row.

```sh
./restreet sdk menu preview f_INGAME_i_0200 --press down --out /tmp/pause
```

Repeat `--press` to save a picture after each input. For example, `--press down --press down` saves
`after-down.png` and `after-down-2.png` alongside `screen.png`. Controller prefixes and button combinations
work too. Use `--press p2.down` for `after-p2-down.png` or `--press l1+r1` for `after-l1-r1.png`.

For `f_INGAME` screens, preview starts Play Now and waits for the requested screen before capturing it. It reaches the
pre-match screen (`1400`), match (`0100`) and pause menu (`0200`) through normal play. Other match screens open from
pause using the navigation table's context when available. Override it with `--context` or change the background with
`--background`. A jump cannot supply a completed match's results or Rule the Street progress. Test those with a script
that plays through the relevant steps.

While you work on a screen, `--watch` takes the pictures again each time you save a file of the mod, until Ctrl-C:

```sh
./restreet sdk menu preview f_XMYMENU_club my-menu --watch --out /tmp/club
```

The first time starts the game (about 15 seconds). A change to `screens`, `change` or `add` then takes about 3, as the game goes on from the main menu. A new
screen, an event (`on`) or any other change starts it again. A mistake in `content.json` is printed, and the next save tries again.

A menu test is a text file with one step a line. `sdk menu test FILE MOD... --out DIR` plays it and writes `result.json`, `sheet.png` and `game.log`. The game
gets a memory card and folders of its own, never yours.

| Step | Does |
|---|---|
| `main menu` | from the title to the main menu |
| `go XMYMENU club own MAIN` | opens a screen at once: section, name, background, context. `own` is the background the screen has in your mod |
| `screen f_XMYMENU_club 600` | waits until this screen is there, up to 600 frames |
| `press cross` | presses a button. `press p2.down 20` holds down on controller 2 for 20 frames |
| `unplug 1`, `plug 1` | takes controller 1 out, puts it in again. The game loses a press in the first second after that |
| `wait 60` | waits 60 frames, a little over a second |
| `expect interactive.modV.wins 4` | fails unless a variable has this value |
| `value interactive.modCursor` | writes a variable to `result.json` |
| `send rts?sub=setActiveWorld&worldIndex=0` | sends one of the [menu commands](menu-commands.md). `game.log` has it with its answer |
| `shot name` | saves a picture as `name.png`. A missing capture fails the test. Use distinct names to keep each picture. |

`--card FILE` lets a test use and keep a memory card, to test what is saved. It must be a file outside ReStreet's own folder.

`./restreet sdk menu sweep my-menu --out DIR` checks every screen that can be opened, first in the front end and then during a match (five minutes for all).
Then it walks through what takes more than a jump with the buttons a player presses: the pitch editor, the player editor, the playlist and the juggling game (`walks` in `sweep.json`).
Use `--only INGAME` for match screens or `--only '^f_MAIN_0100$'` for the main menu. The filter uses navigation ids, without `_i_`.

In `sweep.json`, `inventory` counts standalone screen files across both archives, counting shared names once. `selected` counts the screens matching the filter.
Every selected screen appears in either `screens` (tested, including failures) or `left out` (with the reason). For example, a loading screen may only appear
on the way to another screen. The command fails if a tested screen fails or if nothing could be tested.

Your screens are named `f_X`, the letters and digits of the mod's id in capitals, `_` and the screen's name. `interactive` is the open screen, `modV` its values, `modCursor` the chosen row,
`r_0.topText.text` the words of the first row on screen.

## Limits

- 200 rows in a list, 1000 actions in a mod, ifs up to 6 deep, 16 screens to go back through, about 128 KB of values for all mods together.
- 20 pictures on a screen of your own, with the one of each card. More are refused, because the game's menus stop when such a screen opens.
- 1,572,864 bytes (1.5 MB) of the game's memory for one screen, with everything every mod adds to it. Bigger ones are refused, with the names of the mods, the screen and its size.
- 1,800 functions in the rows of one screen, again of all mods together. A row needs one for its text, one each for `if`, `value` and `do`, and three for `toggle`, `choice` or `slider`.
  `each` needs them for every thing it repeats the row for; teams are counted, stadiums and players are taken as 40.
- [Your own pictures](#your-own-pictures): 16 to a screen, up to 256x256 each, and they do not change while a screen is open except to come and go. `like` gives you the pictures of any
  screen of the game, and `textures/` repaints them.
- You can edit existing in-match screens. Only the regular pause menu accepts extra rows. New screens during a match need `in_match`, and open from there.

### What a screen costs

Measured in the running game on 2026-12-26 and 27, in memory dumps taken while screens opened and closed ([how](how-it-works.md#memory-of-the-menus)).

| Thing | Bytes of the game's memory |
|---|---|
| The game's own screens | up to 1,242,416 (choosing a match in Rule the Street); 494,256 during a match; the pause menu 181,424 |
| A row with a text and `do` | about 50 |
| A row with every field | about 280 |
| A row with 64 options of 200 accented letters | about 26,000 |
| A text part | about 600 |
| A picture part | about 400, and 40,000 to 90,000 for a portrait while the screen is open. A mod with pictures also keeps 342,000 of shared parts loaded |
| 990 actions in `match_ended` | about 110,000, which stay for the whole game |

| Tried | What happened |
|---|---|
| Three screens of 2,030,000 bytes, opened from one another | all opened; 323,000 bytes were left in the largest free piece |
| A screen of 3,227,056 bytes, opened from one of 1,663,280 | it never appears. The game goes on, without a crash |
| A pause menu of 1,755,696 bytes | opened |
| A pause menu of 3,840,816 bytes | it never appears, and the match goes on behind it |
| 1,795 functions in a list, opened and left twice | worked |
| 2,070 functions | the list opens; the game crashes when it is left |
| 20 pictures, and 8, 12, 16, 16, 20, 12, 20 on screens one after another | worked |
| 21, 22, 24 and 56 pictures | the menus stop when the screen opens |
| 20 pictures with 14 rows or 20 texts, 8 pictures and 12 cards, 20 cards | worked |
| 12 changes between the pause menu, with 1 or 6 rows of a mod, and two of the game's match screens | worked, and no memory or reference was lost |
| 1,500 values | no heap grew: they have a place of their own |
| 300 text parts | worked |

The limits lie below what was seen to work, because what is free depends on the screen before and on the match. Where between 2,030,000 and 3,227,056 bytes a screen stops opening was not
looked for. The table is from screens with one mod's rows; a disc with bigger custom stadiums or squads leaves less.

## Checking a match across restarts

With a local game installation and a built engine, run the following from the repository root.
Choose a new output directory outside the game data folder.

```sh
python3 tests/menu_roundtrip.py --out build/match-check
```

The test creates a temporary example mod in the output directory and plays a timed CPU match.
It checks the result screen, saves a counter on a fresh test card, closes the game, and checks
the counter in a new game process. It runs classic and GPU rendering in sequence. Pass
`--renderer classic` or `--renderer gpu` to check one. Each renderer has its own card and
`match` and `reload` folders containing logs and pictures. Keep these local.

## When something is wrong

| You see | Do this |
|---|---|
| `unknown field` | the message lists the fields there are |
| `there is no value 'x'` | add it to `values` |
| `in a grid left and right move the cursor` | use a `choice` in place of the `slider`, or leave out `columns` |
| `say which player` | write the number behind it: `player_speed(item)` |
| `go over the right edge` | lower `column_step` or `x` in `rows` |
| `this screen is not a list rows can be added to` | add your row to `f_MAIN_i_0350` or `f_MAIN_i_0100` instead |
| `is not inside the mod's folder`, `symlink is not allowed` | copy the picture itself into your mod and write its path from there, such as `pictures/logo.png` |
| `is not a PNG picture`, `the largest is` | export it again as PNG, in that size or smaller |
| `the screen has no text` | copy it from `sdk menu show`, with its `~k` |
| `Mod ...: ... was not kept` over the picture | a value grew past 1024 characters, or all mods together past about 128 KB. The menu goes on with it, but it is not saved or passed on |
| `A mod's screen (...) stopped` over the picture | the game's menus stand still. Close the game; `sdk menu test` on that screen fails with the same message |
| a test stops with `still not at` | look at `sheet.png` and the `[menu]` lines of `game.log`: they show every command and its answer |
