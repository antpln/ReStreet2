# Getting Started

You need an ISO of your own PAL disc (SLES-53797, six languages). Setup takes about 10 minutes the first time and about 5 GB of disk space.

## Install the launcher

Download the file for your system from the GitHub releases page.

- **Windows x64:** run the setup file (`ReStreet_<version>_x64-setup.exe`). It installs for the current user.
- **Linux x64:** make the `.AppImage` executable and open it (a `.deb` is also built).
- **macOS, Apple Silicon:** open the DMG and drag **ReStreet** onto **Applications**. The app is not signed with a paid Apple certificate, so macOS blocks it once:
  1. Double-click ReStreet in Applications, then click **Done** (not "Move to Trash").
  2. Open **System Settings > Privacy & Security**, scroll to **Security**, and click **Open Anyway** next to the ReStreet line. Enter your password or use Touch ID.
  3. Double-click ReStreet again and click **Open**. From then on it opens normally.
  
  Full guide: [open-anyway.md](https://github.com/antpln/ReStreet2/blob/main/launcher/docs/open-anyway.md). If Apple's developer tools are missing, the launcher shows an **Install** button; Apple's installer takes 10 to 30 minutes, once.

  Intel Macs are not supported: the app does not open there, and macOS says it is not supported on this Mac. To check, open the Apple menu > **About This Mac**: a supported Mac lists an Apple **M**-series chip (M1 or newer).

## SteamOS Gaming Mode

In Desktop Mode, make the Linux AppImage executable and add it to Steam as a non-Steam game. Use the **Gamepad** layout for the shortcut. Launch the Linux app directly with Proton disabled.

In Gaming Mode, use the D-pad or left stick to move. **A** selects, **B** goes back, and the bumpers step through controls. On first run, choose **Browse** to find your ISO under Home, Downloads or `/run/media` for a microSD card. Select the file, then choose **Start** to begin setup.

Once installed, **Play** is selected when you open the launcher. Press **A** or **Start** to play. To change mods first, move up to the mod list and use **A** to toggle a switch. Choose **Quit the game** in the game's quick menu to return to the launcher.

## First run

1. The launcher checks your computer.
2. Choose **Browse** or paste the path to your ISO.
3. Optionally add mods (from a folder, a ZIP or the list) and switch off any you do not want.
4. Click **Start**. ReStreet checks the ISO, downloads the build tools it needs, builds the game locally and opens it. The first start also makes a save card (about a minute) and prepares game code, which can take 15 minutes more.

During setup, **Pause** saves the finished steps; reopen the launcher and choose **Resume & play**. After setup, use **Play**. Once extraction has finished, the ISO can be moved.

## Where your data lives

Your disc files, save card, mods and logs are in the data folder:

| OS | Data folder |
|---|---|
| Linux | `~/.local/share/restreet` |
| macOS | `~/Library/Application Support/ReStreet` (an older `~/.local/share/restreet` is moved there once) |
| Windows | `%LOCALAPPDATA%\ReStreetData` (the installed app is in `%LOCALAPPDATA%\ReStreet`) |

Set `RESTREET_DATA` to use another folder. Never upload this folder anywhere: it holds the game's own data.

## Command-line alternative

Install what the build needs: clang, cmake, ninja, curl, unzip, SDL2 development files, Python 3.11+ with numpy and Pillow. Then, from a checkout:

```sh
./restreet doctor               # what is missing, and settings that slow the game here
./restreet setup YOUR_GAME.iso  # once; about 10 minutes, 5 GB
./restreet play
```

- Arch: `clang cmake ninja curl unzip sdl2-compat python-numpy python-pillow`
- Debian / Ubuntu: `clang cmake ninja-build curl unzip libsdl2-dev python3-numpy python3-pil`
- macOS: `xcode-select --install`, `brew install cmake ninja sdl2 pkg-config python`, then create a virtual environment (`python3 -m venv .venv && . .venv/bin/activate && pip install numpy pillow`) and activate it in each new terminal.
- Windows: install Python 3.11+ and Git for Windows, then in PowerShell `py -m pip install --user cmake ninja numpy pillow`, `python restreet setup YOUR_GAME.iso`, `python restreet play`. Setup downloads the compiler, SDL2 and wgpu-native and checks each against a pinned SHA-256.

`doctor` and `setup` ask for numpy and Pillow: they make the game's menus at the first start and convert what mods add. Once the menus are made, `./restreet build` and
`./restreet play` without mods work without them.

A graphics chip with Vulkan (Metal on a Mac) is required. For an integrated GPU, start at 2x resolution with the GPU renderer (**Options > Graphics**). `./restreet check-disc YOUR_GAME.iso` tells you whether an ISO is the supported disc.

## In the game

Press **F1** or hold **Select** (Back/View) and press **Start** to open the pause menu. Choose **Controllers and players** or press **F3** to change player order. See [Bluetooth and SteamOS](Troubleshooting.md#bluetooth-and-steamos) for pairing, docked play and reconnects.

F10 shows frame rate and resolution. Keyboard keys are in `keys.ini` in the data folder and can be changed in the pause menu.
