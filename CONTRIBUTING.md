# Contributing

1. `./restreet doctor`, `./restreet setup YOUR_GAME.iso`. The disc image is the only thing that is not in this repository.
2. Change something. Where: [the rules below](#rules), [docs/sdk.md](docs/sdk.md), [docs/how-it-works.md](docs/how-it-works.md).
3. `./restreet build && ./restreet test`, and play it or `./restreet sdk shot`.
   The tests need Python with numpy and Pillow, but no game.
4. Open a pull request that says what you saw, on which hardware, and what you did not try. No game files, dumps or captures of extracted art
   ([LEGAL.md](LEGAL.md)); ordinary screenshots of play are fine.

Mods do not go in here: make a repository of your own and link it.

## Rules

Read [docs/sdk.md](docs/sdk.md) first. For mod development and automation, follow [the SDK workflow and JSON contract](docs/sdk-tools.md).

- **Never add anything of the game** to Git: no disc files, dumps, generated C++, states, save cards, captures. `tests/test_sdk.py` checks what it can.
  Do not paste extracted art or long disassembly into issues, commits or docs. Addresses and short facts are fine.
- Third-party content (Minecraft, kits, logos, music): fetch it on the player's computer from its official source, with a checksum and the player's
  consent. It belongs in a mod repository of its own, not here.
- **Prefer a mod** over changing the engine: `content.json`, textures, files, `memory`. Change `game/` or `engine/` for what mods cannot do.
- **Prove it in the game.** `./restreet sdk shot MOD --out DIR` plays a match without a window; look at `DIR/sheet.png` and read `DIR/game.log`.
  A clean build or a passing test is not proof that something is visible or playable. Say what was not tried.
- Before and after an engine change, compare: the same run with the change off must give the same pictures (`tools/frames_diff.py A B`).
- `./restreet build && ./restreet test` before every commit. Small commits, plain English, why before what.
- Only one game at a time on one graphics chip. A run takes 1 to 3 minutes; batch questions into one.
- Guest facts are precious: write what you learn about the game into `docs/how-it-works.md`, with how you know.
