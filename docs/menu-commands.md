# Menu commands

Made by `./restreet sdk menu reference` from `tools/apt/menu_notes.json`: change the notes, not this page.

The game's menus are small Flash-like movies (EA calls them APT). A screen draws itself and reads the pad; everything else, from the chosen team to the
memory card, belongs to the game's program. The two talk through commands:

```
command("teaminfo?sub=getteam&side=0", this);
```

- The text before `?` names the command. `sub` says what to do; `mc` uses `cmd` for that, and `pause` uses `gameControl`. The rest are arguments, as `name=value`.
- The answer is a text such as `teamid=12&logoid=12`. Each part becomes a variable of the clip given as second argument, here `this`, so the next line
  of the script can read `teamid`. All values arrive as text: use `Number()` before you calculate.
- A command or `sub` the program does not know does nothing, and says nothing on screen. Mind the spelling, capitals included.
- `N` in a name stands for a number that counts from 0: `teamid0`, `teamid1` and so on, usually with a `count`.
- A text that starts with `~` is a key of the game's language files, such as `~kMENU_YES`.

`./restreet sdk menu commands WORD` names the screens that send a command, and `./restreet sdk menu show SCREEN` shows how they use it.

**How sure is this?** Most of it was read from the program's code that answers the command. "Known from the screens only" marks what comes from the menus that
send it and from its name. "Confirmed in the running game" marks those that were sent there, with an answer or an effect that agrees with what is written here.

## Setting up a match from a menu

The game keeps one set of choices: sides, teams, players, pitch, rules, difficulty. The commands fill it in, and leaving the menus through `NavTo` starts the match.
This is the order the game's own screens use for a friendly:

1. Pick sides (`f_GAME_i_0100`): `controller?sub=setcontrol&controllerid=1&selectedside=-1` for each pad, 1 to 4. -1 is home, 0 nobody, 1 away. A side without
   a pad is played by the computer. `controller?sub=setfilter&controllerid=1&value=1` ignores a pad that does not play; here pads count from 0.
2. Teams (`f_GAME_i_0400`): `teaminfo?sub=setteam&side=0&teamid=12`, then the same with `side=1`. Each also fills in the team's default four players.
   `teaminfo?sub=getteamids&side=0` lists what can be chosen. Then `stadium?sub=randomvenue`, so that there is a pitch in any case.
3. Players (`f_GAME_i_0200`): `playerinfo?sub=fulllineup&side=0` lists them, `playerinfo?sub=setlineup&side=0&count=4&player0=...&player1=...&player2=...&player3=...`
   chooses them, the goalkeeper as `player0`. Always after `setteam`, which would undo it.
4. Pitch (`f_GAME_i_0300`): `stadium?sub=venuelist` lists the pitches, `stadium?sub=setvenuebyid&venueid=3` chooses one.
5. Rules (`f_GAME_i_0500`): `rules?sub=setrules&difficulty=1&headstarthome=0&headstartaway=0&endgame=1&matchtimesecs=360&goalstowin=5&gameball=1`, all seven at once.
6. Start: `_parent.Click("next")`. CommonComponents turns it into `NavTo?sub=navTo&currentId=f_GAME_0500_bnext_FRIENDLY`. That row of the navigation table leads
   to the section EXIT with the context FRIENDLY: the program marks the match as a friendly, takes the rules above, and answers with a loading screen.
   The loading screen sends `Playgame`, and the match loads.

Play Now is shorter: sides, then teams, then `f_GAME_0400_bdefault_GAMEON`. The program then puts its own rules in place (first to five goals, no head start, a fixed
ball), so `setrules` has no effect there; the difficulty stays. A screen of your own can send steps 1 to 5 by itself in this order, but it needs a way out:
a row of the navigation table whose section is EXIT and whose context is GAMEON or FRIENDLY. No command starts a match without one.

The contexts MINIGAME, RTSINTRO and RTSGAME start the juggling game (after `MiniGame?sub=setupGame`) and the matches of Rule the Street (after
`rts?sub=setupIntroGame`, or `rts?sub=selectEvent` and `rts?sub=runSelectedEvent`).

## Reading the result

After the match the screens of the match archive ask for it:

- `gamestats?sub=finalscore` gives both names and the score (`score_0` home, `score_1` away). No screen of the disc uses it, but the program answers it.
- `gamestats?sub=scoredesc` says how it was won and by which side (`winTeam`), `gamestats?sub=matchtime` how long it took.
- `gamestats` gives the table of statistics, `gamestats?sub=venueinfo` the teams and the place.
- `gamestats?sub=getSkillBills` and, in Rule the Street, `rts?sub=getRewards` give what was earned.
- `rules?sub=getgametype` tells which kind of match it was, `ingame?sub=rematch` and `ingame?sub=rematchswitch` play it again.

## audiooptions

### `audiooptions?sub=getoptions`

Reads one sound setting. Confirmed in the running game.

- Arguments:
  - `option`: 0 music, 1 sound effects, 2 ambient, 3 match display (HUD), 4 audio mode
- Answer:
  - `value`: a volume from 0 to 10; for option 4, 0 stereo, 1 mono, 2 Pro Logic II

### `audiooptions?sub=musicstate`

Turns the menu music on, or off for a video. Confirmed in the running game.

- Arguments:
  - `value`: 1 on, 0 off

### `audiooptions?sub=setfocus`

Tells the music player which row of the sound settings is selected, so that music pauses or plays. Which of the two happens when was not worked out. Known from the screens only.

- Arguments:
  - `option`: number of the row; only 0 (music) against the rest makes a difference

### `audiooptions?sub=setoptions`

Changes one sound setting. It is heard at once. Confirmed in the running game.

- Arguments:
  - `option`: as for getoptions
  - `value`: as for getoptions

## audiosfx

### `audiosfx?sub=playsfx`

Plays a menu sound. Confirmed in the running game.

- Arguments:
  - `name`: name of the sound. The menus use kCMN_ACCEPT, kCMN_BACK, kCMN_BACK_LEAVE_SCREEN, kCMN_DOWN, kCMN_END_OF_LIST, kCMN_ERROR, kCMN_LEFT, kCMN_MENU_ACCEPT, kCMN_MENU_FOCUS, kCMN_MENU_SELECT, kCMN_NEXT, kCMN_RIGHT, kCMN_SELECT, kCMN_SELECT_LOCKED, kCMN_UP, kINGAME_KILL_PAUSE, kINGAME_PAUSE, kKEYBOARD_DEL, kKEYBOARD_DONE, kKEYBOARD_MOVEMENT, kKEYBOARD_SPACE, kKEYBOARD_TYPE_LETTER, kKEYPAD_ERROR, kKEYPAD_TOGGLE, kMUSIC_PAUSE, kMUSIC_UNPAUSE, kOPTIONS_TOGGLE_LEFTRIGHT, kPICKSIDES_CONTROLLER_MOVE, kPROFILE_DELETE, kRADIO_CHANGE, kSTART_ENTER_GAME, kVENUE_GLOBE_SPIN

## controller

### `controller?sub=getcontrol`

Which side a pad is on. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad, 1 to 4
- Answer:
  - `selectedside`: -1 home, 0 none, 1 away

### `controller?sub=getvibration`

Whether a pad vibrates. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad
- Answer:
  - `value`: 1 on, 0 off

### `controller?sub=ispluggedin`

Whether a pad is connected. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad, 0 to 3 (one less than for setcontrol)
- Answer:
  - `pluggedin`: 1 or 0

### `controller?sub=resetunplugged`

Forgets that a pad was pulled out. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad, 0 to 3

### `controller?sub=setcontrol`

Puts a pad on a side. This is what makes a side human: a side without a pad is played by the computer. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad, 1 to 4
  - `selectedside`: -1 home, 0 none, 1 away

### `controller?sub=setfilter`

Ignores a pad, or listens to it again. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad, 0 to 3
  - `value`: 1 ignore, 0 listen

### `controller?sub=setvibration`

Turns vibration on or off. The program sets all four pads, whichever is named. Confirmed in the running game.

- Arguments:
  - `controllerid`: the pad that gives the sample shake
  - `value`: 1 on, 0 off
  - `noshock`: anything but 0 leaves the sample shake out

## createpitch

### `createpitch?sub=acceptchanges`

Keeps the changes on trial. Confirmed in the running game.

### `createpitch?sub=camera`

Looks at another part of the pitch. Confirmed in the running game.

- Arguments:
  - `cid`: 0 pitch, 1 fence, 2 goal, 3 to 6 the four sides, 7 random

### `createpitch?sub=cancel`

Ends the editor and drops the changes, also those that acceptchanges kept. Confirmed in the running game.

### `createpitch?sub=clearActivePitch`

Forgets the chosen pitch. Confirmed in the running game.

### `createpitch?sub=clearchanges`

Meant to drop the changes on trial. In the running game a surface set with edit and a random pitch stayed.

### `createpitch?sub=config`

Changes what the pad does in the editor. The game's own screens sent it in the running game; what it did could not be seen.

- Arguments:
  - `mode`: view to look round, edit to change things

### `createpitch?sub=country`

Chooses the country of a pitch. The game's own screens sent it in the running game; what it did could not be seen.

- Arguments:
  - `country`: row of the country, from 0

### `createpitch?sub=createPitch`

Makes a pitch in the chosen place. Confirmed in the running game.

- Arguments:
  - `pitchName`: name

### `createpitch?sub=deletePitch`

Deletes a pitch, also from Rule the Street. Confirmed in the running game.

- Arguments:
  - `pitchSlot`: place, 0 to 9

### `createpitch?sub=done`

Ends the editor and keeps the pitch. Confirmed in the running game.

### `createpitch?sub=edit`

Changes one part of the pitch on trial. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the pitch, such as FENCESHAPE, GOALPOSTCOLOURA or PITCHMORPH
  - `aid`: number of the asset, or value of a slider
- Answer:
  - `cur`: the one there is now

### `createpitch?sub=editstate`

Changes the state of an asset on trial.

- Arguments:
  - `cat`: name of the part of the pitch, such as FENCESHAPE, GOALPOSTCOLOURA or PITCHMORPH
  - `aid`: number of the asset
  - `astate`: number of the state
- Answer:
  - `cur`: the one there is now

### `createpitch?sub=getActivePitchID`

The chosen pitch. Confirmed in the running game.

- Answer:
  - `pitchID`: number of the pitch, 999 plus its place
  - `pitchName`: name

### `createpitch?sub=getCountryList`

The countries a pitch can be in. Confirmed in the running game.

- Answer:
  - `numCountries`: how many
  - `countryN`: the country
  - `cityN`: its city

### `createpitch?sub=getPitchList`

The created pitches, in 10 places. Confirmed in the running game.

- Answer:
  - `pitchN`: name
  - `emptyN`: 1 if the place is empty

### `createpitch?sub=grayed`

Which options of a group cannot be used with what is there. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the pitch, such as FENCESHAPE, GOALPOSTCOLOURA or PITCHMORPH
- Answer:
  - `grayedN`: 1 if row N cannot be used

### `createpitch?sub=haspitchchanged`

Whether an asset was changed with edit since the editor was opened. A random pitch does not count, and it stays 1 after clearchanges and acceptchanges. Confirmed in the running game.

- Answer:
  - `changed`: 1 or 0

### `createpitch?sub=init`

What can be chosen for one part of the pitch. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the pitch, such as FENCESHAPE, GOALPOSTCOLOURA or PITCHMORPH
- Answer:
  - `total`: how many
  - `cur`: row of the one worn
  - `aid_N`: number of the asset
  - `colour_N`: its colour as red, green, blue in one number, -1 for none
  - `lock_N`: 1 locked
  - `thumbset`: file of the pictures
  - `thumbprefix`: start of their names
  - `astate_N`: state of the asset
  - `astatecount_N`: how many states it has

### `createpitch?sub=isPitchOnRTS`

Whether a pitch is the home of a team of Rule the Street. Confirmed in the running game.

- Arguments:
  - `pitchSlot`: place, 0 to 9
- Answer:
  - `pitchOnRTS`: 1 or 0

### `createpitch?sub=loadchar`

Loads the player figure again after the pitch editor. The game's own screens sent it in the running game; what it did could not be seen. Known from the screens only.

### `createpitch?sub=purgechar`

Frees the memory of the player figure before the pitch editor is loaded. The game's own screens sent it in the running game; what it did could not be seen. Known from the screens only.

### `createpitch?sub=randomize`

Builds a pitch at random. Known from the screens only. Confirmed in the running game.

### `createpitch?sub=setActivePitch`

Chooses the pitch to work on. Confirmed in the running game.

- Arguments:
  - `pitchSlot`: place, 0 to 9

## createplayer

### `createplayer?sub=clearActivePlayer`

Forgets the chosen place. Confirmed in the running game.

### `createplayer?sub=createPlayer`

Makes a player in the chosen place. Confirmed in the running game.

- Arguments:
  - `playerName`: name

### `createplayer?sub=deletePlayer`

Deletes a player, also from created teams and Rule the Street. Confirmed in the running game.

- Arguments:
  - `playerSlot`: place, 0 to 7

### `createplayer?sub=getPlayerList`

The created players, in 8 places. Confirmed in the running game.

- Answer:
  - `playerIDN`: number of the player; missing for an empty place
  - `playerN`: name
  - `playerPositionN`: 0 goalkeeper

### `createplayer?sub=isPlayerOnCT`

Whether a player is in a created team. Confirmed in the running game.

- Arguments:
  - `playerID`: number of the player
- Answer:
  - `playerOnCT`: 1 or 0

### `createplayer?sub=isPlayerOnRTS`

Whether a player is in a squad of Rule the Street. Confirmed in the running game.

- Arguments:
  - `playerID`: number of the player
- Answer:
  - `playerOnRTS`: 1 or 0

### `createplayer?sub=setActivePlayer`

Chooses the place to work on. Confirmed in the running game.

- Arguments:
  - `playerSlot`: place, 0 to 7

### `createplayer?sub=setPlayerNumber`

Sets the shirt number of the chosen player. The game's own screens sent it in the running game; what it did could not be seen.

- Arguments:
  - `playerNumber`: the number

### `createplayer?sub=setPlayerPosition`

Sets the position of the chosen player. Confirmed in the running game.

- Arguments:
  - `playerPosition`: 0 goalkeeper, 1 field player

## CreateTeam

### `CreateTeam?sub=ClearActiveTeam`

Forgets the chosen place. Confirmed in the running game.

### `CreateTeam?sub=CreateTeam`

Makes a team in the chosen place. Confirmed in the running game.

- Arguments:
  - `teamName`: name

### `CreateTeam?sub=DeleteTeam`

Deletes a team. Confirmed in the running game.

- Arguments:
  - `teamSlot`: place, 0 to 9

### `CreateTeam?sub=Done`

Keeps the chosen team. Confirmed in the running game.

- Arguments:
  - `logoID`: badge
  - `player0`: number of a player
  - `player1`: number of a player
  - `player2`: number of a player
  - `player3`: number of a player

### `CreateTeam?sub=GetActiveTeamSlot`

The chosen place. Confirmed in the running game.

- Answer:
  - `currentSlot`: place, 0 to 9, or -1

### `CreateTeam?sub=GetNationalTeam`

A team players can be taken from. Confirmed in the running game.

- Arguments:
  - `index`: row of the team, from 0
- Answer:
  - `teamName`: name
  - `playerCount`: how many players
  - `playerIDN`: the players
  - `playerPositionN`: their positions

### `CreateTeam?sub=GetNationalTeamCount`

How many teams players can be taken from. Confirmed in the running game.

- Answer:
  - `nationalTeamCount`: how many

### `CreateTeam?sub=GetTeamList`

The created teams, in 10 places. Confirmed in the running game.

- Answer:
  - `teamN`: name; missing for an empty place
  - `ratingN`: rating
  - `logoN`: badge

### `CreateTeam?sub=GetTeamLogoID`

Badge of a created team. Confirmed in the running game.

- Arguments:
  - `teamID`: number of the team, 500 to 509
- Answer:
  - `logoID`: badge

### `CreateTeam?sub=GetTeamLogoIDByTeamSlot`

Badge of the chosen team. Confirmed in the running game.

- Answer:
  - `logoID`: badge

### `CreateTeam?sub=GetTeamName`

Name of the chosen team. Confirmed in the running game.

- Answer:
  - `teamName`: name

### `CreateTeam?sub=GetTeamPlayer`

A player of the chosen team. Confirmed in the running game.

- Arguments:
  - `teamSlot`: place in the team, 0 to 3
- Answer:
  - `playerID`: number of the player
  - `nationalID`: number of the player's national team, 32765 if there is none

### `CreateTeam?sub=GetTeamRating`

Rating of the chosen team. Confirmed in the running game.

- Answer:
  - `logoID`: the rating (the program gives it this name)

### `CreateTeam?sub=SetActiveTeam`

Chooses the place to work on. Confirmed in the running game.

- Arguments:
  - `teamSlot`: place, 0 to 9

### `CreateTeam?sub=unify`

Gives the chosen team the clothes of one of its players.

- Arguments:
  - `playerID`: number of the player

## eatrax

### `eatrax?sub=GetDJ`

Which presenter is set. Confirmed in the running game.

- Answer:
  - `value`: number of the presenter

### `eatrax?sub=SetCustomPlaylist`

Tells the music player to take the custom playlist over. Known from the screens only. Confirmed in the running game.

### `eatrax?sub=SetDJ`

Sets the presenter. Confirmed in the running game.

- Arguments:
  - `value`: number of the presenter

### `eatrax?sub=chyronpos`

Meant to move the box that names the song. The program reads the number and does nothing with it. Confirmed in the running game.

- Arguments:
  - `chyron`: 0 or 1

### `eatrax?sub=chyronstate`

Meant to turn the box that names the song on or off. The program reads the number and does nothing with it. Confirmed in the running game.

- Arguments:
  - `chyron`: 0 or 1

### `eatrax?sub=cleartrax`

Empties the custom playlist. Confirmed in the running game.

### `eatrax?sub=currentsong`

What is playing now. Confirmed in the running game.

- Answer:
  - `found`: 1 if a song is playing
  - `songindex`: number of the song in the game's song table
  - `song`: full title
  - `shortSong`: short title
  - `artist`: artist
  - `album`: album, empty text if none

### `eatrax?sub=exitnotify`

Tells the music player that the playlist screen is being left. The game's own screens sent it in the running game; what it did could not be seen. Known from the screens only.

### `eatrax?sub=getcustomtrax`

The custom playlist. Confirmed in the running game.

- Answer:
  - `count`: songs listed
  - `enabledCount`: songs not empty
  - `trackIDN`: number of the song
  - `songN`: title
  - `shortSongN`: short title
  - `artistN`: artist
  - `albumN`: album
  - `songindexN`: its place in the playlist

### `eatrax?sub=getoneradiotrax`

Title and artist of one song. Confirmed in the running game.

- Arguments:
  - `value`: row of the song table, from 0
- Answer:
  - `songName`: full title
  - `songNameShort`: short title
  - `artist`: artist
  - `album`: its album
  - `trackID`: number of the song
  - `radioID`: its station

### `eatrax?sub=getoneradiotraxid`

Number and station of one song, without its texts. Confirmed in the running game.

- Arguments:
  - `value`: row of the song table, from 0
- Answer:
  - `trackID`: number of the song
  - `radioID`: its station

### `eatrax?sub=getradioartists`

The artists of one station. Confirmed in the running game.

- Arguments:
  - `radioid`: number of the station
- Answer:
  - `count`: how many
  - `artistN`: the artists

### `eatrax?sub=getradioid`

The radio station that is set. Confirmed in the running game.

- Answer:
  - `radioid`: number of the station; the radio screen writes its row, 0 to 3

### `eatrax?sub=getroaming`

Whether international roaming is on. Confirmed in the running game.

- Answer:
  - `value`: 1 on, 0 off

### `eatrax?sub=getstation`

The radio station that is playing. Confirmed in the running game.

- Answer:
  - `radioid`: number of the station

### `eatrax?sub=getstationbeforecustom`

The station to go back to when the player gives up the custom playlist. Confirmed in the running game.

- Answer:
  - `radioid`: number of the station

### `eatrax?sub=gettraxcount`

How many songs there are. Confirmed in the running game.

- Answer:
  - `traxCount`: number of songs

### `eatrax?sub=playsong`

Plays one song. Confirmed in the running game.

- Arguments:
  - `songindex`: number of the song (trackID)

### `eatrax?sub=setradioid`

Sets the radio station and tunes to it. Confirmed in the running game.

- Arguments:
  - `radioid`: number of the station; the radio screens write 0 to 3

### `eatrax?sub=setroaming`

Turns international roaming on or off. Confirmed in the running game.

- Arguments:
  - `value`: 1 on, 0 off

### `eatrax?sub=setsongbyslot`

Puts a song in the custom playlist. Confirmed in the running game.

- Arguments:
  - `songindex`: place in the playlist, 0 to 24
  - `song`: number of the song, -1 for none

### `eatrax?sub=setstationbeforecustom`

Remembers the station to go back to. Confirmed in the running game.

- Arguments:
  - `radioid`: number of the station

## EditAvatar

### `EditAvatar?sub=HSVtoRGB`

Works out a colour for the colour picker. Confirmed in the running game.

- Arguments:
  - `hue`: hue
  - `saturation`: saturation
  - `value`: value
  - `brightness`: brightness
  - `contrast`: contrast
- Answer:
  - `rgb`: the colour in one number

### `EditAvatar?sub=acceptchanges`

Keeps the changes on trial. The game's own screens sent it in the running game; what it did could not be seen.

### `EditAvatar?sub=camera`

Looks at another part of the player. Confirmed in the running game.

- Arguments:
  - `cid`: number of the view, 0 to 59

### `EditAvatar?sub=clearActivePlayer`

Forgets the player to edit. Confirmed in the running game.

### `EditAvatar?sub=clearchanges`

Meant to drop the changes on trial of one part. In the running game a shirt set with edit stayed.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR

### `EditAvatar?sub=destroy`

Removes the figure from the screen. The game's own screens sent it in the running game; what it did could not be seen.

### `EditAvatar?sub=done`

Ends the editor and keeps the player. Known from the screens only. Confirmed in the running game.

### `EditAvatar?sub=edit`

Changes one part of the player on trial. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
  - `aid`: number of the asset, or value of a slider
- Answer:
  - `cur`: number of the asset there is now, or value of the slider

### `EditAvatar?sub=getCurrentColor`

The colour a part has. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `hue`: hue
  - `saturation`: saturation
  - `value`: value
  - `brightness`: brightness
  - `contrast`: contrast

### `EditAvatar?sub=getCustomColor`

The player's own colour for a part. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `hue`: hue
  - `saturation`: saturation
  - `value`: value
  - `brightness`: brightness
  - `contrast`: contrast

### `EditAvatar?sub=getLogoColour`

The colours of the badge on a shirt or hat. Confirmed in the running game.

- Arguments:
  - `cat`: TOPLOGOFRONT or HEADGEARHATLOGO
  - `name`: sent by the script, not used
- Answer:
  - `total`: 10
  - `cur`: the one chosen

### `EditAvatar?sub=getplayerid`

The player being edited. Confirmed in the running game.

- Answer:
  - `cpplayerid`: number of the player
  - `playername`: name
  - `firsttime`: seen as 2 before a player was made; the other numbers were not checked

### `EditAvatar?sub=grayed`

Which options of a group cannot be used with what is worn. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `grayedN`: 1 if row N cannot be used

### `EditAvatar?sub=init`

What can be chosen for one part of the player. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `total`: how many
  - `cur`: row of the one worn
  - `aid_N`: number of the asset
  - `colour_N`: its colour as red, green, blue in one number, -1 for none
  - `lock_N`: 1 locked
  - `thumbset`: file of the pictures
  - `thumbprefix`: start of their names

### `EditAvatar?sub=initheight`

The range of the player's height. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `minheight`: smallest
  - `maxheight`: largest
  - `cur`: now
  - `total`: how many steps

### `EditAvatar?sub=inittweak`

The sliders of one part of the body. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
- Answer:
  - `total`: how many
  - `twN_hash`: name to give to edit as cat
  - `twN_rmin`: smallest value
  - `twN_rmax`: largest value
  - `twN_rstep`: step
  - `twN_cur`: value now

### `EditAvatar?sub=rand`

Dresses the player at random. Known from the screens only. Confirmed in the running game.

### `EditAvatar?sub=resetPlayer`

Puts the figure back into its start state. What exactly is reset is unknown. Known from the screens only. Confirmed in the running game.

### `EditAvatar?sub=rotdis`

Sets a switch for turning the figure with the stick, judging by its name; the effect was not checked. Known from the screens only. Confirmed in the running game.

- Answer:
  - `rotdis`: the switch, 0 or 1

### `EditAvatar?sub=setActivePlayer`

Chooses the player to edit, before the editor is opened. Confirmed in the running game.

- Arguments:
  - `setplayerid`: number of the player

### `EditAvatar?sub=setCustomColor`

Sets the player's own colour for a part. Confirmed in the running game.

- Arguments:
  - `cat`: name of the part of the player, such as TOPPATTERN, BOTTOMPATTERN or HAIRCOLOUR
  - `hue`: hue
  - `saturation`: saturation
  - `value`: value
  - `brightness`: brightness
  - `contrast`: contrast

### `EditAvatar?sub=setLogoColour`

Chooses the colour of the badge. Confirmed in the running game.

- Arguments:
  - `cat`: as for getLogoColour
  - `index`: number of the colour
  - `name`: sent by the script, not used

### `EditAvatar?sub=snapshot`

Takes the picture of the player that the lists show. Known from the screens only. Confirmed in the running game.

## gameplay

### `gameplay?sub=getcamera`

The camera. Confirmed in the running game.

- Answer:
  - `value`: 0 end close, 1 end medium, 2 end far, 3 side close, 4 side far

### `gameplay?sub=getdifficulty`

The difficulty. Confirmed in the running game.

- Answer:
  - `value`: 0 easy, 1 medium, 2 hard, 3 super hard

### `gameplay?sub=gethudoption`

Whether one part of the match display is shown. Confirmed in the running game.

- Arguments:
  - `option`: which part: 0 callouts, 1 player names, 2 shot display, 3 trick stick
- Answer:
  - `value`: 1 on, 0 off

### `gameplay?sub=getreplays`

Whether replays are shown. Confirmed in the running game.

- Answer:
  - `value`: 1 on, 0 off

### `gameplay?sub=setcamera`

Sets the camera, during a match at once. Confirmed in the running game.

- Arguments:
  - `value`: as for getcamera

### `gameplay?sub=setdifficulty`

Sets the difficulty. It is the same setting as in rules?sub=setrules. Confirmed in the running game.

- Arguments:
  - `value`: 0 easy, 1 medium, 2 hard, 3 super hard

### `gameplay?sub=sethudoption`

Shows or hides one part of the match display. Confirmed in the running game.

- Arguments:
  - `option`: which part: 0 callouts, 1 player names, 2 shot display, 3 trick stick
  - `value`: 1 on, 0 off

### `gameplay?sub=setreplays`

Turns replays on or off. Confirmed in the running game.

- Arguments:
  - `value`: 1 on, 0 off

## gamestats

### `gamestats`

The statistics of the match, home and away. Confirmed in the running game.

- Answer:
  - `MAX_NUM_STAT`: how many rows: 11, or 6 in a back to basics match
  - `desc_N`: name of the row as a text key
  - `stat_h_N`: value of the home side
  - `stat_a_N`: value of the away side. With 11 rows they are the final score, shots, points, beats, possession, goals, attempted beats, blocked beats, gamebreakers, best combo and value of the best combo

### `gamestats?sub=getSkillBills`

The skill bills earned in the match. Confirmed in the running game.

- Answer:
  - `goalsSB`: for goals
  - `beatsSB`: for beats
  - `tricksSB`: for tricks
  - `RTSTeam`: side of the team of Rule the Street, as far as the code shows

### `gamestats?sub=matchtime`

How long the match took. Confirmed in the running game.

- Answer:
  - `matchtime`: as 00:00:00

### `gamestats?sub=scoredesc`

How the match was won. Confirmed in the running game.

- Answer:
  - `scoredesc`: the sentence as a text key with its number
  - `winTeam`: home or away, empty for a draw

### `gamestats?sub=venueinfo`

Teams and place of the match. Confirmed in the running game.

- Answer:
  - `teamname_0`: home team
  - `teamname_1`: away team
  - `venuecity`: city, or the name of a created pitch
  - `venuecountry`: country

## getConsole

### `getConsole`

The console. Confirmed in the running game.

- Answer:
  - `console`: ps2
  - `setLanguage`: the language, as for SetLang
  - `sku`: pal

## getRandom

### `getRandom`

A random number. Confirmed in the running game.

- Answer:
  - `rando`: 0 to 999

## getRunLevel

### `getRunLevel`

The kind of build. Confirmed in the running game.

- Answer:
  - `runlevel`: release

## ingame

### `ingame?sub=forfeit`

Meant to give the match up. The program has no such command: it does nothing, and the match goes on. Confirmed in the running game.

### `ingame?sub=gametype`

The kind of match, as rules?sub=getgametype. Confirmed in the running game.

- Answer:
  - `gametype`: as for rules?sub=getgametype

### `ingame?sub=isInGame`

Whether a match is loaded. Confirmed in the running game.

- Answer:
  - `inGame`: 1 or 0

### `ingame?sub=rematch`

Starts the match again with the same sides. Confirmed in the running game.

### `ingame?sub=rematchswitch`

Starts the match again with home and away swapped. Confirmed in the running game.

## mc

### `mc?cmd=getautosave`

How saving is set. Confirmed in the running game.

- Answer:
  - `option`: 0 off, 1 ask, 2 automatic, 3 the card was pulled out

### `mc?cmd=load`

Loads from the memory card, with the game's own messages. Confirmed in the running game.

- Arguments:
  - `data`: gamedata or activeprofile; the program does the same for both

### `mc?cmd=save`

Saves to the memory card, with the game's own messages. Confirmed in the running game.

- Arguments:
  - `data`: gamedata or activeprofile; the program does the same for both

### `mc?cmd=savegameexists`

Meant to ask whether there is a save. The program does nothing. Confirmed in the running game.

### `mc?cmd=select`

Answers a message of the memory card. Confirmed in the running game.

- Arguments:
  - `option`: number of the choice, 0 to 3

### `mc?cmd=setautosave`

Sets how saving works. Confirmed in the running game.

- Arguments:
  - `data`: 0 off, 1 ask, 2 automatic; without it a memory card task is started that was not worked out
  - `force`: 1 sets automatic saving at once; without it the game first waits for the card to be ready, as far as the code shows

### `mc?cmd=startgame`

Tells the memory card part that the start of the game is over and play may begin. Known from the screens only. Confirmed in the running game.

## MiniGame

### `MiniGame?sub=gameStatsOverlayDone`

Tells the juggling game that the player has read the result. The game's own screens sent it in the running game; what it did could not be seen. Known from the screens only.

### `MiniGame?sub=getLastGameStats`

The result of the last turn. Confirmed in the running game.

- Answer:
  - `trickPoints`: points
  - `numCombos`: how many combos
  - `maxPointCombo`: points of the best combo
  - `longestCombo`: tricks of the longest combo
  - `accuracy`: accuracy as text
  - `sbEarned`: skill bills

### `MiniGame?sub=getLeaderboard`

The table of the best games. Confirmed in the running game.

- Arguments:
  - `type`: kind of game, 0 to 2
- Answer:
  - `count`: 20
  - `rankN`: place
  - `userNameN`: name
  - `trickPointsN`: points
  - `sbEarnedN`: skill bills
  - `numCombosN`: combos
  - `maxPointComboN`: points of the best combo
  - `longestComboN`: longest combo
  - `accuracyN`: accuracy

### `MiniGame?sub=getScoreboard`

The table of the players of this game. Confirmed in the running game.

- Answer:
  - `count`: how many
  - `rankN`: place
  - `userNameN`: name
  - `trickPointsN`: points
  - `sbEarnedN`: skill bills

### `MiniGame?sub=getType`

The kind of juggling game. Confirmed in the running game.

- Answer:
  - `type`: 0 to 2

### `MiniGame?sub=isGameOver`

Whether everyone has had their turn. Confirmed in the running game.

- Answer:
  - `gameOver`: 1 or 0

### `MiniGame?sub=isMultiplayer`

Whether more than one plays. Confirmed in the running game.

- Answer:
  - `multiplayer`: 1 or 0

### `MiniGame?sub=restart`

Starts the juggling game again. Confirmed in the running game.

### `MiniGame?sub=setupGame`

Prepares the juggling game. Leaving through NavTo with the context MINIGAME starts it. Confirmed in the running game.

- Arguments:
  - `type`: kind of game, 0 to 2 (the texts kMG_GAMETYPE_0 to 2)
  - `numUsers`: how many players, up to 8
  - `controllerID`: the pad they share
  - `userNameN`: name of player N
  - `playerIDN`: footballer of player N

## movieflipper

### `movieflipper?sub=mode`

Changes the state of one of the layers movies are played in. The main menu uses it for its transition; the meaning of the states is unknown. Known from the screens only. Confirmed in the running game.

- Arguments:
  - `src`: number of the layer
  - `newmode`: the state; 3 is the only one seen

### `movieflipper?sub=swap`

Swaps two of the layers movies are played in. Known from the screens only. Confirmed in the running game.

- Arguments:
  - `src`: number of the layer (1 in the main menu)
  - `dest`: number of the other layer (0 in the main menu)

## NavTo

### `NavTo?sub=initFIFAST`

Asks for the first screen after the menus were loaded: the start of the game, the menus after a match, or the pause menu, whichever applies. Confirmed in the running game.

- Answer:
  - `startAtSection`: as for navTo
  - `startAtSubSection`: as for navTo
  - `startAtContext`: as for navTo
  - `startAtBackground`: as for navTo
  - `startAtScreen`: as for navTo
  - `forceReload`: as for navTo

### `NavTo?sub=navTo`

Looks a choice up in the navigation table (xdbnavto) and answers with the screen it leads to; CommonComponents then loads that screen. A row whose section is EXIT leaves the menus: with the context GAMEON, FRIENDLY, MINIGAME, RTS, RTSINTRO or RTSGAME it prepares the match and answers with a loading screen picked at random. Confirmed in the running game.

- Arguments:
  - `currentId`: `SCREEN_bCLICK_CONTEXT`, for example f_GAME_0400_bdefault_FRIENDLY (the screen's name is without its `_i`)
  - `enablepad`: read by the program, no screen sends it; what it does is unknown
- Answer:
  - `startAtSection`: section of the next screen, such as GAME
  - `startAtSubSection`: its number or name, such as 0400
  - `startAtContext`: context to keep, such as FRIENDLY
  - `startAtBackground`: background movie, or na for none
  - `startAtScreen`: name of the next screen
  - `forceReload`: 1 if the background is to be loaded again
  - `lastNavTo`: NORECORDFOUND if the table has no such row

## onFocusGain

### `onFocusGain`

Remembers which item of a screen has the focus, for OnInitScreen. Confirmed in the running game.

- Arguments:
  - `scr`: name of the screen
  - `btnId`: name of the button; not seen to be used
  - `tabidx`: number of the item
  - `nomem`: anything but 0 means do not remember

## OnInitScreen

### `OnInitScreen`

Tells the game that a screen has started and asks which item had the focus the last time. Confirmed in the running game.

- Arguments:
  - `scr`: name of the screen
  - `startpreload`: handed to the game's loader; exact meaning unknown
  - `purgePreload`: sent by the script; its effect was not found
- Answer:
  - `tokenTabIndex`: the remembered item, or 99 if there is none

## options

### `options?sub=done`

Keeps the options as they are now: later changes are compared with these. Confirmed in the running game.

### `options?sub=getstringbykstring`

Looks a text up in the game's language. Confirmed in the running game.

- Arguments:
  - `kstring`: the key, without ~
- Answer:
  - `stringvalue`: the text

### `options?sub=haveoptionschanged`

Whether an option differs from what was kept. Confirmed in the running game.

- Answer:
  - `optionsDirty`: 1 or 0

### `options?sub=menutimer`

How long the main menu waits before the demo. Confirmed in the running game.

- Answer:
  - `menutimer`: 18000, in frames

### `options?sub=revert`

Puts the options back as they were at the last options?sub=done, volumes included. Confirmed in the running game.

### `options?sub=starttimer`

How long the start screen waits before the demo. Confirmed in the running game.

- Answer:
  - `starttimer`: 5400, in frames

## pause

### `pause?gameControl`

Sent by the match screen with the name of the pad button that was pressed (start, plug, unplug and so on). The program only answers to the words it knows; the others do nothing.

### `pause?gameControl=filterinactivecntr`

Ignores pads that play for no side, or listens to all. Confirmed in the running game.

- Arguments:
  - `filter`: 1 ignore them, 0 listen to all

### `pause?gameControl=paused`

Pauses the match. Confirmed in the running game.

### `pause?gameControl=resume`

Goes on with the match. Confirmed in the running game.

## playerinfo

### `playerinfo?sub=fulllineup`

All players of the team of a side. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
- Answer:
  - `count`: how many
  - `startidx`: where the list on screen starts: the first goalkeeper, as far as the code shows
  - `playerN`: numbers of the players

### `playerinfo?sub=fulllineupCT`

All players of any team. Confirmed in the running game.

- Arguments:
  - `side`: here the number of a team (teamid), not a side
- Answer:
  - `count`: how many
  - `startidx`: as for fulllineup
  - `playerN`: numbers of the players
  - `positionN`: their positions, 0 goalkeeper

### `playerinfo?sub=getlineup`

The four who start for a side. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
- Answer:
  - `count`: 4
  - `player0`: the goalkeeper
  - `player1`: a field player
  - `player2`: a field player
  - `player3`: a field player

### `playerinfo?sub=playername`

A player's name. Confirmed in the running game.

- Arguments:
  - `player`: number of the player; 999 and above are created players
  - `side`: sent by some screens, ignored by the program
- Answer:
  - `playername`: the name

### `playerinfo?sub=playerrating`

A player's overall rating. Confirmed in the running game.

- Arguments:
  - `player`: number of the player
- Answer:
  - `player`: the rating (the answer has the same name as the argument)

### `playerinfo?sub=playerskill`

A player's skill rating. Confirmed in the running game.

- Arguments:
  - `player`: number of the player
- Answer:
  - `player`: the rating (the answer has the same name as the argument)

### `playerinfo?sub=position`

A player's position. Confirmed in the running game.

- Arguments:
  - `player`: number of the player
  - `side`: sent by some screens, not used
- Answer:
  - `playerposition`: 0 goalkeeper; other values are field positions
  - `playerfullstrpos`: the position as a text key

### `playerinfo?sub=setlineup`

Chooses the four who start for a side. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
  - `count`: 4
  - `player0`: number of the goalkeeper
  - `player1`: number of a field player
  - `player2`: number of a field player
  - `player3`: number of a field player

### `playerinfo?sub=singleplayerskills`

A player's five abilities. Confirmed in the running game.

- Arguments:
  - `playerid`: number of the player
- Answer:
  - `playerspeed`: speed, 0 to 1
  - `playerdefence`: defence, 0 to 1
  - `playershot`: shooting, 0 to 1
  - `playerpower`: power, 0 to 1
  - `playertricks`: tricks, 0 to 1

### `playerinfo?sub=teamname`

The name of the team of a side. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
- Answer:
  - `teamName`: the name

## Playgame

### `Playgame`

Sent by every loading screen once it is on screen: lets the game go on and load what was prepared (a match, or the menus). It chooses nothing itself; without a match prepared by NavTo it does not start one. Confirmed in the running game.

## profile

### `profile?sub=clearactiveprofile`

Meant to forget the profile. The program has no profile commands: it does nothing. Confirmed in the running game.

### `profile?sub=getprofiles`

Meant to list the profiles. The program has no profile commands: it does nothing. Confirmed in the running game.

### `profile?sub=selectprofile`

Meant to choose a profile. The program has no profile commands: it does nothing. Confirmed in the running game.

- Arguments:
  - `profileIdx`: number of the profile
  - `controller`: number of the pad

## Rewards

### `Rewards?sub=acceptchanges`

Copied from the player editor (EditAvatar?sub=acceptchanges). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

### `Rewards?sub=camera`

Copied from the player editor (EditAvatar?sub=camera). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

- Arguments:
  - `cid`: number of the view

### `Rewards?sub=clearchanges`

Copied from the player editor (EditAvatar?sub=clearchanges). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

- Arguments:
  - `cat`: RWVENUES, RWTOPS, RWBOTTOMS, RWSHOES, RWPLAYERS or RWSKILLS

### `Rewards?sub=destroy`

Copied from the player editor (EditAvatar?sub=destroy). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

### `Rewards?sub=done`

Copied from the player editor (EditAvatar?sub=done). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

### `Rewards?sub=edit`

Copied from the player editor (EditAvatar?sub=edit). The program's Rewards has no such command: it does nothing. Confirmed in the running game.

- Arguments:
  - `cat`: RWVENUES, RWTOPS, RWBOTTOMS, RWSHOES, RWPLAYERS or RWSKILLS
  - `aid`: number of the asset

### `Rewards?sub=getrating`

The rating a player with these abilities would have. Confirmed in the running game.

- Arguments:
  - `playerid`: sent by the script, not used
  - `playerspeed`: speed
  - `playershot`: shooting
  - `playertricks`: tricks
  - `playerdefence`: defence
  - `playerpower`: power
- Answer:
  - `rating`: the rating

### `Rewards?sub=haschanged`

Whether skill bills were spent since startbackup. Confirmed in the running game.

- Answer:
  - `haschanged`: 1 or 0

### `Rewards?sub=init`

What can be bought in one part of the shop. Confirmed in the running game.

- Arguments:
  - `cat`: RWVENUES, RWTOPS, RWBOTTOMS, RWSHOES, RWPLAYERS or RWSKILLS
- Answer:
  - `total`: how many
  - `cur`: row of the one worn
  - `aid_N`: number of the asset
  - `colour_N`: its colour as red, green, blue in one number, -1 for none
  - `lock_N`: 1 locked
  - `thumbset`: file of the pictures
  - `thumbprefix`: start of their names
  - `cost_N`: price in skill bills
  - `name_N`: name, empty for clothes

### `Rewards?sub=reverttobackup`

Goes back to what startbackup remembered. Confirmed in the running game.

### `Rewards?sub=setsingleplayerskills`

Sets a player's abilities. Confirmed in the running game.

- Arguments:
  - `playerid`: number of the player
  - `playerspeed`: speed
  - `playershot`: shooting
  - `playertricks`: tricks
  - `playerdefence`: defence
  - `playerpower`: power

### `Rewards?sub=singleplayerskills`

A player's abilities as whole numbers. Confirmed in the running game.

- Arguments:
  - `playerid`: number of the player
- Answer:
  - `playerspeed`: speed
  - `playershot`: shooting
  - `playertricks`: tricks
  - `playerdefence`: defence
  - `playerpower`: power
  - `isgoalie`: 1 for a goalkeeper

### `Rewards?sub=skillbills`

The skill bills of the player. Confirmed in the running game.

- Answer:
  - `skillbills`: how many

### `Rewards?sub=spendskillbills`

Takes skill bills away. Confirmed in the running game.

- Arguments:
  - `amount`: how many

### `Rewards?sub=startbackup`

Remembers skill bills, unlocked things and abilities, to go back to. Confirmed in the running game.

### `Rewards?sub=stopbackup`

Drops what startbackup remembered, and keeps the purchases. Confirmed in the running game.

### `Rewards?sub=unlockitem`

Unlocks something. It does not take the price: send spendskillbills as well. Confirmed in the running game.

- Arguments:
  - `cat`: RWVENUES, RWTOPS, RWBOTTOMS, RWSHOES, RWPLAYERS or RWSKILLS
  - `aid`: number of the asset

## rts

### `rts?sub=addTeammate`

Takes a player into the squad, up to 6 field players. Does nothing before there is a team (see getUserFullRoster). Confirmed in the running game.

- Arguments:
  - `playerID`: number of the player

### `rts?sub=clearActiveLevel`

Leaves the part of the street world. Confirmed in the running game.

### `rts?sub=clearActiveWorld`

Leaves the career. Confirmed in the running game.

### `rts?sub=createWorld`

Starts a new career with the player being edited. Confirmed in the running game.

### `rts?sub=deleteWorld`

Deletes a career. Confirmed in the running game.

- Arguments:
  - `worldIndex`: place, 0 to 3

### `rts?sub=forfietRival`

Refuses a rival, and takes the cost away. The name is spelled like this in the game.

### `rts?sub=getActiveController`

Which pad plays the career. Confirmed in the running game.

- Answer:
  - `controllerID`: the pad

### `rts?sub=getActiveLevel`

The part of the street world the player is in. Confirmed in the running game.

- Answer:
  - `rtsLevel`: 0 Gun for Hire, 1 Team Captain, 2 Underground, 3 International

### `rts?sub=getCaptainID`

The player's own footballer. Confirmed in the running game.

- Answer:
  - `playerID`: number of the player

### `rts?sub=getCaptainRating`

The rating of the player's own footballer. Confirmed in the running game.

- Answer:
  - `captainRating`: rating

### `rts?sub=getCpuRoster`

The four opponents of the chosen match. Confirmed in the running game.

- Answer:
  - `playerID0`: a player
  - `playerID1`: a player
  - `playerID2`: a player
  - `playerID3`: a player

### `rts?sub=getCurEventCPUTeamLogoID`

Badge of the opponent in the chosen match. Confirmed in the running game.

- Answer:
  - `teamLogoID`: badge

### `rts?sub=getCurEventUserTeamLogoID`

Badge of the player's team in the chosen match. Confirmed in the running game.

- Answer:
  - `teamLogoID`: badge

### `rts?sub=getHomePitchIndex`

The home pitch of the team. Confirmed in the running game.

- Answer:
  - `pitchIndex`: place among the created pitches, -1 for none

### `rts?sub=getInternationalGames`

The matches of International (series 9999). Answers nothing before setActiveLevel and onEnterLevelHub. Confirmed in the running game.

- Answer:
  - `eventCount`: how many
  - `eventIDN`: number of the match
  - `eventTypeN`: prize: 0 money, 1 a player, 2 a trick, 3 a rival
  - `eventNameN`: name
  - `eventDescN`: description
  - `recruitPIDN`: the player to win, for prize 1
  - `eventLockedN`: 1 locked
  - `eventWonN`: 1 won

### `rts?sub=getLastEventPlayed`

The match selected last, played or not, to select it again. Confirmed in the running game.

- Answer:
  - `eventID`: number of the match
  - `seriesID`: number of the series

### `rts?sub=getLevelsCompleteStatus`

Which parts of the street world are done. Confirmed in the running game.

- Answer:
  - `g4hAllSeriesWon`: Gun for Hire won
  - `g4hAllSeriesRuled`: Gun for Hire ruled
  - `teamCaptainAllSeriesWon`: Team Captain won
  - `teamCaptainAllSeriesRuled`: Team Captain ruled
  - `undergroundComplete`: Underground done
  - `internationalComplete`: International done

### `rts?sub=getLevelsLockedStatus`

Which parts of the street world are locked. Confirmed in the running game.

- Answer:
  - `rtsLevelN`: 1 if part N is locked; the parts are numbered as for setActiveLevel

### `rts?sub=getMatchCost`

What it costs to refuse the match. Only 0 was seen in the running game.

- Answer:
  - `cost`: skill bills

### `rts?sub=getMsgDetails`

The message to show. After the answer (respondMsg) it is kind 0 with empty texts. Confirmed in the running game.

- Answer:
  - `msgType`: kind of message, from 0: Welcome, UnlockedLevel, Gun4HireWon, Gun4HireRuled, TeamCaptainWon, TeamCaptainRuled, UndergroundComplete, InternationalComplete, RTSComplete, Rival and some more
  - `msgTitle`: title
  - `msgBody`: text
  - `msgOption0`: first choice
  - `msgOption1`: second choice
  - `msgThumbID0`: first picture
  - `msgThumbID1`: second picture

### `rts?sub=getNationalTeam`

The country the player has chosen for International. Confirmed in the running game.

- Answer:
  - `teamID`: number of the team, -1 for none

### `rts?sub=getNationalTeamRoster`

The players of that country, with the player's own footballer. Confirmed in the running game.

- Answer:
  - `userFullRosterSize`: how many
  - `playerIDN`: the players

### `rts?sub=getProgress`

The page of career totals. Confirmed in the running game.

- Answer:
  - `itemCount`: 13
  - `itemNameN`: the row as a text key
  - `itemValueN`: its value
  - `percentCompleted`: how much of the game is done

### `rts?sub=getRewards`

What the last match brought. Confirmed in the running game.

- Answer:
  - `eventWon`: 1 if the match was won
  - `skillBills`: bonus
  - `playerID`: player won, -1 for none
  - `trickRow`: row of the trick book won, -1 for none
  - `seriesWon`: series won, -1 for none
  - `seriesRuled`: series ruled, -1 for none
  - `shirtID`: shirt won, -1 for none

### `rts?sub=getSeries`

The series of this part. Answers nothing before setActiveLevel and onEnterLevelHub. Confirmed in the running game.

- Answer:
  - `seriesCount`: how many
  - `seriesIDN`: number
  - `seriesNameN`: name
  - `seriesDescN`: description
  - `seriesLockedN`: 1 locked
  - `seriesIsTourneyN`: 1 for a tournament
  - `seriesWonN`: 1 won
  - `seriesRuledN`: 1 ruled
  - `winBonusSBN`: skill bills for winning
  - `ruleBonusSBN`: skill bills for ruling

### `rts?sub=getSeriesGames`

The matches of a series. Answers nothing before setActiveLevel and onEnterLevelHub. Confirmed in the running game.

- Arguments:
  - `seriesID`: number of the series
- Answer:
  - `eventCount`: how many
  - `eventIDN`: number of the match
  - `eventTypeN`: prize: 0 money, 1 a player, 2 a trick, 3 a rival
  - `eventNameN`: name
  - `eventDescN`: description
  - `recruitPIDN`: the player to win, for prize 1
  - `eventLockedN`: 1 locked
  - `eventWonN`: 1 won

### `rts?sub=getSkillBills`

The skill bills of the player. Confirmed in the running game.

- Answer:
  - `skillBills`: how many

### `rts?sub=getSquadRating`

The rating of the squad. Needs a team (see getUserFullRoster). Confirmed in the running game.

- Answer:
  - `squadRating`: rating

### `rts?sub=getTeamLogoID`

Badge of the team. Confirmed in the running game.

- Answer:
  - `teamLogoID`: badge, -1 before there is one

### `rts?sub=getTeamName`

Name of the team. Confirmed in the running game.

- Answer:
  - `teamName`: name

### `rts?sub=getUndergroundGames`

The matches of Underground (series 36). Answers nothing before setActiveLevel and onEnterLevelHub. Confirmed in the running game.

- Answer:
  - `eventCount`: how many
  - `eventIDN`: number of the match
  - `eventTypeN`: prize: 0 money, 1 a player, 2 a trick, 3 a rival
  - `eventNameN`: name
  - `eventDescN`: description
  - `recruitPIDN`: the player to win, for prize 1
  - `eventLockedN`: 1 locked
  - `eventWonN`: 1 won

### `rts?sub=getUserFullRoster`

The players of the squad. The team counts only once it has a name, a badge, a goalkeeper and two more players; going to Team Captain (setActiveLevel) fills in a team where there is none. Confirmed in the running game.

- Answer:
  - `userFullRosterSize`: how many
  - `playerIDN`: the players

### `rts?sub=getUserSide`

The player's side in the chosen match. Confirmed in the running game.

- Answer:
  - `userSide`: 0 home, 1 away

### `rts?sub=getWorldList`

The four saved careers. Confirmed in the running game.

- Answer:
  - `worldN`: name of the team; missing for an empty place

### `rts?sub=onEnterLevelHub`

Tells the career that the list of events is on screen. The lists of series and matches answer only after it. Known from the screens only. Confirmed in the running game.

### `rts?sub=onEnterMainHub`

Tells the career that the street world is on screen, so that it can prepare its messages; read from its name and place only. Known from the screens only. Confirmed in the running game.

### `rts?sub=replaceTeammate`

Takes a player into the squad in the place of another. Does nothing before there is a team (see getUserFullRoster). Confirmed in the running game.

- Arguments:
  - `newPID`: the player who comes
  - `oldPID`: the player who goes

### `rts?sub=respondMsg`

Answers the message. Confirmed in the running game.

- Arguments:
  - `msgResponse`: number of the choice, 0 or 1

### `rts?sub=runSelectedEvent`

Prepares the chosen match with these teammates. NavTo then starts it. Confirmed in the running game.

- Arguments:
  - `teammate1PID`: number of a player
  - `teammate2PID`: number of a player

### `rts?sub=selectEvent`

Chooses a match. Confirmed in the running game.

- Arguments:
  - `eventID`: number of the match

### `rts?sub=setActiveController`

Which pad plays the career. Confirmed in the running game.

- Arguments:
  - `controllerID`: the pad, as CommonComponents' GetControllerID gives it

### `rts?sub=setActiveLevel`

Goes to a part of the street world. Team Captain fills in a team where there is none. Confirmed in the running game.

- Arguments:
  - `rtsLevel`: 0 Gun for Hire, 1 Team Captain, 2 Underground, 3 International

### `rts?sub=setActiveWorld`

Chooses the career to play. Confirmed in the running game.

- Arguments:
  - `worldIndex`: place, 0 to 3

### `rts?sub=setHomePitchIndex`

Chooses the home pitch of the team. Confirmed in the running game.

- Arguments:
  - `pitchIndex`: place among the created pitches

### `rts?sub=setNationalTeam`

Chooses the country for International. Confirmed in the running game.

- Arguments:
  - `teamID`: number of the team

### `rts?sub=setTeamLogoID`

Chooses the badge of the team. Confirmed in the running game.

- Arguments:
  - `teamLogoID`: badge

### `rts?sub=setTeamName`

Names the team. Confirmed in the running game.

- Arguments:
  - `teamName`: name

### `rts?sub=setupIntroGame`

Prepares the first match of a career. Confirmed in the running game.

## rules

### `rules?sub=getgametype`

What kind of match is set or being played. Confirmed in the running game.

- Answer:
  - `gametype`: 0 Play Now, 1 friendly, 2 the introduction of Rule the Street, 3 a match of Rule the Street, 4 the juggling game

### `rules?sub=getrules`

The rules and difficulty that are set. Confirmed in the running game.

- Answer:
  - `difficulty`: 0 easy, 1 medium, 2 hard, 3 super hard
  - `endgame`: how the match ends: 0 time, 1 goals, 2 gamebreaker points, 3 trick points, 4 goal difference, 5 back to basics, 6 panna
  - `goalstowin`: the target of that mode; the rules screen offers 4 to 10 (goals), 4 to 10 (gamebreaker points), 10000 to 1000000 (trick points), 2 to 5 (difference), 1 to 10 (back to basics), 4 to 10 (panna)
  - `matchtimesecs`: length of the match in seconds; the rules screen offers 240, 360, 480, 600 and 720
  - `headstarthome`: goals the home side starts with
  - `headstartaway`: the same for the away side; the rules screen gives a head start to one side only
  - `gameball`: the ball, 1 to 13
  - `numballs`: how many balls there are (13)

### `rules?sub=setrules`

Sets the rules and the difficulty. Only a friendly keeps the rules: Play Now puts its own in their place when it starts (first to five goals, no head start). Confirmed in the running game.

- Arguments:
  - `difficulty`: 0 easy, 1 medium, 2 hard, 3 super hard
  - `endgame`: how the match ends: 0 time, 1 goals, 2 gamebreaker points, 3 trick points, 4 goal difference, 5 back to basics, 6 panna
  - `goalstowin`: the target of that mode; the rules screen offers 4 to 10 (goals), 4 to 10 (gamebreaker points), 10000 to 1000000 (trick points), 2 to 5 (difference), 1 to 10 (back to basics), 4 to 10 (panna)
  - `matchtimesecs`: length of the match in seconds; the rules screen offers 240, 360, 480, 600 and 720
  - `headstarthome`: goals the home side starts with
  - `headstartaway`: the same for the away side; the rules screen gives a head start to one side only
  - `gameball`: the ball, 1 to 13

## SetLang

### `SetLang?sub=get`

The language. Confirmed in the running game.

- Answer:
  - `language`: 0 English, 1 French, 2 German, 3 Spanish, 4 Italian, 5 Dutch, 6 Mexican Spanish; the program also knows 7, Japanese

### `SetLang?sub=set`

Sets the language. Confirmed in the running game.

- Arguments:
  - `language`: as for get

## stadium

### `stadium?sub=details`

What a pitch is called. Confirmed in the running game.

- Arguments:
  - `venueid`: number of the pitch
- Answer:
  - `city`: its city, or the name of a created pitch
  - `country`: its country
  - `logoID`: picture of the country
  - `venueBio`: its description as a text key; noBio for a created pitch

### `stadium?sub=getcount`

How many pitches there are. Confirmed in the running game.

- Answer:
  - `count`: how many

### `stadium?sub=init`

Gives a clip of the screen the pictures of the pitches. Confirmed in the running game.

- Arguments:
  - `name`: path of the clip
  - `count`: how many pictures
  - `venueindexN`: read by the program for each picture; the screen does not send it

### `stadium?sub=randomvenue`

Chooses any pitch that is not locked. Confirmed in the running game.

### `stadium?sub=setvenuebyid`

Chooses the pitch. Confirmed in the running game.

- Arguments:
  - `venueid`: a number from venuelist

### `stadium?sub=venuelist`

All pitches. Confirmed in the running game.

- Answer:
  - `count`: how many
  - `venueidN`: number of the pitch; 999 and above are created pitches
  - `venuestateN`: 1 locked, 0 can be chosen
  - `cur`: row of the chosen pitch

## tb

### `tb?sub=buyRow`

Unlocks a row of the trick book. Confirmed in the running game.

- Arguments:
  - `trickRow`: row of the trick book, from 0

### `tb?sub=getAllRowTrickNames`

The names of the tricks of a row. Confirmed in the running game.

- Arguments:
  - `trickRow`: row of the trick book, from 0
- Answer:
  - `trickCount`: how many
  - `trickNameN`: the names

### `tb?sub=getBeatMoves`

One row of the trick book. Confirmed in the running game.

- Arguments:
  - `trickRow`: row of the trick book, from 0
- Answer:
  - `trickRowLocked`: 1 locked
  - `trickRowCost`: price in skill bills
  - `trickIDN`: trick in situation N, -1 if there is none
  - `trickNameN`: name
  - `trickPointsN`: points

### `tb?sub=getJuggleMoves`

The juggling tricks. Confirmed in the running game.

- Answer:
  - `trickCount`: 22
  - `trickNameN`: names
  - `trickPointsN`: points

### `tb?sub=getNumUnlockedRows`

How many rows of the trick book are unlocked. Confirmed in the running game.

- Answer:
  - `numUnlockedRows`: how many

### `tb?sub=getTrickInfo`

One trick. Confirmed in the running game.

- Arguments:
  - `trickContext`: the situation, 0 to 9: running, shielding, wall, shielding at a wall, juggling with foot, knee and head, shielding with foot, knee and head
  - `trickRow`: row of the trick book, from 0
- Answer:
  - `trickID`: number of the trick, -1 if there is none
  - `trickName`: name
  - `trickPoints`: points

### `tb?sub=makeBackup`

Remembers the trick book, to go back to. Confirmed in the running game.

### `tb?sub=revertToBackup`

Goes back to what makeBackup remembered. Confirmed in the running game.

### `tb?sub=setJuggleTrickName`

Gives a juggling trick a name of the player's own. Confirmed in the running game.

- Arguments:
  - `trickID`: row of the trick, 0 to 21
  - `trickName`: name

### `tb?sub=setTrickName`

Gives a trick a name of the player's own. Confirmed in the running game.

- Arguments:
  - `trickContext`: the situation, 0 to 9: running, shielding, wall, shielding at a wall, juggling with foot, knee and head, shielding with foot, knee and head
  - `trickRow`: row of the trick book, from 0
  - `trickName`: name

## teaminfo

### `teaminfo?sub=allnationalteams`

The game's own teams with their names. Confirmed in the running game.

- Arguments:
  - `countriesOnly`: 1 leaves out teams that are not countries
- Answer:
  - `count`: how many
  - `teamidN`: the teams
  - `teamnameN`: their names

### `teaminfo?sub=details`

The ratings of the team of a side. It also writes the team's name straight into the screen, in interactive.r0_teamname and r1_teamname. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
  - `userteam`: sent by the script, ignored by the program
- Answer:
  - `offense`: attack rating
  - `defense`: defence rating
  - `overall`: overall rating

### `teaminfo?sub=getteam`

The team of a side. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
- Answer:
  - `teamid`: number of the team
  - `logoid`: number of its badge

### `teaminfo?sub=getteamids`

The teams that can be chosen now: the game's own, then complete created teams, then complete teams of Rule the Street. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
- Answer:
  - `count`: how many
  - `numuserteams`: how many of them are the player's own
  - `teamidN`: the teams

### `teaminfo?sub=rtslogoid`

The badge of a team of Rule the Street.

- Arguments:
  - `teamid`: 1200 to 1203
- Answer:
  - `logoid`: number of the badge

### `teaminfo?sub=setteam`

Chooses the team of a side, and fills in its default four players. Send it before playerinfo?sub=setlineup. Confirmed in the running game.

- Arguments:
  - `side`: 0 home, 1 away
  - `teamid`: a number from getteamids: under 500 the game's own teams, 500 to 509 created teams, 1200 to 1203 teams of Rule the Street

## thumb

### `thumb?sub=init`

Starts a thumbnail clip. Confirmed in the running game.

- Arguments:
  - `name`: path of the clip with slashes, such as /interactive/homeflag/flag
  - `index`: number of the first picture; -1 does nothing

### `thumb?sub=reinit`

Gives a thumbnail clip another file of pictures. Confirmed in the running game.

- Arguments:
  - `name`: path of the clip with slashes, such as /interactive/homeflag/flag
  - `_file`: file the pictures are in, such as portl
  - `_shape`: start of the pictures' names, such as playerl
  - `_num`: how many
  - `_startidx`: number of the first; read by the program, not sent

### `thumb?sub=setteamthumb`

Shows the badge of a side in a thumbnail clip. Confirmed in the running game.

- Arguments:
  - `name`: path of the clip with slashes, such as /interactive/homeflag/flag
  - `side`: home or away

### `thumb?sub=setthumb`

Shows another picture in a thumbnail clip. Confirmed in the running game.

- Arguments:
  - `name`: path of the clip with slashes, such as /interactive/homeflag/flag
  - `index`: number of the picture: a player, a team or an asset, depending on the clip's file
  - `side`: sent by some screens, not used

## visualoptions

### `visualoptions?sub=getoptions`

Reads the picture settings. Confirmed in the running game.

- Arguments:
  - `option`: 0 widescreen, 2 progressive scan, 3 the 60 Hz mode, 4 all; 1 is a setting whose meaning is unknown
- Answer:
  - `value`: the setting, 1 on and 0 off
  - `valueN`: with option 4, each of the four; the name was read from the code only

### `visualoptions?sub=getprompt`

Which question the display screen asks at the start. Confirmed in the running game.

- Answer:
  - `prompttype`: 3 PAL or NTSC, 2 progressive scan

### `visualoptions?sub=setoptions`

Changes a picture setting. Widescreen also loads the background again; the others change the television mode. Confirmed in the running game.

- Arguments:
  - `option`: as for getoptions
  - `value`: 1 on, 0 off; for option 3, 1 is NTSC (60 Hz) and 0 PAL (50 Hz)

## Commands no screen sends

The program answers these as well, so a screen of your own can use them. In brackets: arguments; answer.

- `CreateTeam?sub=Cancel`: unknown
- `CreateTeam?sub=GetActiveTeamMember`: a player to remember (playerID)
- `CreateTeam?sub=GetNationalTeamInfo`: the name of a team (teamID; teamName)
- `CreateTeam?sub=SetActiveTeamMember`: a player to remember (playerID)
- `CreateTeam?sub=SetTeamLogoID`: badge of the chosen team (logoID)
- `EditAvatar?sub=hasplayerchanged`: whether the player was changed (changed)
- `EditAvatar?sub=setplayerid`: nothing
- `NavTo?sub=newContext`: the same as initFIFAST
- `NavTo?sub=serUserPostgameScreen`: where the menus start after a match (userPostgameScreen: 1 the shop, 2 the squad)
- `PlayVideo`: nothing
- `controller?sub=getcntlstate`: how many pads were pulled out (numunplugged)
- `controller?sub=numteamcontrollers`: how many pads play (count)
- `controller?sub=resetactive`: unknown
- `createplayer?sub=getPlayerPosition`: position of the chosen player (playerPosition)
- `eatrax?sub=getplaylistsize`: places in the playlist (value: 25)
- `eatrax?sub=getplaytype`: how songs follow each other (playtype)
- `eatrax?sub=getradioalbums`: the songs of a station (radioid; count)
- `eatrax?sub=getradiotrax`: nothing
- `eatrax?sub=getradiotraxid`: the songs of a station (radioid; count)
- `eatrax?sub=getradiotraxs`: the songs of a station (radioid; count)
- `eatrax?sub=getsongbyslot`: a song of the playlist (songindex; song)
- `eatrax?sub=removetrax`: takes a song out of the playlist (songindex)
- `eatrax?sub=screenstate`: tells the music player that a screen is left (exit)
- `eatrax?sub=setcustomtrax`: adds a song to the playlist (songindex)
- `eatrax?sub=setplaytype`: how songs follow each other (playtype)
- `gamestats?sub=finalscore`: teams and score (teamname_0, teamname_1, score_0 home, score_1 away)
- `gamestats?sub=venueinfo_uc`: venueinfo in capitals
- `mc?cmd=delete`: nothing but a line in the log
- `options?sub=getoption`: an older way to list options
- `options?sub=init`: an older way to list options
- `options?sub=setindex`: an older way to list options
- `pause?gameControl=controllerstate`: state of the pads (controller, state)
- `pause?gameControl=replay`: shows the replay
- `pause?gameControl=restart`: nothing but a line in the log
- `pause?gameControl=return`: nothing but a line in the log
- `playerinfo?sub=details`: all about one player
- `playerinfo?sub=getcount`: how many players a side has (side; count)
- `playerinfo?sub=getinfo`: all about one player
- `playerinfo?sub=init`: gives a clip the pictures of a side (name, side)
- `playerinfo?sub=namepos`: a player's position (player, side)
- `playerinfo?sub=nationalteam`: the players of a team (teamid; playercount, goaliecount)
- `playerinfo?sub=playerfirstname`: a player's first name (player)
- `playerinfo?sub=ratings`: the ratings of a side (side; count)
- `playerinfo?sub=skills`: the ratings of a side (side; count)
- `rts?sub=getNumSeriesWon`: how many series were won (rtsLevel; numSeriesWon)
- `rts?sub=isTourneySeries`: whether a series is a tournament (seriesID; seriesIsTourney)
- `rts?sub=suspendMessenger`: holds messages back
- `stadium?sub=getvenue`: the chosen pitch as a row (venueindex)
- `stadium?sub=getvenuesbycountry`: the countries with pitches (numCountries)
- `stadium?sub=setvenue`: chooses a pitch by its row (venueindex)
- `tb?sub=getRowCost`: price of a row (trickRow; trickRowCost)
- `tb?sub=isRowLocked`: whether a row is locked (trickRow; trickRowLocked)
- `tb?sub=restoreTrickName`: gives a trick its own name back (trickContext, trickRow)
- `teaminfo?sub=getcount`: how many teams (count)
- `teaminfo?sub=init`: gives a clip the pictures of a side (name, side)
- `teaminfo?sub=teamnames`: nothing

## Screens

What every screen, part and background is for. In the navigation table `f_GAME_i_0100` is called `f_GAME_0100`.

| Name | What it is for |
| --- | --- |
| `ArrBLeft` | Picture of an arrow, used in button hints. |
| `ArrBRight` | Picture of an arrow, used in button hints. |
| `ArrDown` | Picture of an arrow, used in button hints. |
| `ArrLeft` | Picture of an arrow, used in button hints. |
| `ArrRight` | Picture of an arrow, used in button hints. |
| `ArrTLeft` | Picture of an arrow, used in button hints. |
| `ArrTRight` | Picture of an arrow, used in button hints. |
| `ArrUp` | Picture of an arrow, used in button hints. |
| `CommonComponents` | The frame around every screen: it loads screens and backgrounds, passes on the buttons, and holds the title, the button hints, pop-ups and the shared clips. |
| `checkbox` | Shared part: a box to tick. |
| `custom_item` | Shared part: a list row whose look the screen decides. |
| `f_BOOT_i_0100` | Works with the memory card: checks, loads and saves, at the start and before and after screens that change something. |
| `f_BOOT_i_0200` | Choice of language. |
| `f_BOOT_i_0300` | Choice of how to save: off, ask or automatic. |
| `f_BOOT_i_0400` | The EA Sports BIG logo at the start. |
| `f_BOOT_i_0500` | The legal notice at the start. |
| `f_BOOT_i_0600` | Asks at the start for PAL or NTSC, and for progressive scan. |
| `f_BOOT_i_0800` | The introduction video. |
| `f_BOOT_i_0900` | The start screen, waiting for a button; also turns vibration on or off. |
| `f_CPITCH_i_0100` | Choice of a created pitch to edit, or a new one: name and country. |
| `f_CPITCH_i_0300` | The pitch editor. |
| `f_CPITCH_i_TRANSITIONIN` | Passes on to the pitch editor and frees memory for it. |
| `f_CPITCH_i_TRANSITIONOUT` | Passes on from the pitch editor and loads the player figure again. |
| `f_CP_i_0050` | Choice of a created player to edit, or a new one: name, number and position. |
| `f_CP_i_0100` | The player editor: body, head, hair, clothes and tattoos. |
| `f_GAME_i_0100` | Pick sides: which pad plays for which team. |
| `f_GAME_i_0200` | Choice of the four players who start. |
| `f_GAME_i_0300` | Choice of the pitch. |
| `f_GAME_i_0400` | Choice of the two teams. |
| `f_GAME_i_0500` | Rules of a friendly: how it ends, target, time, head start, ball and difficulty. |
| `f_INGAME_b_default` | Background of the screens during and after a match. |
| `f_INGAME_b_default_01` | Background of the screens during and after a match. |
| `f_INGAME_b_default_02` | Background of the screens during and after a match. |
| `f_INGAME_i_0100` | Stands behind the match display while the ball is in play and opens the pause menu. |
| `f_INGAME_i_0200` | The pause menu. |
| `f_INGAME_i_0300` | Asks whether to start the match again, with the same or swapped sides. |
| `f_INGAME_i_0400` | Statistics of the match, from the pause menu and after the match. |
| `f_INGAME_i_0500` | Pause: menu of the options. |
| `f_INGAME_i_0600` | Asks whether to give up the match. |
| `f_INGAME_i_0700` | Pause: options of the match display. |
| `f_INGAME_i_1000` | End of the match: who won, how, and how long it took. |
| `f_INGAME_i_1200` | After a match: play again or leave. |
| `f_INGAME_i_1400` | Before a match: the name of the place. |
| `f_INGAME_i_1500` | Pause: the buttons of the pad and vibration. |
| `f_INGAME_i_1600` | Pause: pick sides. |
| `f_INGAME_i_1800` | Pick sides with a choice of profile. The profile commands it sends do not exist in the program, so it looks unused. |
| `f_INGAME_i_AudioOptions` | Pause: volumes and radio station. |
| `f_INGAME_i_GameOptions` | Pause: camera and replays. |
| `f_INGAME_i_JuggleIntro` | Juggling game: how to play. |
| `f_INGAME_i_JuggleLeaders` | Juggling game: table of the best games. |
| `f_INGAME_i_JuggleScores` | Juggling game: table of the players. |
| `f_INGAME_i_JuggleStats` | Juggling game: result of a turn. |
| `f_INGAME_i_SeriesRuled` | After a match of Rule the Street: a series was ruled. |
| `f_INGAME_i_SeriesWon` | After a match of Rule the Street: a series was won. |
| `f_INGAME_i_SkillBills` | After a match: skill bills earned. |
| `f_INGAME_i_Trickbook` | Pause: the trick book. |
| `f_INGAME_i_TricksWon` | After a match of Rule the Street: a row of tricks was won. |
| `f_LOADING_i_0001` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0002` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0003` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0004` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0005` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one has text in a picture for each language. |
| `f_LOADING_i_0006` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one does not set the loading text. |
| `f_LOADING_i_0007` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one does not set the loading text. |
| `f_LOADING_i_0008` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one has text in a picture for each language. |
| `f_LOADING_i_0009` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one has text in a picture for each language. |
| `f_LOADING_i_0010` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0011` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one has text in a picture for each language. |
| `f_LOADING_i_0012` | Loading screen; the game picks one of 47 at random. They differ in their pictures, and this one has text in a picture for each language. |
| `f_LOADING_i_0013` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0014` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0015` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0016` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0017` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0018` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0019` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0020` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0021` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0022` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0023` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0024` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0025` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0026` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0027` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0028` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0029` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0030` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0031` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0032` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0033` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0034` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0035` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0036` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0037` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0038` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0039` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0040` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0041` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0042` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0043` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0044` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0045` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0046` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_LOADING_i_0047` | Loading screen; the game picks one of 47 at random. They differ in their pictures. |
| `f_MAIN_i_0100` | The main menu. |
| `f_MAIN_i_0125` | Menu of the game modes: Rule the Street, friendly and juggling game. |
| `f_MAIN_i_0150` | Menu of the creation zone: player, team, pitch and clothes. |
| `f_MAIN_i_0250` | Menu of what skill bills buy: rewards, trick book and abilities. |
| `f_MAIN_i_0300` | Menu of the options. |
| `f_MAIN_i_0350` | Menu of My FIFA Street 2: options, tutorials and extras. |
| `f_MAIN_i_0600` | Plays a tutorial video from the menu; which one was not worked out. |
| `f_MG_i_0100` | Sets up the juggling game: kind of game, names and footballers of the players. |
| `f_MG_i_JuggleLeaders` | Table of the best juggling games, from the menus. |
| `f_OPTIONS_i_0100` | Options of play: difficulty, replays and camera. |
| `f_OPTIONS_i_0200` | Options of sound and picture: volumes, audio mode and widescreen. |
| `f_OPTIONS_i_0300` | Menu of the extras: credits and advertising videos. |
| `f_OPTIONS_i_0400` | The custom playlist. |
| `f_OPTIONS_i_0500` | Shows the buttons of the pad and turns vibration on or off. |
| `f_OPTIONS_i_0600` | The credits. |
| `f_OPTIONS_i_0700` | Advertising video for MVP 06. |
| `f_OPTIONS_i_0800` | Advertising video for Arena Football. |
| `f_OPTIONS_i_0850` | The street video of the extras. |
| `f_OPTIONS_i_0900` | Menu of the sound options: settings, radio stations and EA Trax. |
| `f_OPTIONS_i_1000` | Choice of the radio station. |
| `f_OPTIONS_i_1100` | Menu to load the game or change how it saves. |
| `f_OPTIONS_i_1200` | Options of the match display, from the menus. |
| `f_RTS_i_CreateTeam` | Rule the Street: choice of the team's badge. |
| `f_RTS_i_EditPlayer` | Choice of the player of a team whose clothes to change, in Rule the Street and for created teams. |
| `f_RTS_i_EventSelect` | Rule the Street: choice of a match. |
| `f_RTS_i_HQ` | Rule the Street: headquarters, the menu of the career. |
| `f_RTS_i_Instr_CreatePitch` | Rule the Street: page that tells the player to make a home pitch. |
| `f_RTS_i_Instr_CreateTeam` | Rule the Street: page that tells the player to make a team, and asks for its name. |
| `f_RTS_i_Instr_Intro` | Rule the Street: page that explains the mode. |
| `f_RTS_i_Instr_StarGame` | Rule the Street: page before the first match, which starts it. |
| `f_RTS_i_MySquad` | Rule the Street: the squad and its abilities. |
| `f_RTS_i_PopUp` | Rule the Street: messages and challenges to answer. |
| `f_RTS_i_Progress` | Rule the Street: totals of the career. |
| `f_RTS_i_SelectWorld` | Rule the Street: choice of a saved career, or a new one. |
| `f_RTS_i_StreetWorld` | Rule the Street: choice of the part of the street world. |
| `f_RTS_i_Swap` | Rule the Street: takes a player who was won into the squad, or not. |
| `f_RTS_i_TeammateSelect` | Rule the Street: choice of teammates before a match. |
| `f_RW_i_0100` | The shop: pitches, clothes and players for skill bills. |
| `f_SK_i_0100` | Buys better abilities for players with skill bills. |
| `f_ST_i_0050` | Choice of a created team to edit, or a new one. |
| `f_ST_i_0100` | The team editor: badge and four players. |
| `f_TB_i_0100` | The trick book: look at tricks, buy and rename them. |
| `f_TT_i_0100` | Menu of the tutorial videos. |
| `f_TT_i_0200` | Tutorial video about the basics. |
| `f_TT_i_0300` | Tutorial video about advanced attacking. |
| `f_TT_i_0400` | Tutorial video about advanced defending. |
| `f_TT_i_0500` | Tutorial video about tricks. |
| `f_TT_i_0600` | Tutorial video about the gamebreaker. |
| `f_bg_RTS` | Background of Rule the Street. |
| `f_bg_RTS_w` | Background of Rule the Street, for widescreen. |
| `f_bg_bootdefault` | Background of the screens at the start. |
| `f_bg_bootdefault_w` | Background of the screens at the start, for widescreen. |
| `f_bg_creation` | Background of the creation screens. |
| `f_bg_creation_w` | Background of the creation screens, for widescreen. |
| `f_bg_default` | Background of most screens. |
| `f_bg_default_w` | Background of most screens, for widescreen. |
| `f_bg_juggling` | Background of the juggling game. |
| `f_bg_juggling_w` | Background of the juggling game, for widescreen. |
| `f_bg_legal` | Background of the legal notice. |
| `f_bg_legal_w` | Background of the legal notice, for widescreen. |
| `f_bg_loading` | Background of the loading screens. |
| `f_bg_loading_w` | Background of the loading screens, for widescreen. |
| `f_bg_main` | Background of the main menu. |
| `f_bg_main_w` | Background of the main menu, for widescreen. |
| `f_bg_myrules` | Background of the rules screen. |
| `f_bg_myrules_w` | Background of the rules screen, for widescreen. |
| `f_bg_options` | Background of the options. |
| `f_bg_options_w` | Background of the options, for widescreen. |
| `f_bg_press` | Background of the start screen. |
| `f_bg_press_w` | Background of the start screen, for widescreen. |
| `f_bg_tutorials` | Background of the tutorials. |
| `f_bg_tutorials_w` | Background of the tutorials, for widescreen. |
| `item_group` | Shared part: a group of items the focus moves through. |
| `item_roller` | Shared part: a list that turns in a circle. |
| `item_scroller` | Shared part: a list that scrolls. |
| `keyboard` | The keyboard on screen, for names. |
| `menu_item` | Shared part: a row of a menu. |
| `ps2_Circle` | Picture of the circle button, used in button hints. |
| `ps2_Cross` | Picture of the cross button, used in button hints. |
| `ps2_L1` | Picture of the L1 button, used in button hints. |
| `ps2_L2` | Picture of the L2 button, used in button hints. |
| `ps2_LStick` | Picture of the left stick, used in button hints. |
| `ps2_R1` | Picture of the R1 button, used in button hints. |
| `ps2_R2` | Picture of the R2 button, used in button hints. |
| `ps2_RStick` | Picture of the right stick, used in button hints. |
| `ps2_Square` | Picture of the square button, used in button hints. |
| `ps2_Start` | Picture of the start button, used in button hints. |
| `ps2_Triangle` | Picture of the triangle button, used in button hints. |
| `scrollbar` | Shared part: a scroll bar. |
