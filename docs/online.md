# Online play

Two to four computers play one match. Each runs the whole game; they only exchange what the players press.

## Play

Everything is in the game: open the pause menu (F1, or Select + Start / Guide on a controller) and choose **Online**.

- **Host a lobby.** The page shows a code for players on the internet and one for players on the same network; Enter copies it, to
  send to your friends.
- **Join with a code.** Type the host's code (Ctrl+V pastes it), or with a controller choose each letter with Up / Down and move with
  Left / Right; Enter or Cross joins.
- The page lists the computers in the lobby with their players, controller ports and round trip. When everyone is there the host
  chooses **Start online game**: every game starts again at the title, together (the boot runs as fast as the slowest computer can),
  and from then on match follows match without anything else to do.
- **The lobby stays.** When a computer leaves, its game stops or the games differ, the online game ends for everyone and every game
  comes back on its own, with the reason on the Online page, still in the lobby; the host starts again, with or without that computer.
  Friends who arrive later join the lobby with the code and play from the next start. **Leave the lobby** (the host: Close the lobby)
  ends it.
- During an online game the pause menu still opens, and the other computers wait (they say who for) until it is closed.

The game must be started by the launcher (`./restreet play`), which keeps the lobby while the game starts again. The same from the
command line, for scripts:

```sh
./restreet play --host            # hosts a lobby on port 47652 (TCP and UDP) and starts when one other computer is in
./restreet play --host --computers 3 --players 2   # three computers, two players on this one
./restreet play --join 7Q4M-K2XA-9B0C     # the host's code; an address works too: HOST, HOST:PORT, [IPv6]:PORT
```

The host's players take the first controller ports, then each computer's players in the order they joined (four at most). Everyone
plays with a copy of the host's save card, so the game starts from the same settings everywhere; your own card is not changed and
progress made online is not kept. Saving and loading states (F5, F8) is off. Graphics settings, texture packs and picture effects can
differ between computers.

**Codes.** A code is the host's address and port written short, with a check so a mistyped code is refused instead of
reaching a stranger's computer (letters and digits, case, dashes, O for 0 and I or L for 1 do not matter). The host prints two: one for
players on the internet and one for players on the same network. No server is involved: the code is the address.

**Reaching the host.** The other computers connect to the host's port 47652, TCP and UDP. On a home network that works as it is. For the
internet, the host's launcher asks the router to open the port (UPnP) and to say its internet address, and closes the port again when
the game ends (or the router forgets it after 4 hours). `--no-upnp` skips that. When the router does not answer, forward the port on it
yourself and give your internet address with `--public-ip ADDRESS`, or put the computers on one virtual network (Tailscale, ZeroTier,
WireGuard) and share the code for this network.

**Shared addresses.** Some providers give many homes one internet address (carrier-grade NAT, the router's address starts with 100.64 to
100.127, or is private). Nobody on the internet can reach a computer behind it, so the launcher says so and prints no internet code; use a
virtual network, or let a player without it host. Codes hold IPv4 addresses only; give an IPv6 address as it is.

**Delay.** What you press reaches the game a few frames later on every computer, the same for everyone: two frames (33 ms) on a home
network, one frame more for every 17 ms of the slowest round trip measured, twelve at most. `--delay N` on the host chooses it. When a computer's presses
are late the game waits for them and says who it waits for; after 15 seconds without an answer the session ends.

**The delay follows the network.** While playing, the host keeps measuring the round trip and changes the delay when it changes: up at
once when presses would arrive late, down one frame at a time after ten seconds with room to spare, at most every three seconds, between
one and fifteen frames (`PS2_NET_ADAPTIVE=0` keeps the delay fixed, `PS2_NET_MAX_DELAY=N` caps it). The game shows "Network slower: input
delay N frames", and F10 (or Options > Graphics > Frame rate) keeps the measured round trip and the delay in a corner. The change travels with the frames ("presses given from frame G on travel D frames") and a computer gives its presses
for a frame only once it has that frame, so all computers switch at the same frame and the match stays the same everywhere. When the delay
grows, the frames in between repeat each player's last presses; when it shrinks, the presses of a frame or two are dropped. Tests:
`ps2netplaytest` (a 150 ms network starting at delay 2 goes to 11 at the first frames; a LAN starting at 10 comes down to 2; both
computers get the same frames and every port's presses only go forward). Online protocol 5: an older build cannot join, and this one cannot join an older host.

**Same game.** Every computer needs the same disc (the PAL SLES-53797) and the same game mods; the host refuses one that differs and says
so. Builds of the engine may differ as long as they have the same online protocol: it is raised when the same presses would no longer give the
same game, as when the counters that mods' menus keep of goals (`hooks.goal`) came. Every second the computers compare a digest of the game's memory; if they no longer play the same
match, the game stops on every computer and says from which frame.

## How it works

The game is deterministic: for a given disc, card, clock and pad states at every frame, it does the same on every computer and in
every run (`docs/how-it-works.md`; recordings replay with all checkpoints equal). So the computers agree on those and nothing else.

1. **Lobby** (`tools/restreet_party.py`, TCP, kept by each computer's launcher while its game starts again). Each joining computer sends the protocol version, a hash of the game program and of the layer files
   the game reads (pictures excluded) and its number of players; the host pings every computer every 2 s. At a start the host first asks every
   computer how many play there (a change may still be on its way) and counts with the newest numbers; one that does not answer within 3 s is
   removed and the host is told to try again. Then it
   chooses the delay from the slowest round trip and sends everyone the session number, the ports of each computer, the delay, the
   console clock (`--rtc`) and its card, and starts its own game when the others have the card; each launcher starts its game again with them (`tools/restreet_games.py`). The game shows
   the lobby and sends the page's choices through the launcher's control port (`tools/restreet_control.py`,
   `engine/host/lobby_link.cpp`).
2. **Lockstep** (`engine/runtime/src/netplay.cpp`, UDP). At every frame the runtime takes the local players' pads once
   (`latch_pads`); online, it hands them to the session for frame + delay and gets back the pads of all four ports for this frame.
   Clients send their pads to the host; the host puts each frame together when it has every computer's pads and sends it to everyone.
   A packet goes out when a frame's pads are new (about 60 a second), carries them and the few frames still on their way, so the next
   packet covers a lost one; a frame unconfirmed for a round trip is sent again. A pad that did not change is one byte, so two players
   send about 50 to 130 kbit/s each way.
   Packets carry the session's number, which changes at every start; the host sends to the address a player's newest packet came from,
   so a router that changes it does not end the match. A packet is read to its end and checked before any of it is used: a cut or
   impossible one (frames nobody can have made yet, another number of players) changes nothing, and an old one that comes again only
   repeats frames already known. The number is sent in clear: it keeps strangers out, not someone who can read the players' traffic.
3. **Checks**. Each computer chains a digest of a slice of memory, the CPU registers and the emulated time every frame (the same as
   recordings); every 60 frames clients send theirs and the host compares.

Rewinding and replaying frames (rollback) would hide the delay but costs 8-11 ms per frame replayed, too slow for the target laptops.

## Tests

- `ninja ps2netplaytest && ./ps2netplaytest` (in the build folder): host and clients in one process on 127.0.0.1, 600 frames with 2, 3 and 4
  computers, one with two players, late, reordered and lost packets (up to 20 %); a different digest stops both; a computer that leaves ends it.
  `--packets` (6 s, also part of the whole test): a relay puts broken and repeated packets, also from another address, between the real
  ones, and the match must hold the same presses; the first packets of a client are lost; a client is gone but its old packets still come.
- `python3 -m unittest tests.test_online_meeting`: the meeting with two and three computers, refusals, card and clock.
- In the game (2026-12-04): a host and a client on one machine, headless, played 9400 frames from boot to a paused match, with the
  host's player starting the match and the client's player pausing it. Every one of 12 pictures was the same on both computers and the
  same as a local two-player run with every press moved by the delay; once on a clean network (delay 3), once with 15 % loss, 10–30 ms
  lag and 10–20 ms jitter each way (delay 4, round trip about 55 ms). A local run without the second player differs.

Simulated networks, for the side that sends: `PS2_NET_TEST_PROFILE` = `lan`, `wifi`, `bad-wifi`, `far`, `mobile`, `slow` or `awful`
(engine/runtime/src/netplay.cpp, `kProfiles`), or each part: `PS2_NET_TEST_LAG_MS`, `PS2_NET_TEST_JITTER_MS`, `PS2_NET_TEST_LOSS`
(percent), `PS2_NET_TEST_LOSS_BURST` (packets lost in a row on average), `PS2_NET_TEST_KBPS` (upload, with a 64 KB router queue).
`ps2netplaytest --profiles [NAME]` plays 10 s at 60 frames a second on each and prints the delay, the traffic and how long the game
waited (2026-12-04: at most 0.1 % on lan, wifi, far and slow; 4-5 % on bad-wifi and mobile; awful, 220-380 ms with 10 % loss in
bursts, runs at about a third of the speed but stays the same match).

Codes and the router's port opening: `python3 -m unittest tests.test_lobby` (with a pretend router).

Two real copies of the game on one Mac (24 December 2026): joining, playing, a killed game, leaving while the game starts, joining again and closing the lobby.

Not tested yet: two real computers, the internet, a real router's port opening (UPnP), Windows and macOS (the netplay test is in the CI's macOS job).
