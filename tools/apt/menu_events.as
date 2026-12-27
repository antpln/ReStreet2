// Behind the screen manager's own script (CommonComponents), in the menus and in a match, when a mod has menus.on: tells the mods what
// happens. modHandlers, from tools/menu_content.py, has an object for each mod with a function for each event it waits for. Everything runs
// in the console, so a save state holds it and two computers do the same.
modHappened = {screen: "", side: "", home_goals: 0, away_goals: 0};
modPlaying = 0;
modPaused = 0;

function modEvent(name) {
  for (var i = 0; i < modHandlers.length; i++) {
    if (modHandlers[i][name] != undefined) {
      modHandlers[i].values();
      modHandlers[i][name]();
    }
  }
}

// f_MAIN_0350 -> f_MAIN_i_0350, as content.json names it
function modScreenName(id) {
  var bars = 0;
  for (var i = 0; i < id.length; i++) {
    if (id.substr(i, 1) == "_") { bars++; if (bars == 2) { return id.substr(0, i) + "_i" + id.substr(i, id.length - i); } }
  }
  return id;
}

function modKeep(name, to) { command("mod?sub=set&key=match." + name + "&value=" + to, modHere); }

// The goals since the last time a screen opened, in order: the menus stand still while the ball is in play, so the engine notes them
// (note_goals in menu_link.cpp).
function modScored() {
  value = "";
  command("mod?sub=get&key=match.scored", modHere);
  var goals = value;
  if (goals == "" || goals == undefined) { return; }
  modKeep("scored", "");
  for (var i = 0; i + 5 <= goals.length; i = i + 5) {
    modHappened.side = goals.substr(i, 1) == "h" ? "home" : "away";
    modHappened.home_goals = Number(goals.substr(i + 1, 2));
    modHappened.away_goals = Number(goals.substr(i + 3, 2));
    modEvent("goal");
  }
}

// Told by the first screen after a match (menu_result.as), once the result can be read.
function modEnded() {
  modScored();
  modPlaying = 0;
  modKeep("watch", 0);
  modEvent("match_ended");
}

function modScreen(id) {
  if (modPlaying) { modScored(); }
  if (modHappened.screen != "") { modEvent("screen_closed"); }
  modHappened.screen = modScreenName(id);
  modEvent("screen_opened");
  if (id == "f_INGAME_0100") {
    if (!modPlaying) { modPlaying = 1; modKeep("seen", ""); modKeep("scored", ""); modKeep("watch", 1); modKeep("rule_winner", ""); modEvent("match_started"); }
    else { if (modPaused) { modPaused = 0; modEvent("match_resumed"); } }
  }
  if (id == "f_INGAME_0200" && modPlaying && !modPaused) { modPaused = 1; modEvent("match_paused"); }
}

modNativeInfo = SetScreenInfo;
SetScreenInfo = function (id, title) {
  this.modNativeInfo(id, title);
  modScreen(id);
};

modKeep("watch", 0);  // a match that was left does not end
