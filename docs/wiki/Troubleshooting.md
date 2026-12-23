# Troubleshooting

Run commands from your checkout, or from the launcher's bundled copy. Add `--json` for machine-readable output.

| Problem | Try |
|---|---|
| Something is missing or slow | `./restreet doctor` lists missing tools and settings that slow the game |
| Is my ISO supported? | `./restreet check-disc YOUR_GAME.iso` (only SLES-53797 works) |
| Not sure what state the install is in | `./restreet status` shows what it was built from and what a change needs (a build, a new disc, nothing) |
| Game will not start after an update or a failed build | `./restreet repair` rebuilds what is broken; never touches your card, saves or mods. In the launcher: **Repair active version** |
| A mod breaks the game | `./restreet mods` shows errors. Start without it: `./restreet play --no-mods`, or **Start without mods** in the launcher; or `./restreet mod-switch FOLDER off` |
| Update went wrong | **Roll back** in **Versions** (restores the previous working runtime) |
| Setup interrupted | Reopen the launcher and choose **Resume & play**, or run `./restreet setup YOUR_GAME.iso` again; finished steps are kept |
| Slow on integrated graphics | Use 2x with the GPU renderer; `./restreet bench` compares renderers. On Intel xe laptops, `doctor` warns about the `power_saving` GPU profile |
| Quick save refused | See [Saves and Quick Saves](Saves-and-Quick-Saves.md) |
| macOS blocks the app | See [Getting Started](Getting-Started.md) (Open Anyway) |

## Bluetooth and SteamOS

Pair the controller in your system’s Bluetooth settings. Once it connects, open **Controllers and players** with **F3** or hold **Select** (Back/View), press **Start**, then choose the page. This also works when Steam uses the Guide button for its overlay.

- **Playing docked** — Press a button to highlight your controller. Use its D-pad up or down to move it to Player 1. The previous player swaps places. Press **Start** to return to play. The game saves changes in `controllers.ini` in the data folder.
- **After sleep or a disconnect** — Wake the controller, release the buttons and center the sticks. The game checks again when focus returns and once a second during play. If two identical gamepads have no serial number, check their order on the controllers page.
- **SteamOS** — Launch through Steam with a Gamepad layout in Steam Input. If the stick moves a mouse pointer or buttons type keys, check the layout for the shortcut you launched. A virtual controller may appear under a different name.
- **Controller input on Linux** — In the launcher, open **Controllers**. **Auto** uses Steam virtual gamepads when detected in a Steam session and switches back to direct input when the last one disconnects. **Steam Input only** and **Direct only** lock the game to one source. The launcher can fall back to another controller so you can change the setting. If Steam hides a direct controller, disable Steam Input for the shortcut. Use **Mixed** only when different players need both sources. A mirrored pad can register twice in this mode.
- **One pad controls two players** — Check which rows light up. Use one mapping layer for that pad. If you have a separate controller mapper running alongside Steam Input, close it and reconnect. If the controller works directly, you can also turn off Steam Input for this shortcut.
- **No controller appears** — Check whether the system sees it first. Look for `[pad]` in `last-play.log`. If SDL reports no layout, try Steam Input or put an SDL2 `gamecontrollerdb.txt` next to the game executable (`ps2run`).

## Logs

Logs are in the `logs` folder of the [data folder](Getting-Started.md#where-your-data-lives): `launcher-<time>-<command>.log` (last 40 kept) and `last-play.log` for the game. In the launcher, **Show log** opens the log of a failed run.

## Reporting a bug

Open an issue at https://github.com/antpln/ReStreet2/issues with:

- The zip `./restreet report` makes. It holds a readable `summary.txt`, the versions, what `doctor` and `status` say, the exact mods of your install, their errors, and the ends of the last logs. It also works when setup or the build failed.
- If you only have the launcher: **Copy diagnostics**, pasted into the issue.
- What you did, what you saw, which hardware.

Status may hash the extracted game executable. Game files, saves, the save card and pictures are never included in the zip. The report checks mods without using the play layer and leaves the data folder unchanged unless you save the zip there.

Your home folder, user and computer names, internet addresses, lobby codes, e-mail addresses and tokens are replaced. The names of your mods and files you opened can still appear. Nothing is sent automatically. Look through the zip before attaching it to your issue.

Do not attach disc images, extracted textures, save states, or screenshots of extracted art ([LEGAL.md](https://github.com/antpln/ReStreet2/blob/main/LEGAL.md)). Ordinary screenshots of play are fine.
