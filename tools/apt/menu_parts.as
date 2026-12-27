// What every menu of a mod runs on (tools/menu_content.py puts it in front of the screen's own data). One list with a cursor that
// scrolls, left and right on rows that have a value, the native sounds, and a way back that always leads somewhere.
//
// The data: modRows, objects with text() and maybe show(), value(), act(), turn(by); modSpots, how many rows are on the screen;
// modFields, functions that give the texts of modField0, modField1...; 
// modBars, objects with clip, shown(), value() and max(); modTabs, the tabs: objects with text() and rows(); modFieldRooms, the [width, size, lines, y] of each field;
// modImages, objects with clip and shown(), for those of the mod's own pictures that come and go;
// modPictures, objects with clip, shown(), index(), the number of the team, player or stadium, and last, the number shown (-1 at first); modHome, where "back" leads when nothing else is left.

modCursor = 0;
modTop = 0;
modShown = [];
modColumns = 1;  // above 1, a grid: left and right move too
modLabelRoom = 294;  // the widest a row's words can be, and where a value ends, from the row's left
modValueRoom = 267;
modRowSize = 25;
modRowsY = undefined;  // the y of each value's text; without it a smaller one stays at the top of its line
modFieldRooms = [];
modBars = [];
modImages = [];
modTabs = [];
modTab = 0;
modSizes = [];
modLinesOf = [];
modLinesShown = [];
modWatched = 0;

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
  // always: a match before it may have left one
  command("mod?sub=set&key=match.goal_hook&value=" + (m.goalHook == undefined ? "" : m.goalHook), modHere);
  command("mod?sub=set&key=match.decide&value=" + m.decide, modHere);
  command("mod?sub=set&key=match.rule_winner&value=", modHere);
  command("mod?sub=set&key=match.then&value=" + m.then, modHere);
  command("mod?sub=set&key=match.state&value=started", modHere);
  modTitleSize(100);
  _parent.setSection = "GAME";
  _parent.setSubSection = "0500";
  _parent.setContext = "FRIENDLY";
  _parent.Click("next");
}

function modLineup(side, players) {
  command("playerinfo?sub=setlineup&side=" + side + "&count=4&player0=" + players[0] + "&player1=" + players[1] + "&player2=" + players[2] + "&player3=" + players[3], modHere);
}

// The place this screen is, for the way back. The stack is kept by the screen manager, which outlives the screens.
function modOpen(to, fresh) {
  modTitleSize(100);
  if (fresh || _parent.modStack == undefined) { _parent.modStack = []; _parent.modDepth = 0; }
  if (_parent.modDepth < 16) {
    _parent.modStack[_parent.modDepth] = {to: _parent.setSection + ":" + _parent.setSubSection + ":" + _parent.setBackground + ":" + _parent.setContext, row: modCursor, top: modTop, tab: modTab, tabs: modTabPlaces()};
    _parent.modDepth = _parent.modDepth + 1;
  }
  _parent.modBackTo = undefined;
  _parent.Click("go:" + to);
}

function modTabPlaces() {
  var places = [];
  for (var t = 0; t < modTabs.length; t++) { places[t] = {cursor: modTabs[t].cursor, top: modTabs[t].top}; }
  return places;
}

function modBack() {
  modTitleSize(100);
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
    if (modTabs.length > 0) {
      modShowTab(_parent.modBackTo.tab);
      for (var t = 0; t < modTabs.length; t++) {
        modTabs[t].cursor = _parent.modBackTo.tabs[t].cursor;
        modTabs[t].top = _parent.modBackTo.tabs[t].top;
      }
    }
    modCursor = _parent.modBackTo.row;
    modTop = _parent.modBackTo.top;
    _parent.modBackTo = undefined;
  }
}

function modSize(field, size) {
  var look = new TextFormat();
  look.size = size;
  field.setTextFormat(look);
}

// Shows words in a text of this size and gives back what is shown: smaller words when they are too wide, down to seven tenths, then
// fewer of them with "..." behind. The size is left in modFitted. A text keeps its size when its words change.
function modFit(field, words, room, size, y) {
  field.text = words;
  modSize(field, size);
  modFitted = size;
  var wide = field.textWidth;
  if (wide > room) {
    var least = int(size * 7 / 10);
    modFitted = int(size * room / wide);
    if (modFitted < least) { modFitted = least; }
    modSize(field, modFitted);
    if (field.textWidth > room && modFitted > least) { modFitted = modFitted - 1; modSize(field, modFitted); }
    if (field.textWidth > room) { words = modCut(field, modWords(words), room); }
  }
  if (y != undefined) { field._y = y + (size - modFitted) * 0.6; }
  return words;
}

function modCut(field, words, room) {
  field.text = words;
  var n = int(words.length * room / field.textWidth);
  var cut = words;
  while (n > 0) {
    cut = words.substr(0, n) + "...";
    field.text = cut;
    if (field.textWidth <= room) { break; }
    n--;
  }
  return cut;
}

// The same for a text of several lines. The game tells the height of the lines it shows, not of those it needs, so the words are measured
// one by one, in a text nobody sees, and put into lines here as the game does.
function modWidth(words) {
  modHere.modRuler.text = words;
  return modHere.modRuler.textWidth;
}

function modLines(list, n, wide, space, more) {
  var lines = 0;
  var at = 0;
  for (var i = 0; i < n; i++) {
    var w = list[i].wide + (i == n - 1 ? more : 0);
    if (i == 0 || list[i].first || at + space + w > wide) { lines++; at = w; } else { at = at + space + w; }
  }
  return lines;
}

// How many words fit in so many lines with "..." behind the last one: in one pass, as a value can have 500 words.
function modRoomFor(list, wide, space, more, most) {
  var lines = 0;
  var at = 0;
  var n = 1;
  for (var i = 0; i < list.length; i++) {
    var last = lines;  // the lines if this were the last word
    if (i == 0 || list[i].first || at + space + list[i].wide + more > wide) { last++; }
    if (last <= most) { n = i + 1; }
    if (i == 0 || list[i].first || at + space + list[i].wide > wide) { lines++; at = list[i].wide; } else { at = at + space + list[i].wide; }
    if (lines > most) { break; }
  }
  return n;
}

function modFitLines(f, field, words, room) {
  if (modLinesOf[f] == words) { return modLinesShown[f]; }  // measured already
  modLinesOf[f] = words;
  var list = [];
  var paragraphs = modWords(words).split("\n");
  modWidth("a");
  modSize(modHere.modRuler, room[1]);
  for (var p = 0; p < paragraphs.length; p++) {
    var parts = paragraphs[p].split(" ");
    for (var i = 0; i < parts.length; i++) { list[list.length] = {word: parts[i], wide: modWidth(parts[i]), first: i == 0}; }
  }
  var space = modWidth("a a") - modWidth("aa");
  var more = modWidth("...");
  var small = room[1];
  var least = int(small * 7 / 10);
  while (small > least && modLines(list, list.length, room[0] * room[1] / small, space, 0) > room[2]) { small--; }
  var n = list.length;
  var wide = room[0] * room[1] / small;
  if (modLines(list, n, wide, space, 0) > room[2]) {
    n = modRoomFor(list, wide, space, more, room[2]);
    words = "";
    for (var k = 0; k < n; k++) { words = words + (k == 0 ? "" : list[k].first ? "\n" : " ") + list[k].word; }
    words = words + "...";
  }
  field.text = words;
  modSize(field, small);
  modLinesShown[f] = words;
  return words;
}

// The title belongs to the screen manager, whose text has no name, only a clip around it: that is made smaller, and full size again when we
// leave. A text of our own that nobody sees measures it. 618 is what the title's own text can hold, 550 what the screen shows of it.
function modTitleSize(size) {
  if (size < 100 || modTitleSmall) {
    _parent.mcScreenTitle.mcTextBox._xscale = size;
    _parent.mcScreenTitle.mcTextBox._yscale = size;
  }
  modTitleSmall = size < 100;
}

function modShowTitle(words) {
  modHere.modMeter.text = words;
  if (modHere.modMeter.textWidth > 618) { words = modCut(modHere.modMeter, modWords(words), 618); }
  modTitleFitted = modHere.modMeter.textWidth > 550 ? int(55000 / modHere.modMeter.textWidth) : 100;
  _parent.feSetScreenTitle(words);
  modTitleSize(modTitleFitted);
}

function modDraw() {
  modShown = [];
  var count = 0;
  for (var i = 0; i < modRows.length; i++) {
    if (modRows[i].show == undefined || modRows[i].show()) { modShown[count] = modRows[i]; count++; }
  }
  modCount = count;
  if (modCursor >= count) { modCursor = count > 0 ? count - 1 : 0; }
  var line = modCursor - modCursor % modColumns;
  var full = count + (modColumns - count % modColumns) % modColumns;  // with the empty places of the last line
  if (line < modTop) { modTop = line; }
  if (line >= modTop + modSpots) { modTop = line - modSpots + modColumns; }
  if (modTop > 0 && modTop + modSpots > full) { modTop = full > modSpots ? full - modSpots : 0; }
  for (var k = 0; k < modSpots; k++) {
    if (modTop + k < count) { modDrawRow(k, modHere["r_" + k], modShown[modTop + k]); }
    else {
      modHere["r_" + k]._visible = false;
      modHere["modValue" + k] = "";
    }
  }
  modHere.modAbove._visible = modTop > 0;
  modHere.modBelow._visible = modTop + modSpots < count;
  for (var f = 0; f < modFields.length; f++) { modDrawField(f, modFields[f](), modFieldRooms[f]); }
  for (var b = 0; b < modBars.length; b++) { modDrawBar(modBars[b]); }
  for (var i = 0; i < modImages.length; i++) { modHere[modImages[i].clip]._visible = modImages[i].shown() ? true : false; }
  modDrawTabs();
  modDrawPictures();
  modWatched = 4;
}

function modDrawRow(k, clip, row) {
  var words = row.text();
  var value = row.value == undefined ? "" : row.value();
  clip._visible = true;
  clip.cp_label = words;
  if (modTop + k == modCursor) { clip.gotoAndPlay("over"); } else { clip.gotoAndStop("up"); }
  clip.topText.text = words;  // a clip already on its "up" frame does not run that frame's script again
  modSizes[k] = modRowSize;
  if (row.native) { if (modFittedRows) { modSize(clip.topText, modRowSize); } modHere["modValue" + k] = value; return; }
  var room = modLabelRoom;
  if (value != "") {  // the two share the line: the value gets what the words leave, and half of it in any case
    modSize(clip.topText, modRowSize);
    var left = modValueRoom - 12 - clip.topText.textWidth;
    if (left < modValueRoom / 2) { left = modValueRoom / 2; }
    value = modFit(modHere["modValueText" + k], value, left > 200 ? 200 : left, 22, modRowsY == undefined ? undefined : modRowsY[k]);
    left = modValueRoom - 12 - modHere["modValueText" + k].textWidth;
    if (left < room) { room = left; }
  }
  modHere["modValue" + k] = value;
  clip.cp_label = modFit(clip.topText, words, room, modRowSize);
  modSizes[k] = modFitted;
  modFittedRows = true;
}

// A row's clip makes its text anew when it lights up, a little after it is told to: the size has to be given again.
function modWatch() {
  if (modWatched > 0) {
    modWatched--;
    for (var k = 0; k < modSpots; k++) { modSettle(k); }
    if (modWatched == 0 && modTitleSmall) { modTitleSize(modTitleFitted); }
  } else { modSettle(modCursor - modTop); }
}

function modSettle(k) {
  var clip = modHere["r_" + k];
  if (modSizes[k] > 0 && modSizes[k] < modRowSize) { modSize(clip.topText, modSizes[k]); }
  if (modColumns > 1) { clip.myMenuBlackBar_mc._width = modGridStep; }
}

function modDrawField(f, words, room) {
  var field = modHere["modText" + f];
  if (room == undefined || words == "") { modHere["modField" + f] = words; }
  else if (room[2] > 1) { modHere["modField" + f] = modFitLines(f, field, words, room); }
  else { modHere["modField" + f] = modFit(field, words, room[0], room[1], room[3]); }
}

function modDrawBar(bar) {
  var clip = modHere[bar.clip];
  var shown = bar.shown() ? true : false;
  clip._visible = shown;
  if (!shown) { return; }  // its numbers may have to be asked for
  var part = Number(bar.value()) / Number(bar.max());
  if (!(part > 0)) { part = 0; }
  if (part > 1) { part = 1; }
  bar.part = part;
  clip.fill._visible = part > 0;
  if (part > 0) { clip.fill._xscale = part * 100; }
}

// A tab's rows are made when it is shown, so they follow the values another tab has set. Each tab keeps its cursor.
function modShowTab(n) {
  modTabs[modTab].cursor = modCursor;
  modTabs[modTab].top = modTop;
  modTab = n;
  modRows = modTabs[n].rows();
  modCursor = modTabs[n].cursor == undefined ? 0 : modTabs[n].cursor;
  modTop = modTabs[n].top == undefined ? 0 : modTabs[n].top;
}

function modDrawTabs() {
  for (var t = 0; t < modTabs.length; t++) {
    var words = modTabs[t].text();
    modHere["modTabOn" + t] = modFit(modHere["modTabOnText" + t], t == modTab ? words : "", modTabRoom, 22);
    modHere["modTabOff" + t] = modFit(modHere["modTabOffText" + t], t == modTab ? "" : words, modTabRoom, 22);
    modHere["modTabMark" + t]._visible = t == modTab;
  }
}

// The game loads a picture when it is asked for another one, so only a changed number is sent.
function modDrawPicture(picture) {
  var index = picture.index();
  var shown = picture.shown() ? true : false;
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
  if (modPicturesMade < modPictures.length) { return; }
  for (var n = 0; n < modPictures.length; n++) { modDrawPicture(modPictures[n]); }
}

function modMoveTo(place) {
  if (place == modCursor) { return; }
  modCursor = place;
  modSound("kCMN_MENU_FOCUS");
  modDraw();
}

function modMove(by) {
  if (modCount < 2) { return; }
  var to = modCursor + by;
  modMoveTo(to < 0 ? modCount - 1 : to >= modCount ? 0 : to);
}

// In a grid every way leads around: right from the end of a line to its start, down from the last line to the first one.
function modMoveGrid(button) {
  if (modCount < 2) { return; }
  var column = modCursor % modColumns;
  var line = modCursor - column;
  var to = modCursor;
  if (button == "left") { to = column > 0 ? modCursor - 1 : line + modColumns - 1; }
  if (button == "right") { to = column < modColumns - 1 && modCursor < modCount - 1 ? modCursor + 1 : line; }
  if (button == "up") { to = line > 0 ? modCursor - modColumns : modCount - 1 - (modCount - 1) % modColumns + column; }
  if (button == "down") { to = line + modColumns < modCount ? modCursor + modColumns : column; }
  modMoveTo(to < modCount ? to : modCount - 1);  // the last line can be shorter
}

function modPress(button) {
  if (modTabs.length > 1 && (button == "l1" || button == "r1")) {
    modShowTab((modTab + (button == "l1" ? modTabs.length - 1 : 1)) % modTabs.length);
    modSound("kCMN_MENU_FOCUS");
    modDraw();
    return;
  }
  if (modColumns > 1) { modMoveGrid(button); return; }
  if (button == "up") { modMove(-1); }
  if (button == "down") { modMove(1); }
  if (button == "left" || button == "right") {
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
