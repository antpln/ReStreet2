// What every menu of a mod runs on (tools/menu_content.py puts it in front of the screen's own data). One list with a cursor that
// scrolls, left and right on rows that have a value, the native sounds, and a way back that always leads somewhere.
//
// The data: modRows, objects with text() and maybe show(), value(), act(), turn(by); modSpots, how many rows are on the screen;
// modFields, functions that give the texts of modField0, modField1...; 
// modPictures, objects with clip, shown(), index(), the number of the team, player or stadium, and last, the number shown (-1 at first); modHome, where "back" leads when nothing else is left.

modColumns = 1;
modCursor = 0;
modTop = 0;
modShown = [];

// Rows from single ones and lists of them.
function modJoin(parts) {
  var rows = [];
  for (var i = 0; i < parts.length; i++) {
    if (parts[i].length == undefined) { rows[rows.length] = parts[i]; }
    else { for (var k = 0; k < parts[i].length; k++) { rows[rows.length] = parts[i][k]; } }
  }
  return rows;
}

// The words behind one of the game's text keys, so that they can stand inside a sentence.
function modWords(text) {
  if (text.substr(0, 2) != "~k") { return text; }
  stringvalue = "";
  command("options?sub=getstringbykstring&kstring=" + text.substr(1, text.length - 1), modHere);
  return stringvalue == "" ? text : stringvalue;
}

function modEach(things, make) {
  var rows = [];
  for (var i = 0; i < things.length; i++) { rows[i] = make(things[i][0], modWords(things[i][1])); }
  return rows;
}

// [number, name] of what the game has now; a pitch that is still locked is left out.
function modStadiums() {
  var things = [];
  count = 0;
  command("stadium?sub=venuelist", modHere);
  var n = Number(count);
  for (var i = 0; i < n && i < 200; i++) {
    if (modHere["venuestate" + i] == "0") {
      city = "";
      country = "";
      command("stadium?sub=details&venueid=" + modHere["venueid" + i], modHere);
      things[things.length] = [Number(modHere["venueid" + i]), city == "" ? country : city];
    }
  }
  return things;
}

function modPlayers(team) {
  var things = [];
  count = 0;
  command("playerinfo?sub=fulllineupCT&side=" + team, modHere);
  var n = Number(count);
  for (var i = 0; i < n && i < 200; i++) { things[i] = [Number(modHere["player" + i]), ""]; }
  for (var k = 0; k < things.length; k++) {
    playername = "";
    command("playerinfo?sub=playername&player=" + things[k][0], modHere);
    things[k][1] = playername;
  }
  return things;
}

// A match with these choices, in the order the game's own screens make them. It leaves the menus by the row of the navigation table the
// rules screen of a friendly uses, so the game does everything it does for one of its own.
function modMatch(m) {
  command("teaminfo?sub=setteam&side=0&teamid=" + m.home, modHere);
  command("teaminfo?sub=setteam&side=1&teamid=" + m.away, modHere);
  if (m.stadium == undefined) { command("stadium?sub=randomvenue", modHere); }
  else { command("stadium?sub=setvenuebyid&venueid=" + m.stadium, modHere); }
  if (m.homeplayers != undefined) { modLineup(0, m.homeplayers); }
  if (m.awayplayers != undefined) { modLineup(1, m.awayplayers); }
  for (var i = 0; i < 4; i++) {
    command("controller?sub=setfilter&controllerid=" + i + "&value=0", modHere);
    command("controller?sub=setcontrol&controllerid=" + (i + 1) + "&selectedside=" + m.pads[i], modHere);
  }
  command("rules?sub=setrules&difficulty=" + m.difficulty + "&headstarthome=" + m.starthome + "&headstartaway=" + m.startaway + "&endgame=" + m.end + "&matchtimesecs=" + m.seconds + "&goalstowin=" + m.target + "&gameball=" + m.ball, modHere);
  command("mod?sub=set&key=match.then&value=" + m.then, modHere);
  command("mod?sub=set&key=match.state&value=started", modHere);
  _parent.setSection = "GAME";
  _parent.setSubSection = "0500";
  _parent.setContext = "FRIENDLY";
  _parent.Click("next");
}

function modLineup(side, players) {
  command("playerinfo?sub=setlineup&side=" + side + "&count=4&player0=" + players[0] + "&player1=" + players[1] + "&player2=" + players[2] + "&player3=" + players[3], modHere);
}

// The place this screen is, for the way back. The stack is kept by the screen manager, which outlives the screens.
function modOpen(to, fresh, replace) {
  if (fresh || _parent.modStack == undefined) { _parent.modStack = []; _parent.modDepth = 0; }
  if (!replace && _parent.modDepth < 16) {
    _parent.modStack[_parent.modDepth] = {to: _parent.setSection + ":" + _parent.setSubSection + ":" + _parent.setBackground + ":" + _parent.setContext, row: modCursor, top: modTop};
    _parent.modDepth = _parent.modDepth + 1;
  }
  _parent.modBackTo = undefined;
  _parent.Click("go:" + to);
}

function modBack() {
  if (_parent.modDepth > 0) {
    _parent.modDepth = _parent.modDepth - 1;
    _parent.modBackTo = _parent.modStack[_parent.modDepth];
    _parent.Click("go:" + _parent.modBackTo.to);
  } else {
    _parent.Click("go:" + modHome);
  }
}

// After a way back the cursor is where it was.
function modReturn() {
  if (_parent.modBackTo != undefined) {
    modCursor = _parent.modBackTo.row;
    modTop = _parent.modBackTo.top;
    _parent.modBackTo = undefined;
  }
}

function modDraw() {
  modShown = [];
  var count = 0;
  for (var i = 0; i < modRows.length; i++) {
    if (modRows[i].show == undefined || modRows[i].show()) { modShown[count] = modRows[i]; count++; }
  }
  modCount = count;
  if (modCursor >= count) { modCursor = count > 0 ? count - 1 : 0; }
  // Resolve previews against the filtered list, including when a row just disappeared.
  modFocusItem = 0 - 1;
  modFocusName = "";
  if (count > 0) {
    var focus = modShown[modCursor];
    if (focus.item != undefined) {
      modFocusItem = focus.item;
      modFocusName = focus.item_name;
    } else if (modFields.length > 0) {
      modFocusName = modWords(focus.text());
    }
  }
  // Scroll by whole lines. A short last line still starts in the first column.
  var line = modCursor - modCursor % modColumns;
  var end = count + (modColumns - count % modColumns) % modColumns;
  if (line < modTop) { modTop = line; }
  if (line >= modTop + modSpots) { modTop = line - modSpots + modColumns; }
  if (modTop + modSpots > end) { modTop = end > modSpots ? end - modSpots : 0; }
  for (var k = 0; k < modSpots; k++) {
    var clip = modHere["r_" + k];
    var row = modShown[modTop + k];
    if (modTop + k < count) {
      clip._visible = true;
      clip.cp_label = row.text();
      if (modTop + k == modCursor) { clip.gotoAndPlay("over"); } else { clip.gotoAndStop("up"); }
      clip.topText.text = clip.cp_label;  // a clip already on its "up" frame does not run that frame's script again
      modHere["modValue" + k] = row.value == undefined ? "" : row.value();
    } else {
      clip._visible = false;
      modHere["modValue" + k] = "";
    }
  }
  for (var f = 0; f < modFields.length; f++) { modHere["modField" + f] = modFields[f](); }
  modDrawPictures();
}

// The game loads a picture when it is asked for another one, so only a changed number is sent.
function modDrawPicture(picture) {
  var index = picture.index();
  var shown = picture.shown() && index >= 0 ? true : false;
  modHere[picture.clip]._visible = shown;
  if (shown && index != picture.last) {
    picture.last = index;
    command("thumb?sub=setthumb&index=" + index + "&name=/interactive/" + picture.clip + "/image", modHere);
  }
}

// As the game's screens do: no picture is chosen before the game has made the clips of all of them.
modPicturesMade = 0;
function OnCreateComponent(type, name) {
  if (type == "ThumbNail") {
    modPicturesMade++;
    if (modPicturesMade == modPictures.length) { modDrawPictures(); }
  }
}

function modDrawPictures() {
  if (modCount == undefined || modPicturesMade < modPictures.length) { return; }
  for (var n = 0; n < modPictures.length; n++) { modDrawPicture(modPictures[n]); }
}

function modMove(by, across) {
  if (modCount < 2) { return; }
  var column = modCursor % modColumns;
  var first = modCursor - column;
  var next = modCursor + by * modColumns;
  if (across) {
    var last = first + modColumns - 1;
    if (last >= modCount) { last = modCount - 1; }
    next = modCursor + by;
    if (next < first) { next = last; }
    if (next > last) { next = first; }
  } else {
    if (next < 0) { next = modCount - 1 - (modCount - 1 - column) % modColumns; }
    if (next >= modCount) { next = column; }
  }
  if (next == modCursor) { return; }
  modCursor = next;
  modSound("kCMN_MENU_FOCUS");
  modDraw();
}

function modPress(button) {
  if (button == "up") { modMove(-1, false); }
  if (button == "down") { modMove(1, false); }
  if (button == "left" || button == "right") {
    if (modColumns > 1) { modMove(button == "left" ? -1 : 1, true); return; }
    if (modCount > 0 && modShown[modCursor].turn != undefined) {
      modShown[modCursor].turn(button == "left" ? -1 : 1);
      modSound("kCMN_MENU_FOCUS");
      modDraw();
    }
  }
}

function modTrigger(button) {
  if (button == "next" && modCount > 0) {
    if (modShown[modCursor].act != undefined) {
      modSound("kCMN_MENU_SELECT");
      modShown[modCursor].act();
      modDraw();
    }
  }
  if (button == "prev") {
    modSound("kCMN_BACK_LEAVE_SCREEN");
    modBack();
  }
}
