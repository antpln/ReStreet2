"""ReStreet pages in both of the game's menu archives. Only this built-in code talks to the host settings bridge."""
import menu_content as M

PAGES = {"graphics": ("Graphics", "No graphics options available."),
         "controllers": ("Controllers", "No controllers detected."),
         "keys": ("Key bindings", "No bindings available."),
         "mods": ("Mods", "No mods installed."),
         "online": ("Online", "Online play is not available."),
         "game": ("Game", "")}
TURNS = ("graphics", "mods", "controllers")  # left and right change the row; on every page Cross does
LIVE = ("keys", "controllers", "online")  # what they show can change by itself: a key pressed, a controller plugged in, a friend joining
SCRIPT = (M.TOOLS / "apt" / "native_settings.as").read_text(encoding="utf-8")
OPTIONS = "f_MAIN_i_0300"


class Settings(M.Pack):
    """Built-in screens use RS, outside the X... namespace reserved for mod ids."""

    def __init__(self, paused):
        # Use the original panel of the Options list and the pause paper respectively.
        x, y = (135, 154) if paused else (145, 140)
        layout = {"pause": paused, "rows": {"x": x, "y": y, "count": 4, "step": 29, "value_x": x + (280 if paused else 310)}}
        screens = {"settings": {**layout, "title": "ReStreet",
                                "items": [{"text": title, "do": [{"open": name}]} for name, (title, _) in PAGES.items()]}}
        for name, (title, _) in PAGES.items():
            screens[name] = {**layout, "title": title, "items": [{"text": "", "value": ""}],
                             "parts": [{"text": "", "x": x - 10, "y": y + 112, "width": 280, "size": 16, "lines": 3},
                                       {"text": "", "x": x + (200 if paused else 230), "y": y + (170 if paused else 112), "width": 80, "align": "right", "size": 17, "colour": "#892222"}]}
        super().__init__("restreet", {"screens": screens,
                                      "add": {M.PAUSE if paused else M.LOOK: [{"text": "ReStreet", "do": [{"open": "settings"}]}]}})
        self.namespace = "RS"

    def target(self, where, action):
        return f'RS:{action["open"]}:' + ("f_INGAME_b_default:INGAME" if self.paused else "f_bg_default:MAIN")

    def screen(self, where, s):
        name = where.split(".")[-1]
        if name == "settings": return super().screen(where, s)
        title, empty = PAGES[name]
        return (f'modTitle = "{title}"; rsPage = "{name}"; rsEmpty = "{empty}"; '
                f'rsTurns = {int(name in TURNS)}; rsLive = {int(name in LIVE)};\n' + SCRIPT)


def shortcuts(fe):
    """Square and Circle on the actual Options page. Keep the original context and the game's handler for every other button."""
    screen = fe.read(OPTIONS)
    script = """
rsOptions = TriggerButton;
TriggerButton = function (currentButton, buttonId) {
  if (buttonId == "help" || buttonId == "misc") {
    _parent.modDepth = 1;
    _parent.modStack = [{to: "MAIN:0300:" + _parent.setBackground + ":" + _parent.setContext, row: mCurSlot, top: 0}];
    _parent.modBackTo = undefined;
    _parent.Click("go:RS:" + (buttonId == "help" ? "graphics" : "controllers") + ":f_bg_default:MAIN");
  } else {
    this.rsOptions(currentButton, buttonId);
  }
};
if (_parent.modBackTo != undefined) {
  mCurSlot = _parent.modBackTo.row;
  _parent.modBackTo = undefined;
}
"""
    screen.movie.frames[0].append(M.A.Action(M.compiled(OPTIONS, screen.movie, script)))
    fe.put(screen)
