// The values of a mod's menus, sounds and random numbers: in front of menu_parts.as in a screen, and of menu_events.as in the screen manager.
modV = {};
modHere = this;  // the clip the answers of commands go to: inside a row's or a handler's function, this is that row or handler

function modSound(name) { command("audiosfx?sub=playsfx&name=" + name, modHere); }

function modLoad(name, key, start, number) {
  has = "0";
  value = "";
  command("mod?sub=get&key=" + key, modHere);
  if (has == "1") { modV[name] = number ? Number(value) : value; }
  else { modV[name] = start; }
}

function modSet(name, key, to) {
  modV[name] = to;
  error = "";
  command("mod?sub=set&key=" + key + "&value=" + to, modHere);
}

function modRandom(name, key, n, row) {
  error = "";
  command("mod?sub=random&key=" + (row == undefined ? key : row + "&own=1") + "&n=" + n, modHere);
  if (error == "") { modSet(name, key, Number(value)); }
}

function modShuffle(row) { command("mod?sub=shuffle&own=1&key=" + row, modHere); }

// The game's own dialog. It calls modAnswered of the screen with the number of the answer; its back button closes it and calls nothing.
// The answers run as functions of the row that asked, so that they can read its item.
function modAsk(row, text, names, acts) {
  var all = "";
  for (var i = 0; i < acts.length; i++) {
    if (i > 0) { all = all + "|"; }
    for (var k = 0; k < names[i].length; k++) {  // the game takes a | in a translation or a value for the next answer
      var letter = names[i].substr(k, 1);
      all = all + (letter == "|" ? "/" : letter);
    }
    row["modAnswer" + i] = acts[i];
  }
  modAsker = row;
  _parent.ShowPopup(text, all, "modAnswered");
}

function modAnswered(which) {
  modAsker["modAnswer" + which]();
  modDraw();
}
