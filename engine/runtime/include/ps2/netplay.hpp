// Online play: every computer runs the whole game, and they exchange only what the players press (docs/online.md).
//
// The game is deterministic for a given start (disc, card, clock, mods) and given pad states per frame, so if every computer gives
// the game the same pad states at the same frames, every computer plays the same match. What a player presses at frame t is given to
// the game at frame t + delay on every computer, which leaves `delay` frames for it to travel. A computer that does not have the
// pad states of a frame yet waits (lockstep).
//
// One computer hosts. The others send it their players' pad states; it puts the states of all players of a frame together and sends
// that frame to everyone. The host also changes the delay while playing when the round trip changes (Config::adaptive): the change goes
// out with the frames, as "inputs given from frame G on travel D frames", and every computer gives its input for frame t only once it has
// frame t, so all of them switch at the same frame. Frames a longer delay leaves without input repeat each player's previous one; inputs
// a shorter delay would put on frames that already have one are dropped. Every 60 frames each computer also sends a digest of the game's memory, and the host compares them: a
// difference stops the game on every computer instead of playing two different matches.
//
// This header is free of the rest of the runtime so that tests/netplay_loop.cpp can run a host and clients in one process.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace ps2::net {

constexpr int kPorts = 4;          // controller ports of the game (with the multitap)
constexpr int kMaxPeers = 4;
constexpr std::uint32_t kDigestEvery = 60;

struct Pad {
    std::uint16_t buttons = 0;
    std::uint8_t axes[4] = {0x80, 0x80, 0x80, 0x80};
    std::uint8_t l2 = 0xFF, r2 = 0xFF;
    bool connected = false;
    bool operator==(const Pad &o) const;
};

using Frame = std::array<Pad, kPorts>;

struct Config {
    bool host = false;
    int peer = 0;                    // 0 = host
    int peers = 2;
    std::string address;             // client: the host's address (name or IP)
    int port = 47652;                // host: UDP port to listen on; client: the host's port
    int delay = 3;                   // frames (at the start; see adaptive)
    bool adaptive = false;           // the host changes the delay to the round trip while playing (PS2_NET_ADAPTIVE, on unless 0)
    int min_delay = 1, max_delay = 15;
    int adapt_down_ms = 10000;       // the delay goes down a frame after this long with room to spare
    std::uint32_t token = 0;         // the session's number: packets of another session are ignored
    std::vector<int> owner;          // per port: the peer that plays it, -1 = nobody
    int timeout_ms = 15000;          // without a packet from a peer for this long, the session ends
    int boot_timeout_ms = 120000;    // before the first packet (the other computer may still be starting)
    // tests: what the network does to packets this side sends. Loss comes in bursts of test_loss_burst packets on average (1: each
    // packet alone); test_kbps limits the upload (kilobits per second, 0: no limit), with a router queue of 64 KB behind it.
    int test_lag_ms = 0, test_jitter_ms = 0, test_loss_percent = 0, test_loss_burst = 1, test_kbps = 0;

    // A named network for tests (PS2_NET_TEST_PROFILE): lan, wifi, bad-wifi, far, mobile, slow, awful. False for an unknown name.
    bool apply_test_profile(const std::string &name);
    static const std::vector<std::string> &test_profiles();

    // PS2_NET_* (docs/online.md); false when online play is not asked for. `why` says what is wrong in a request.
    static bool from_env(Config &out, std::string &why);
};

enum class Wait { ready, waiting, ended };

// What a session sent and how long the game waited, for tests and the log.
struct Stats {
    std::uint64_t packets_sent = 0, bytes_sent = 0;  // bytes with the UDP and IP headers (28)
    std::uint64_t frames = 0, waits = 0;             // frames asked for; of them, those that had to wait
    double wait_ms_total = 0, wait_ms_max = 0;
    int delay = 0, delay_changes = 0;                // the delay now, and how often it changed
};

class Session {
public:
    // Opens the socket and starts the network thread; false with `why` when it cannot.
    bool start(const Config &config, std::string &why);
    void stop();  // sends goodbye (a few times) and joins the thread
    ~Session();

    // The pad states of frame `frame`, from the local players' states now (local[i] is this computer's i-th player). Blocks until the
    // frame is known, `cancel` returns true, or the session ends. On `ended`, `why` says why.
    Wait exchange(std::uint64_t frame, const std::vector<Pad> &local, Frame &out, bool (*cancel)(), std::string &why);

    // Every frame after exchange: the game's digest of this frame; sent every kDigestEvery frames.
    void digest(std::uint64_t frame, std::uint64_t value);

    // What a player is waiting for, empty when nothing; "" also before the first wait of more than ~0.3 s.
    std::string waiting_for() const;
    int rtt_ms() const;  // newest round trip to the host (client) or the slowest client (host); -1 unknown
    int delay() const;   // the delay of the frame being played
    bool ended(std::string &why) const;
    Stats stats() const;
    std::vector<int> local_ports() const;  // the ports this computer's players play, in order

    struct Impl;
private:
    friend struct PacketTest;
    Impl *impl_ = nullptr;
};

// Single-threaded session for tests/netplay_loop.cpp. No socket or network thread.
struct PacketTest {
    Session session;
    explicit PacketTest(const Config &config);
    ~PacketTest();
    PacketTest(const PacketTest &) = delete;
    PacketTest &operator=(const PacketTest &) = delete;
    void receive(const std::vector<std::uint8_t> &packet);
    bool heard() const;
    std::size_t pending() const;
};

}  // namespace ps2::net
