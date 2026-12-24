// What every menu of a mod runs on (tools/menu_content.py puts it in front of the screen's own data). One list with a cursor that
// scrolls, left and right on rows that have a value, the native sounds, and a way back that always leads somewhere.
//
// The data: modRows, objects with text() and maybe show(), value(), act(), turn(by); modSpots, how many rows are on the screen;
// modFields, functions that give the texts of modField0, modField1...; modHome, where "back" leads when nothing else is left.

modV = {};
modCursor = 0;
modTop = 0;
modShown = [];

function modSound(name) { command("audiosfx?sub=playsfx&name=" + name, this); }

function modLoad(name, key, start, number) {
  has = "0";
  value = "";
  command("mod?sub=get&key=" + key, this);
  if (has == "1") { modV[name] = number ? Number(value) : value; }
  else { modV[name] = start; }
}

function modSet(name, key, to) {
  modV[name] = to;
  error = "";
  command("mod?sub=set&key=" + key + "&value=" + to, this);
}

function modRandom(name, key, n) {
  command("mod?sub=random&key=" + key + "&n=" + n, this);
  modSet(name, key, Number(value));
}

// The place this screen is, for the way back. The stack is kept by the screen manager, which outlives the screens.
function modOpen(to, fresh) {
  if (fresh || _parent.modStack == undefined) { _parent.modStack = []; _parent.modDepth = 0; }
  if (_parent.modDepth < 16) {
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
  if (modCursor < modTop) { modTop = modCursor; }
  if (modCursor >= modTop + modSpots) { modTop = modCursor - modSpots + 1; }
  if (modTop > 0 && modTop + modSpots > count) { modTop = count > modSpots ? count - modSpots : 0; }
  for (var k = 0; k < modSpots; k++) {
    var clip = this["r_" + k];
    var row = modShown[modTop + k];
    if (modTop + k < count) {
      clip._visible = true;
      clip.cp_label = row.text();
      if (modTop + k == modCursor) { clip.gotoAndPlay("over"); } else { clip.gotoAndStop("up"); }
      clip.topText.text = clip.cp_label;  // a clip already on its "up" frame does not run that frame's script again
      this["modValue" + k] = row.value == undefined ? "" : row.value();
    } else {
      clip._visible = false;
      this["modValue" + k] = "";
    }
  }
  for (var f = 0; f < modFields.length; f++) { this["modField" + f] = modFields[f](); }
}

function modMove(by) {
  if (modCount < 2) { return; }
  modCursor = modCursor + by;
  if (modCursor < 0) { modCursor = modCount - 1; }
  if (modCursor >= modCount) { modCursor = 0; }
  modSound("kCMN_MENU_FOCUS");
  modDraw();
}

function modPress(button) {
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
