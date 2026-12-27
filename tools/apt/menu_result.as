// In the first screen after a match (f_INGAME_1000), when a mod has a menu that starts matches: what the mods can read afterwards, and the
// way back to the menu that started it instead of the game's own rematch screens. A match of the game's own goes on as always.
function modKeep(name, value) { command("mod?sub=set&key=match." + name + "&value=" + value, this); }

modNativeTrigger = TriggerButton;
value = "";
command("mod?sub=get&key=match.state", this);
modState = value;
// _parent.modEvent: a mod waits for the end of any match (menu_events.as)
if (modState == "started" || _parent.modEvent != undefined) {
  command("gamestats?sub=finalscore", this);
  modKeep("home_goals", Number(score_0));
  modKeep("away_goals", Number(score_1));
  modWinner = winTeam == "" ? "draw" : winTeam;
  modKeep("winner", modWinner);
  modKeep("time", matchtime);
  command("gamestats", this);
  modNames = ["score", "shots", "points", "beats", "possession", "goals", "attempted_beats", "blocked_beats", "gamebreakers", "combo", "combo_value"];
  if (Number(MAX_NUM_STAT) == modNames.length) {
    for (var i = 0; i < modNames.length; i++) {
      modKeep("home_" + modNames[i], this["stat_h_" + i]);
      modKeep("away_" + modNames[i], this["stat_a_" + i]);
    }
  }
  // A mode may rank the sides by final stats. Never reuse its rule for a native match.
  if (modState == "started" && Number(MAX_NUM_STAT) == modNames.length) {
    value = "";
    command("mod?sub=get&key=match.decide", this);
    if (value != "" && value != undefined) {
      modOrder = value.split(",");
      modWinner = "draw";
      for (var k = 0; k < modOrder.length && k < modNames.length && modWinner == "draw"; k++) {
        for (var j = 0; j < modNames.length; j++) {
          if (modOrder[k] == modNames[j]) {
            var home = Number(this["stat_h_" + j]);
            var away = Number(this["stat_a_" + j]);
            if (home > away) { modWinner = "home"; }
            if (away > home) { modWinner = "away"; }
          }
        }
      }
    }
  }
  modKeep("rule_winner", modWinner);
  modKeep("state", "finished");
  if (_parent.modEvent != undefined) { _parent.modEnded(); }
}
function modLeave() {
  command("audiosfx?sub=playsfx&name=kCMN_ACCEPT", this);
  _root.setSubSection = "1200";
  _root.setContext = "FRIENDLY";
  _root.Click("exit");
}
TriggerButton = function (currentButton, buttonId) {
  if (modState == "started") {
    if (allScreenElements._visible && buttonId == "next") { modLeave(); }
  } else {
    this.modNativeTrigger(currentButton, buttonId);
  }
};
if (modState == "started") {
  // The game hears only the controllers that play. When both sides were the computer's, nobody could leave: the screen goes on by itself.
  modPlayed = 0;
  for (var i = 1; i <= 4; i++) {
    command("controller?sub=getcontrol&controllerid=" + i, this);
    if (Number(selectedside) != 0) { modPlayed = 1; }
  }
  modWaited = 0;
  if (!modPlayed) {
    onEnterFrame = function () {
      if (allScreenElements._visible) { modWaited++; }
      if (modWaited == 300) { modLeave(); _root.ExecuteClick(); }
    };
  }
}
