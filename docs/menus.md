# Menus

A mod can change the game's menus, add rows to them and bring screens of its own. All of it is data in `content.json`: no programs, no knowledge of the
file format, no change to the engine.

## Your first menu

```sh
./restreet sdk new menu-entry my-menu        # also: menu-style, menu-list, menu-match, menu-tour, street-run
./restreet sdk check my-menu
./restreet sdk menu test ~/.local/share/restreet/mods/my-menu/test.menu my-menu --out /tmp/my-menu
```

The first line prints the folder it made. The last one plays the game without a window, walks through your menu and writes pictures; open `sheet.png`.
`./restreet play` shows it for real: Options in the main menu now has one more row.

| Template | Shows |
|---|---|
| `menu-style` | a screen of the game with other colours, places and words |
| `menu-entry` | a new row in a menu of the game, and the screen it opens |
| `menu-list` | a list of teams, a choice that is remembered, a toggle, five languages |
| `menu-match` | a match set up from a menu, and its result |
| `menu-tour` | a career with three matches, a team picker and saved progress |
| `street-run` | Street Run: a crew of four, a shop between matches, two lives, and people, crews and matches dealt anew in every run |

## Play a tour

```sh
./restreet sdk new menu-tour street-tour
./restreet sdk check street-tour
./restreet play
```

Press Up from the first main menu row to reach Street Tour. Pick a team or start as Brazil. Win in London to unlock Marseille, then win there to reach Rome.
The tour uses the headquarters layout and the badges and pitch pictures from your disc. Select Reset and confirm to clear the tour record.
Progress goes with the next game save. Quitting a match, drawing or losing leaves the next stage locked.

The generated `test.menu` takes the main menu route with just this mod active, tries a locked match, picks a team and cancels a reset.
To make your own tour, edit the opponents, venues and rules in `content.json`. Keep the picker’s filter in sync with the opponent numbers from `sdk list teams`.
The `pending` value identifies the match until the result screen counts it once. Continue replaces that screen so Back takes you out of the tour.

## Play Street Run

```sh
./restreet sdk new street-run street-run
```

Turn the mod on, start the game and choose Street Run in the main menu. New run deals a goalkeeper and three players. Win fifteen matches with them.

- A win pays, and style pays more. A defeat pays nothing and costs one of your two lives. Leaving a match is a defeat.
- After a win the shop has three cards. Buy all you can pay for, or keep the money. Reroll deals three new ones and costs 100 more each time, until the next shop.
- **Upgrade** raises one ability of one of your four. **Reshape** raises one by a lot and lowers two others. The bars show what changes.
- **Trade** brings a newcomer, and you choose who goes. **Unknown** does too, but you see who it is only after paying: a find, or a mistake.
- Whoever takes the first place is the goalkeeper. Only defence and strength count there.
- Every fifth crew is built around a star. Beat it and the star is in the next shop. Rerolls keep that star until you buy it or leave for the next match.
- The game saves after every match, or asks to, as you set it. Continue in the Street Run menu goes on with a saved run.

The names, looks, abilities, crews, grounds, balls and what decides a match are drawn during the run. The mod adds eight players of its own, who become the people of the
next match; your teams and players stay as they are. The run goes with your save.

The first ten matches visit every ground once. Consecutive opponents have different styles and match formats.

Tune the numbers at the end of `tools/crew_run.py`. Run `python3 tools/crew_balance.py 400` to compare four buying habits over 400 starting seeds each.
Each crew wins every fixture with 4,000 style points. The rating gap is your four's rating minus the rival four's before each match.
The report also counts affordable offers, purchases and how often an Unknown improves or weakens the chosen place.

## Screens during a match

Press Start during a tour match, then Up and Select. Tour guide shows the current objective and your progress.
Back returns to the highlighted pause row. Press Start there to resume play. The generated `pause.menu` tests this route with a fresh card.

```sh
./restreet sdk menu test ~/.local/share/restreet/mods/street-tour/pause.menu street-tour --out /tmp/tour-pause
```

Add a row to `f_INGAME_i_0200` and mark its destination with `"pause": true`. This example shows a counter that updates each time you pause.

```json
{"menus": {
  "values": {"pauses": 0},
  "on": {
    "match_started": [{"set": {"pauses": 0}}],
    "match_paused": [{"set": {"pauses": "pauses + 1"}}]},
  "add": {"f_INGAME_i_0200": [{"text": "Match info", "do": [{"open": "info"}]}]},
  "screens": {"info": {
    "pause": true, "title": "MATCH INFO",
    "items": [{"text": "Back", "do": [{"back": true}]}],
    "parts": [{"text": "Pauses: {pauses}", "x": 125, "y": 220}]}}}}
```

The pause menu and its submenus share your mod’s values with the front end. To limit a row to your own mode, set a value before starting the match,
test it in the row’s `if` and clear it when the result opens. A pause screen can open another pause screen. Back with no history returns to Pause.
The game loads a separate set of menus during a match, so links between pause screens and front-end screens are unavailable.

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
| `tables` | lists your expressions read by position, such as `"cities": ["Rome", "Berlin"]` and then `cities(round)`: texts, numbers, or `{"player": "key"}`, `{"team": ...}`, `{"stadium": ...}`; up to 200 entries, the first is 0 |
| `saved` | the names of the values that go with the player's save, such as `["wins"]` |
| `texts` | texts in several languages |
| `screens` | your screens, by name: lowercase letters and digits, up to 16 |
| `add` | rows after the last one of a menu of the game |
| `change` | changes to what a screen of the game shows |
| `on` | actions done when something happens in the game |

`./restreet sdk schema` prints all of it as a JSON Schema for your editor.

### Screens

| Field | Holds |
|---|---|
| `title` | the title at the top |
| `items` | the rows, up to 200; the list scrolls |
| `parts` | texts and pictures anywhere on the screen, see below |
| `pause` | set to `true` for a screen that uses the pause menu’s panel, title font and rows during a match |
| `like` | the screen of the game whose picture yours takes; `f_MAIN_i_0350` unless you say so |
| `background` | a background of the game, such as `f_bg_default` |
| `rows` | where the rows are: `x`, `y`, `step` between two, `count` on the screen at once, `value_x` for the right edge of the values, `cards` for a line of cards, see below, with cards `first` for the row the cursor starts on, from 0 |
| `open` | actions done each time the screen opens |
| `prompts` | the words next to the buttons: `select`, `back` |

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

A part can also be one of these:

| Part | Shows |
|---|---|
| `{"art": "tape", "x": 100, "y": 100}` | a piece of the game's own menus. `width` and `height` stretch it, `turn` turns it by degrees, `flip` mirrors it, `colour` tints it |
| `{"bar": "pace", "from": "before", "x": 100, "y": 100, "width": 92}` | the game's ability bar, 0 to 100. What is won or lost since `from` has another colour. `y` is its middle |
| `{"group": [], "x": 100, "y": 100}` | parts that move together. Their places are from the group's. `x`, `y`, `scale` and `opacity` (both in percent) can be `{"value": "an expression"}` |
| `{"text": "Kano", "in": "homelineup_mc/player0_txt"}` | a text of the screen in `like`, where the game has it and as the game writes it. `"outline": true` gives numbers the game's dark edge |

The pieces for `art` are `arrow`, `blue card`, `brush`, `dark frame`, `defence icon`, `fire icon`, `frame`, `keeper icon`, `panel`, `paper strip`, `power icon`,
`prompt bar`, `red card`, `shot icon`, `speed icon`, `splash`, `tag`, `tape`, `tricks icon` and `wood`. A picture can be a small `face` too, as in the game's line-ups.
Keep to about eight pictures of players on a screen: the game has little memory for them.

### Cards

With `"rows": {"cards": 3, "count": 2}` the first three rows are cards: your parts draw them, usually a group each, and the list has the other two. Left and right go
through the cards, down leads to the list and up back to the card you came from. A card whose `if` is false is passed over, and `cursor` still counts it, so card 2
is always `cursor == 2`. A list with cards does not scroll.

### Grids and live previews

Set `rows` to `{"x":125,"y":165,"columns":2,"column_step":210,"count":8}` for two columns of four slots. Slots fill from left to right.
`count` is the total number of slots on screen and must divide evenly into columns. The default horizontal spacing is 240.
Left and right wrap within a line. Up and down stay in the same column and skip empty slots. The grid scrolls a line at a time.
Use a single column for toggles, sliders and choices, which use left and right to change values.

In a screen’s `parts`, text, conditions and picture expressions can follow the highlight before the player presses Select.

| Expression | Value |
|---|---|
| `cursor` | Index in the filtered list, starting at 0 and continuing as it scrolls. An empty list gives 0. |
| `focus_name` | Name of the highlighted `each` item, the label of an ordinary row or empty text with no rows. |
| `focus_item` | Number of the highlighted `each` item, or -1 for an ordinary row or empty list. |

For example, use `{"picture":{"team":{"value":"focus_item"}},"if":"focus_item >= 0","x":445,"y":45,"width":80}` in a team picker.
A value declared in `menus.values` with the same name takes precedence.

### Rows

Every row has a `text`. It can also have:

- `if`: the row is there only while this is true.
- `do`: actions for the select button.
- `value`: a text on the right.
- `toggle`: the name of a value to turn on and off.
- `choice`: `{"value": "level", "options": ["Easy", "Hard"]}`. The value is the place in the list, from 0. Left and right change it.
- `turn`: actions for left and right. `by` is -1 or 1 in them: `{"set": {"page": "(page + by + 4) % 4"}}`.
- `slider`: `{"value": "speed", "min": 0, "max": 100, "step": 5}`.
- `each`: one row for each thing of a list: `"teams"`, `"stadiums"` (those that are unlocked) or `{"players": "Brazil"}`. In such a row `item` is the thing's
  number and `item_name` its name. Created teams are not in the list.

### Texts

`"Wins: {wins}"` puts an expression between other words. `"@hello"` takes a text from `texts`:

```json
{"menus": {"texts": {"hello": {"en": "Welcome", "fr": "Bienvenue", "de": "Willkommen", "es": "Bienvenido", "it": "Benvenuto"}}}}
```

English must be there. It is shown for a language you leave out. A text that starts with `~k` is one of the game's own, in all its languages: `~kBUTTON_BACK`.
A text has up to 200 characters, only letters of western European languages, and no `&`.

### Expressions

Numbers, `"texts"`, `true`, `false`, the names of your values, `+ - * / %`, `< > <= >= == !=`, `&& || !`, `a ? b : c`, brackets, `min(a, b)`, `max(a, b)`
and `int(a)`. There are no loops, so a menu always comes to an end.

### What is remembered

Every value lasts while the game runs, and is part of a quick save. The ones in `saved` are also written when the game saves, to `card.restreet` beside the
memory card, and come back when that save is loaded:

- They always match the save they were written with. Another save has other values, and a new one starts with yours from `values`.
- They stay when your mod is updated or turned off. A value you no longer declare is dropped at the next save, so do not rename them.
- The game's own save is not touched. A change made after the last save is lost when the game is closed, as the game's own progress is.

### Actions

| Action | Does |
|---|---|
| `{"open": "club"}` | opens a screen of yours (add `"replace": true` to omit the current screen from Back history, and `"save": true` to save the game on the way, as the player set saving), or one of the game's: `{"open": "f_MAIN_i_0300", "background": "f_bg_options"}` |
| `{"back": true}` | goes back to the screen before, with the cursor where it was. The back button does this too |
| `{"set": {"wins": "wins + 1"}}` | changes values |
| `{"random": "luck", "of": 6}` | a whole number from 0 to 5. The same steps give the same numbers. With `"stream": "seed"` they come from a row of their own, kept in your value `seed`, which starts as `""` |
| `{"shuffle": "seed"}` | begins such a row anew, from the moment of the player's press |
| `{"dress": {}}` | turns a player of your mod into somebody else, see below |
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
{"match": {"home": "Brazil", "away": "England", "stadium": "westway", "end": "goals", "target": 3, "difficulty": "hard", "then": "result"}}
```

| Field | Holds |
|---|---|
| `home`, `away` | a team by name, by its key in your `teams`, or by number |
| `then` | the screen of yours that opens after the match |
| `stadium` | a stadium (`sdk list stadiums`) or your own by its key; without it, any |
| `home_players`, `away_players` | four players, the goalkeeper first |
| `end` | `time`, `goals`, `gamebreaker points`, `trick points`, `goal difference`, `back to basics` or `panna` |
| `target`, `seconds` | what `end` needs |
| `difficulty` | `easy`, `medium`, `hard` or `super hard` |
| `head_start` | goals to begin with, `[home, away]` |
| `ball` | 1 to 13 |
| `pads` | the side of each controller, `home`, `away` or `none`. `["home"]` unless you say so. A side without one is the computer's |

Where a number can stand, `{"value": "an expression"}` can too: `"home": {"value": "team"}`.

Afterwards these can be read in expressions and texts: `match_state` (`finished`, or `left` when the player quit), `match_winner` (`home`, `away`, `draw`),
`match_time`, and for each side, `match_home_...` and `match_away_...`: `goals`, `shots`, `points`, `beats`, `possession`, `attempted_beats`, `blocked_beats`,
`gamebreakers`, `combo`, `combo_value`.

In a match without controllers nobody can pause or skip. The screen after it goes on by itself.

### Players made while playing

`dress` gives a player from your own `players` another name, look and abilities, until it does so again or the game is closed. Do it before each match:

```json
{"players": {"rookie": {"like": "RONALDINHO", "first_name": "FIRSTABCDEFGHIJKLM", "last_name": "ROOKIEABCDEFGHIJKLM", "number": 9, "position": "forward"}},
 "menus": {"values": {"look": 22, "luck": 5, "name": "Kano"}, "screens": {"club": {"title": "Club", "items": [{"text": "Dress", "do": [
   {"dress": {"player": "rookie", "like": {"value": "look"}, "kit": 22, "last_name": "{name}", "number": 9, "position": 3,
              "stats": {"pace": "60 + luck", "shooting": 55, "skill": 70, "defence": 30, "strength": 48}}}]}]}}}}
```

`like` is the player whose face and build it gets, `kit` the one whose shirt, shorts and socks. `position` is 0 for a goalkeeper, then defender, midfielder and forward.
A new name has room for as many letters as the longest it had, so give the player long first and last names of its own in `players`, such as `ROOKIEABCDEFGHIJKLM`.

## When something happens

```json
{"menus": {
  "values": {"goals": 0, "won": 0}, "saved": ["won"],
  "on": {
    "goal": [{"set": {"goals": "goals + 1"}}],
    "match_ended": [{"if": "match_winner == \"home\"", "then": [{"set": {"won": "won + 1"}}]}]}}}
```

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

`add` works for menus that are a plain list. `sdk check` says so when one is not.

## Several mods

- Any number of mods can add rows to the same menu. They come in the order of the mods' `priority`.
- Two mods that change the same thing of the same clip are refused, and the message names both and the thing. `overrides` in `mod.json` allows it on purpose.
- Values belong to their mod. Another mod cannot read or change them.
- With a mod turned off the menus are the game's own again: its files are never changed.

## Testing

A menu test is a text file with one step a line. `sdk menu test FILE MOD... --out DIR` plays it and writes `result.json`, `sheet.png` and `game.log`. The game
gets a memory card and folders of its own, never yours.

| Step | Does |
|---|---|
| `main menu` | from the title to the main menu |
| `go XMYMENU club f_bg_default MAIN` | opens a screen at once: section, name, background, context |
| `screen f_XMYMENU_club 600` | waits until this screen is there, up to 600 frames |
| `press cross` | presses a button. `press p2.down 20` holds down on controller 2 for 20 frames |
| `wait 60` | waits 60 frames, a little over a second |
| `expect interactive.modV.wins 4` | fails unless a variable has this value |
| `value interactive.modCursor` | writes a variable to `result.json` |
| `shot name` | takes a picture |

`--card FILE` lets a test use and keep a memory card, to test what is saved. It must be a file outside ReStreet's own folder.

`./restreet sdk menu sweep my-menu --out DIR` opens every screen of the game with your mod on, first the menus' and then those of a match, and says which do not open. It takes a few minutes; `--only INGAME` does one part.

Your screens are named `f_X`, the letters and digits of the mod's id in capitals, `_` and the screen's name. `interactive` is the open screen, `modV` its values, `modCursor` the chosen row,
`r_0.topText.text` the words of the first row on screen.

## Limits

- 200 rows in a list, 4000 actions in a mod, ifs up to 6 deep, 16 screens to go back through, about 128 KB of values for all mods together.
- No pictures of your own in a menu yet. `like` gives you those of any screen, and `textures/` repaints them.
- During a match, `change` can edit `f_INGAME_i_...` screens. Only the pause menu accepts added rows.
- Pause screens support text parts, grids, choices, sliders and toggles. They use a fixed layout for the background and prompts. They cannot use `like`, pictures, `each`, `ask` or `match`.

## When something is wrong

| You see | Do this |
|---|---|
| `unknown field` | the message lists the fields there are |
| `there is no value 'x'` | add it to `values` |
| `this screen is not a list rows can be added to` | add your row to `f_MAIN_i_0350` or `f_MAIN_i_0100` instead |
| `the screen has no text` | copy it from `sdk menu show`, with its `~k` |
| a test stops with `still not at` | look at `sheet.png` and the `[menu]` lines of `game.log`: they show every command and its answer |
