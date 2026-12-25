// The settings pages use the same scrolling list, highlight, prompts and return stack as other APT screens.
// The host supplies data only. Read on entry and after a change; a page that can change by itself is also read three times a second and
// drawn again only when it differs.
function rsRead(index, delta) {
  rsOK = "0";
  rsCount = "0";
  rsLabel = "";
  rsValue = "";
  rsNote = "";
  if (delta == 0) {
    command("restreet?sub=row&page=" + rsPage + "&row=" + index, modHere);
  } else {
    command("restreet?sub=change&page=" + rsPage + "&row=" + index + "&step=" + delta, modHere);
  }
}

function rsTurn(by) {
  rsRead(modCursor, by);
  rsRefresh();
}

function rsChoose() {
  rsTurn(1);
}

function rsShort(word, limit) {
  return word.length > limit ? word.substr(0, limit - 2) + ".." : word;
}

function rsRow() {
  var row = {label: rsLabel, setting: rsValue, note: rsNote,
             text: function () { return rsShort(this.label, 18); },
             value: function () { return rsShort(this.setting, 14); }};
  if (rsTurns) { row.turn = rsTurn; }
  row.act = rsChoose;
  return row;
}

function rsRefresh() {
  modRows = [];
  rsSeen = "";
  rsRead(0, 0);
  var n = Number(rsCount);
  if (rsOK != "1" || n < 1) {
    rsLabel = "~kBUTTON_BACK";
    rsNote = rsOK == "1" ? rsEmpty : "Settings unavailable in this session.";
    modRows[0] = rsRow();
    modRows[0].act = modBack;
    modRows[0].turn = undefined;
    return;
  }
  for (var i = 0; i < n && i < 64; i++) {
    if (i > 0) { rsRead(i, 0); }
    modRows[i] = rsRow();
    rsSeen = rsSeen + rsLabel + "=" + rsValue + "=" + rsNote + "&";
  }
}

function rsDetail() {
  var row = modShown[modCursor];
  if (row.label.length > 18 || row.setting.length > 14) { return row.label + "  " + row.setting; }
  return row.note;
}

modRows = [];
modPictures = [];
modFields = [rsDetail, function () { return (modCursor + 1) + " / " + modCount; }];
rsWaited = 0;
function modStart() {
  rsRefresh();
  if (rsLive) {
    onEnterFrame = function () {
      rsWaited++;
      if (rsWaited < 20) { return; }
      rsWaited = 0;
      var before = rsSeen;
      rsRefresh();
      if (rsSeen != before) { modDraw(); }
    };
  }
}
