// What the game knows of a player or a team, and its settings, for a screen's expressions (GAME_WORDS in tools/menu_content.py). Each thing is asked
// for once while the screen is open. Everything here only reads: a team's ratings are given for a side only, so the side is put back.
modAsked = {};

function modPlayer(n) {
  if (modAsked["p" + n] == undefined) { modAsked["p" + n] = modAskPlayer(n); }
  return modAsked["p" + n];
}

function modPart(answer) { return int(Number(answer) * 100 + 0.5); }

function modAskPlayer(n) {
  playername = "";
  playerfullstrpos = "";
  command("playerinfo?sub=playername&player=" + n, modHere);
  command("playerinfo?sub=position&player=" + n, modHere);
  playerspeed = 0; playershot = 0; playertricks = 0; playerdefence = 0; playerpower = 0;
  command("playerinfo?sub=singleplayerskills&playerid=" + n, modHere);
  player = 0;
  command("playerinfo?sub=playerrating&player=" + n, modHere);
  return {name: playername, position: modWords(playerfullstrpos), speed: modPart(playerspeed), shot: modPart(playershot), tricks: modPart(playertricks),
          defence: modPart(playerdefence), power: modPart(playerpower), rating: Number(player)};
}

function modTeam(n) {
  if (modAsked["t" + n] == undefined) { modAsked["t" + n] = modAskTeam(n); }
  return modAsked["t" + n];
}

function modAskTeam(n) {
  teamid = "none";  // 0 is a team, and the game takes 0 for undefined
  command("teaminfo?sub=getteam&side=0", modHere);
  var before = teamid;
  player0 = "none";
  command("playerinfo?sub=getlineup&side=0", modHere);
  var four = [player0, player1, player2, player3];
  command("teaminfo?sub=setteam&side=0&teamid=" + n, modHere);
  offense = 0; defense = 0; overall = 0; teamName = "";
  command("teaminfo?sub=details&side=0", modHere);
  command("playerinfo?sub=teamname&side=0", modHere);
  var team = {name: modWords(teamName), attack: Number(offense), defence: Number(defense), rating: Number(overall)};
  if (before != "none") {
    command("teaminfo?sub=setteam&side=0&teamid=" + before, modHere);
    if (four[0] != "none") { modLineup(0, four); }
  }
  return team;
}

function modSetting(from, option) {
  value = 0;
  command(from + "options?sub=getoptions&option=" + option, modHere);
  return Number(value);
}

function modRule(name) {
  if (modAsked.rules == undefined) {
    modAsked.rules = true;
    command("rules?sub=getrules", modHere);
  }
  return Number(modHere[name]);
}
