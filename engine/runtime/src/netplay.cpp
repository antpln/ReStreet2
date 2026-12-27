// Online play: lockstep exchange of pad states over UDP (ps2/netplay.hpp, docs/online.md).
//
// A packet goes out as soon as there is something new (a frame's pads), at most every kSendEveryMs, and at least every kKeepAliveMs
// with the acknowledgements. It carries the new frames and those the other side has not confirmed after about a round trip, so a lost
// packet costs about one round trip and a slow upload is not filled with copies. A pad equal to the previous one of its port is one
// byte. Two players playing for a second send about 5 KB each way (tests: ps2netplaytest --profiles).
#include "ps2/netplay.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <mutex>
#include <random>
#include <ranges>
#include <sstream>
#include <thread>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
using socklen_t = int;
using Socket = SOCKET;
constexpr Socket kNoSocket = INVALID_SOCKET;
static void close_socket(Socket s) { closesocket(s); }
#elif !defined(__EMSCRIPTEN__)
#include <netdb.h>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
using Socket = int;
constexpr Socket kNoSocket = -1;
static void close_socket(Socket s) { ::close(s); }
#endif

namespace ps2::net {

bool Pad::operator==(const Pad &o) const {
    return buttons == o.buttons && std::memcmp(axes, o.axes, 4) == 0 && l2 == o.l2 && r2 == o.r2 && connected == o.connected;
}

namespace {

constexpr std::uint32_t kMagic = 0x50325352;  // "RS2P" (protocol 5: menu_link.cpp counts goals; "RS2O" before, "RS2N" before protocol 3)
constexpr int kMaxFrames = 30;                // per packet: 30 frames of 4 ports = 1080 bytes, under any path's MTU
constexpr int kSendEveryMs = 4;    // at most this often
constexpr int kKeepAliveMs = 16;  // at least this often
constexpr int kMaxDelay = 30;     // frames: the longest delay from_env accepts, so also how far ahead a packet's frames can be
constexpr std::size_t kMaxEarly = 64;  // packets held per peer until the first frame is known
constexpr std::size_t kWireChanges = 2;  // protocol 3 sends the newest two of the eight changes kept
#if defined(MSG_DONTWAIT)
constexpr int kDontWait = MSG_DONTWAIT;
#else
constexpr int kDontWait = 0;  // Windows: FIONREAD says whether more is there
#endif
enum : std::uint8_t { kInput = 1, kFrames = 2 };
enum : std::uint8_t { kBye = 1, kDesync = 2 };

using Clock = std::chrono::steady_clock;
std::uint32_t now_ms() {
    static const Clock::time_point start = Clock::now();
    return static_cast<std::uint32_t>(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - start).count()) + 1;
}

struct Writer {
    std::vector<std::uint8_t> b;
    void u8(std::uint8_t v) { b.push_back(v); }
    void u16(std::uint16_t v) { u8(v & 0xFF); u8(v >> 8); }
    void u32(std::uint32_t v) { u16(v & 0xFFFF); u16(v >> 16); }
    void u64(std::uint64_t v) { u32(static_cast<std::uint32_t>(v)); u32(static_cast<std::uint32_t>(v >> 32)); }
    void pad(const Pad &p) {
        u16(p.buttons);
        for (std::uint8_t a : p.axes) u8(a);
        u8(p.l2); u8(p.r2); u8(p.connected ? 1 : 0);
    }
    void pad_after(const Pad &p, Pad &previous) {  // 0: the same as the previous pad of this port; 1 and the pad
        if (p == previous) { u8(0); return; }
        u8(1); pad(p);
        previous = p;
    }
};

struct Reader {
    const std::uint8_t *p, *end;
    bool ok = true;
    bool need(std::size_t n) { if (static_cast<std::size_t>(end - p) < n) ok = false; return ok; }
    std::uint8_t u8() { return need(1) ? *p++ : 0; }
    std::uint16_t u16() { std::uint16_t lo = u8(); return static_cast<std::uint16_t>(lo | (u8() << 8)); }
    std::uint32_t u32() { std::uint32_t lo = u16(); return lo | (static_cast<std::uint32_t>(u16()) << 16); }
    std::uint64_t u64() { std::uint64_t lo = u32(); return lo | (static_cast<std::uint64_t>(u32()) << 32); }
    Pad pad() {
        Pad q;
        q.buttons = u16();
        for (std::uint8_t &a : q.axes) a = u8();
        q.l2 = u8(); q.r2 = u8(); q.connected = u8() != 0;
        return q;
    }
    Pad pad_after(Pad &previous) {
        const std::uint8_t kind = u8();
        if (kind == 1) previous = pad();
        else if (kind != 0) ok = false;
        return previous;
    }
};

int env_int(const char *name, int fallback) {
    const char *v = std::getenv(name);
    return v && *v ? std::atoi(v) : fallback;
}

}  // namespace

namespace {
struct Profile { const char *name; int lag, jitter, loss, burst, kbps; };
// one way, what each side's packets meet; round trips are about twice the lag plus the jitter
constexpr Profile kProfiles[] = {
    {"lan", 1, 1, 0, 1, 0},          // same house
    {"wifi", 12, 8, 1, 1, 0},        // a good connection in the same country: 25-40 ms round trip
    {"bad-wifi", 30, 40, 4, 3, 0},   // busy wifi: 60-140 ms, losses in bursts
    {"far", 75, 10, 1, 1, 0},        // another continent: 150-170 ms
    {"mobile", 45, 35, 3, 4, 512},   // a phone's connection shared over wifi
    {"slow", 25, 5, 1, 1, 128},      // a 128 kbit/s upload
    {"awful", 110, 80, 10, 5, 128},  // the worst that should still finish
};
}  // namespace

bool Config::apply_test_profile(const std::string &name) {
    for (const Profile &p : kProfiles)
        if (name == p.name) {
            test_lag_ms = p.lag, test_jitter_ms = p.jitter, test_loss_percent = p.loss, test_loss_burst = p.burst, test_kbps = p.kbps;
            return true;
        }
    return false;
}

const std::vector<std::string> &Config::test_profiles() {
    static const std::vector<std::string> names = [] {
        std::vector<std::string> v;
        for (const Profile &p : kProfiles) v.push_back(p.name);
        return v;
    }();
    return names;
}

bool Config::from_env(Config &c, std::string &why) {
    const char *role = std::getenv("PS2_NET_ROLE");
    if (!role || !*role) return false;
    c = Config{};
    c.host = std::strcmp(role, "host") == 0;
    if (!c.host && std::strcmp(role, "join") != 0) { why = "PS2_NET_ROLE must be host or join"; return false; }
    c.peer = env_int("PS2_NET_PEER", c.host ? 0 : 1);
    c.peers = env_int("PS2_NET_PEERS", 2);
    c.port = env_int("PS2_NET_PORT", 47652);
    c.delay = env_int("PS2_NET_DELAY", 3);
    c.adaptive = env_int("PS2_NET_ADAPTIVE", 1) != 0;
    c.max_delay = std::clamp(env_int("PS2_NET_MAX_DELAY", c.max_delay), 1, kMaxDelay);
    c.token = static_cast<std::uint32_t>(std::strtoul(std::getenv("PS2_NET_TOKEN") ? std::getenv("PS2_NET_TOKEN") : "0", nullptr, 10));
    if (const char *a = std::getenv("PS2_NET_ADDRESS")) c.address = a;
    c.timeout_ms = env_int("PS2_NET_TIMEOUT_MS", c.timeout_ms);
    if (const char *profile = std::getenv("PS2_NET_TEST_PROFILE"); profile && *profile && !c.apply_test_profile(profile)) {
        why = std::string("PS2_NET_TEST_PROFILE: no network named ") + profile;
        return false;
    }
    c.test_lag_ms = env_int("PS2_NET_TEST_LAG_MS", c.test_lag_ms);
    c.test_jitter_ms = env_int("PS2_NET_TEST_JITTER_MS", c.test_jitter_ms);
    c.test_loss_percent = env_int("PS2_NET_TEST_LOSS", c.test_loss_percent);
    c.test_loss_burst = std::max(1, env_int("PS2_NET_TEST_LOSS_BURST", c.test_loss_burst));
    c.test_kbps = env_int("PS2_NET_TEST_KBPS", c.test_kbps);
    // PS2_NET_OWNERS: the peer of each port, e.g. "0,1" or "0,1,1,2"; "-" for a port nobody plays
    c.owner.assign(kPorts, -1);
    const char *owners = std::getenv("PS2_NET_OWNERS");
    std::stringstream in(owners ? owners : "0,1");
    std::string item;
    for (int port = 0; port < kPorts && std::getline(in, item, ','); ++port) c.owner[port] = item == "-" || item.empty() ? -1 : std::atoi(item.c_str());
    if (c.peers < 2 || c.peers > kMaxPeers || c.peer < 0 || c.peer >= c.peers || (c.host != (c.peer == 0))) { why = "PS2_NET_PEER / PS2_NET_PEERS do not fit"; return false; }
    if (c.delay < 1 || c.delay > kMaxDelay) { why = "PS2_NET_DELAY must be 1 to 30 frames"; return false; }
    if (!c.host && c.address.empty()) { why = "PS2_NET_ADDRESS (the host) is missing"; return false; }
    for (int p = 0; p < c.peers; ++p)
        if (std::find(c.owner.begin(), c.owner.end(), p) == c.owner.end()) { why = "PS2_NET_OWNERS gives no port to player computer " + std::to_string(p + 1); return false; }
    return true;
}

#ifdef __EMSCRIPTEN__
struct Session::Impl {};
bool Session::start(const Config &, std::string &why) { why = "online play is not part of the web build"; return false; }
void Session::stop() {}
Session::~Session() {}
Wait Session::exchange(std::uint64_t, const std::vector<Pad> &, Frame &, bool (*)(), std::string &why) { why = "no session"; return Wait::ended; }
void Session::digest(std::uint64_t, std::uint64_t) {}
std::string Session::waiting_for() const { return {}; }
int Session::rtt_ms() const { return -1; }
int Session::delay() const { return 0; }
bool Session::ended(std::string &) const { return false; }
std::vector<int> Session::local_ports() const { return {}; }
Stats Session::stats() const { return {}; }
#else

struct Session::Impl {
    explicit Impl(const Config &config) : cfg(config), base_delay(config.delay) {
        for (int port = 0; port < kPorts; ++port)
            if (cfg.owner[port] == cfg.peer) mine.push_back(port);
    }

    Config cfg;
    Socket sock = kNoSocket;
    std::thread thread;
    std::atomic<bool> quit{false};
    mutable std::mutex m;
    std::condition_variable cv;
    std::vector<int> mine;  // ports of this peer

    // both
    std::uint64_t first_frame = 0;  // the first frame exchange() was asked for; frames before first_frame + delay are neutral
    bool started = false;
    std::map<std::uint64_t, Frame> frames;  // known frames (host: put together; client: received or neutral)
    bool is_ended = false;
    std::string end_why;
    std::uint64_t wait_frame = 0;
    std::uint32_t wait_since = 0;  // 0: not waiting
    int bye_left = 0;

    // The delay: cfg.delay, then the changes the host made (inputs given at frame `from` and later travel `delay` frames). base_delay is
    // the delay before the oldest change kept.
    struct Change { std::uint64_t from; int delay; };
    std::vector<Change> schedule;
    int base_delay = 0;
    std::uint64_t base_from = 0;    // the newest change no longer kept: a late packet must not bring it, or an older one, back
    std::uint64_t last_target = 0;  // the last frame this computer gave its players' input for
    int delay_for(std::uint64_t t) const {
        int d = base_delay;
        for (const Change &c : schedule)
            if (c.from <= t) d = c.delay;
        return d;
    }
    // a frame a longer delay leaves without input: it repeats each player's previous input
    bool gap(std::uint64_t f, const std::vector<Change> &changes) const {
        int previous = base_delay;
        for (const Change &c : changes) {
            if (c.delay > previous && f >= c.from + static_cast<std::uint64_t>(previous) && f < c.from + static_cast<std::uint64_t>(c.delay)) return true;
            previous = c.delay;
        }
        return false;
    }
    bool insert_change(std::vector<Change> &changes, Change change) const {
        if (change.from <= base_from) return false;
        auto at = std::lower_bound(changes.begin(), changes.end(), change.from,
                                   [](const Change &c, std::uint64_t from) { return c.from < from; });
        if (at != changes.end() && at->from == change.from) return false;
        changes.insert(at, change);
        return true;
    }
    void add_change(std::uint64_t from, int delay) {
        if (!insert_change(schedule, {from, delay})) return;
        while (schedule.size() > 8) {
            base_delay = schedule.front().delay;
            base_from = schedule.front().from;
            schedule.erase(schedule.begin());
        }
        ++st.delay_changes;
    }
    // host: the round trip it decides on (smoothed, and its spread), and the last change
    double rtt_avg = -1, rtt_dev = 0;
    std::uint32_t rtt_sampled = 0, low_since = 0;
    std::uint64_t last_change_frame = 0;
    std::vector<Pad> last_in[kMaxPeers];

    struct Early {
        std::vector<std::uint8_t> data;
        sockaddr_storage from;
        socklen_t len;
        std::uint32_t received;
    };
    struct Peer {
        std::deque<Early> early;
        sockaddr_storage addr{};
        socklen_t addr_len = 0;
        bool known = false;
        std::uint32_t heard = 0;         // when the last packet came
        std::uint32_t their_send = 0;    // for the round trip
        std::uint32_t their_send_at = 0;
        int rtt = -1;
        // host: the client's pad states by frame, and what was confirmed
        std::map<std::uint64_t, std::vector<Pad>> inputs;
        std::uint64_t input_ack = 0;     // every input up to this is here (0 until the host's game has started)
        std::uint64_t frames_ack = 0;    // the client has every frame up to this
        std::uint64_t digest_frame = 0, digest_value = 0;
        std::map<std::uint64_t, std::uint32_t> frames_sent_at;  // host: when each unconfirmed frame last went to this client
    };
    Peer peers[kMaxPeers];

    // client
    std::map<std::uint64_t, std::vector<Pad>> sent;  // own pad states the host has not confirmed
    std::map<std::uint64_t, std::uint32_t> sent_at;   // when each of them last went out
    bool fresh = false;                               // something new to send
    std::uint64_t frames_have = 0;                    // every frame up to this is here
    std::uint64_t latest_digest_frame = 0, latest_digest = 0;
    // host
    std::map<std::uint64_t, std::uint64_t> own_digests;
    std::uint64_t desync_frame = 0;

    // tests: packets held back
    struct Held { std::uint32_t due; int peer; std::vector<std::uint8_t> data; };
    std::deque<Held> held;  // in the order they arrive (jitter reorders)
    std::mt19937 rng{12345};
    bool loss_burst = false;      // the simulated network is losing packets now
    double link_free_at = 0;      // the simulated upload is busy until then (ms)
    Stats st;
    std::uint32_t wait_started = 0;

    double uniform() { return std::uniform_real_distribution<double>(0, 1)(rng); }

    // Gilbert model: losses come in bursts of test_loss_burst packets on average, test_loss_percent of all packets
    bool simulated_loss() {
        if (!cfg.test_loss_percent) return false;
        const double loss = std::min(cfg.test_loss_percent, 90) / 100.0, burst = std::max(cfg.test_loss_burst, 1);
        if (loss_burst) loss_burst = uniform() >= 1.0 / burst;
        else loss_burst = uniform() < loss / (burst * (1 - loss));
        return loss_burst;
    }

    Pad neutral(int port) const {
        Pad p;
        p.connected = cfg.owner[port] >= 0;
        return p;
    }

    Frame neutral_frame() const {
        Frame f;
        for (int p = 0; p < kPorts; ++p) f[p] = neutral(p);
        return f;
    }

    void end(const std::string &why) {
        if (is_ended) return;
        is_ended = true;
        end_why = why;
        std::fprintf(stderr, "[net] the session ends: %s\n", why.c_str());
        cv.notify_all();
    }

    // host, under m: put together every frame whose pad states are all here
    void merge() {
        if (!started) return;
        for (;;) {
            const std::uint64_t f = frames.empty() ? first_frame : frames.rbegin()->first + 1;
            Frame out = neutral_frame();
            if (f >= first_frame + static_cast<std::uint64_t>(cfg.delay)) {
                const bool filled = gap(f, schedule);  // nobody gave input for it: each player's previous input again
                if (!filled)
                    for (int p = 0; p < cfg.peers; ++p) {
                        auto it = peers[p].inputs.find(f);
                        if (it == peers[p].inputs.end()) return;
                    }
                for (int p = 0; p < cfg.peers; ++p) {
                    if (!filled) last_in[p] = peers[p].inputs[f];
                    const std::vector<Pad> &in = last_in[p];
                    std::size_t i = 0;
                    for (int port = 0; port < kPorts; ++port)
                        if (cfg.owner[port] == p && i < in.size()) {
                            out[port] = in[i++];
                            out[port].connected = true;
                        }
                }
                for (int p = 0; p < cfg.peers; ++p) peers[p].inputs.erase(f);
                // Nobody has frame f yet, so nobody gave input at frame f or later: a change from f on is the same for every computer.
                adapt(f);
            }
            frames[f] = out;
            fresh = true;
            cv.notify_all();
        }
    }

    // host, under m: the delay the round trip needs (input goes to the host and the frame comes back: a whole round trip, plus twice its
    // spread and a little for the frame being made)
    int needed_delay() const {
        if (rtt_avg < 0) return -1;
        const double ms = rtt_avg + 2 * rtt_dev + 8;
        return std::clamp(static_cast<int>(std::ceil(ms / (1000.0 / 60))), cfg.min_delay, cfg.max_delay);
    }
    void adapt(std::uint64_t f) {
        if (!cfg.adaptive || !cfg.host) return;
        if (last_change_frame && f < last_change_frame + static_cast<std::uint64_t>(std::min(180, cfg.adapt_down_ms * 60 / 1000))) return;  // at most every 3 seconds
        const int now = delay_for(f), need = needed_delay();
        if (need < 0) return;
        const std::uint32_t t = now_ms();
        int next = now;
        if (need > now) next = need;  // up at once: a wait every frame is worse than a few frames more
        else if (need < now - 1) {   // down one frame at a time, after ten seconds with room to spare
            if (!low_since) low_since = t;
            if (t - low_since >= static_cast<std::uint32_t>(cfg.adapt_down_ms)) next = now - 1, low_since = t;
        } else low_since = 0;
        if (next == now) return;
        add_change(f, next);
        last_change_frame = f;
        std::fprintf(stderr, "[net] delay %d -> %d frames from frame %llu (round trip %.0f +- %.0f ms)\n", now, next, static_cast<unsigned long long>(f), rtt_avg, rtt_dev);
    }

    void send_raw(int peer, const std::vector<std::uint8_t> &data) {
        const Peer &to = peers[peer];
        if (!to.known) return;
        sendto(sock, reinterpret_cast<const char *>(data.data()), static_cast<int>(data.size()), 0, reinterpret_cast<const sockaddr *>(&to.addr), to.addr_len);
    }

    void send(int peer, std::vector<std::uint8_t> data) {
        constexpr int kWireHeader = 28;  // IPv4 and UDP
        ++st.packets_sent;
        st.bytes_sent += data.size() + kWireHeader;
        const std::uint32_t t = now_ms();
        double due = t;
        if (cfg.test_kbps) {  // the upload sends one packet after the other; a full router queue drops new ones
            const double queue_ms = 64.0 * 1024 * 8 / cfg.test_kbps;
            link_free_at = std::max(link_free_at, static_cast<double>(t));
            if (link_free_at - t > queue_ms) return;
            link_free_at += (data.size() + kWireHeader) * 8.0 / cfg.test_kbps;
            due = link_free_at;
        }
        if (simulated_loss()) return;
        if (cfg.test_lag_ms || cfg.test_jitter_ms)
            due += cfg.test_lag_ms + (cfg.test_jitter_ms ? static_cast<int>(rng() % static_cast<unsigned>(cfg.test_jitter_ms + 1)) : 0);
        if (due <= t && held.empty()) { send_raw(peer, data); return; }
        const Held h{static_cast<std::uint32_t>(due), peer, std::move(data)};
        auto at = std::upper_bound(held.begin(), held.end(), h.due,
                                   [](std::uint32_t d, const Held &x) { return static_cast<std::int32_t>(d - x.due) < 0; });
        held.insert(at, h);
    }

    void header(Writer &w, std::uint8_t type, std::uint8_t flags, const Peer &to) {
        w.u32(kMagic); w.u32(cfg.token); w.u8(type); w.u8(static_cast<std::uint8_t>(cfg.peer)); w.u8(flags); w.u8(0);
        const std::uint32_t t = now_ms();
        w.u32(t); w.u32(to.their_send); w.u16(static_cast<std::uint16_t>(to.their_send ? std::min<std::uint32_t>(t - to.their_send_at, 65535) : 0));
    }

    // under m
    // Where the next packet starts in `pending` (unconfirmed frames in order; `sent_when`: when each last went out): at the first frame
    // unconfirmed for longer than a round trip, else at the newest frames still on their way (about a round trip of them, so a lost
    // packet is covered by the next one), else at the first never sent. 0: nothing to send.
    template <class Map>
    std::uint64_t first_due(const Map &pending, const std::map<std::uint64_t, std::uint32_t> &sent_when, int rtt, std::uint32_t t) const {
        const std::uint32_t again = static_cast<std::uint32_t>(rtt < 0 ? 60 : rtt + rtt / 4 + 2 * kKeepAliveMs);
        const std::size_t in_flight = static_cast<std::size_t>(std::clamp((rtt < 0 ? 60 : rtt) / 16 + 2, 2, 8));
        std::uint64_t unsent = 0;
        std::vector<std::uint64_t> keys;
        for (const auto &entry : pending) {
            auto at = sent_when.find(entry.first);
            if (at != sent_when.end() && t - at->second >= again) return entry.first;
            if (at == sent_when.end() && !unsent) unsent = entry.first;
            keys.push_back(entry.first);
        }
        if (!unsent) return 0;
        return std::min(unsent, keys[keys.size() > in_flight ? keys.size() - in_flight : 0]);
    }

    void send_all() {
        const std::uint8_t flags = static_cast<std::uint8_t>((bye_left > 0 ? kBye : 0) | (desync_frame ? kDesync : 0));
        if (bye_left > 0) --bye_left;
        const std::uint32_t t = now_ms();
        if (cfg.host) {
            for (int p = 1; p < cfg.peers; ++p) {
                Peer &c = peers[p];
                if (!c.known) continue;
                c.frames_sent_at.erase(c.frames_sent_at.begin(), c.frames_sent_at.upper_bound(c.frames_ack));
                Writer w;
                header(w, kFrames, flags, c);
                w.u32(static_cast<std::uint32_t>(c.input_ack));
                const auto unconfirmed = frames.upper_bound(c.frames_ack);
                // a goodbye carries every frame the client still lacks: there is no later packet to cover a lost one
                const std::uint64_t due = (flags & kBye) && unconfirmed != frames.end() ? unconfirmed->first
                                          : first_due(std::ranges::subrange(unconfirmed, frames.end()), c.frames_sent_at, c.rtt, t);
                auto it = due ? frames.find(due) : frames.end();
                const std::uint32_t first = it == frames.end() ? 0 : static_cast<std::uint32_t>(it->first);
                std::vector<const Frame *> list;
                for (; it != frames.end() && list.size() < static_cast<std::size_t>(kMaxFrames); ++it) {
                    list.push_back(&it->second);
                    c.frames_sent_at[it->first] = t;
                }
                w.u32(first); w.u8(static_cast<std::uint8_t>(list.size()));
                w.u32(static_cast<std::uint32_t>(desync_frame));
                const std::size_t nchanges = std::min(schedule.size(), kWireChanges);
                w.u8(static_cast<std::uint8_t>(nchanges));
                for (std::size_t k = schedule.size() - nchanges; k < schedule.size(); ++k) { w.u32(static_cast<std::uint32_t>(schedule[k].from)); w.u8(static_cast<std::uint8_t>(schedule[k].delay)); }
                Frame previous{};
                for (const Frame *f : list)
                    for (int port = 0; port < kPorts; ++port) w.pad_after((*f)[port], previous[port]);
                send(p, std::move(w.b));
            }
        } else {
            Peer &h = peers[0];
            sent_at.erase(sent_at.begin(), sent_at.lower_bound(sent.empty() ? ~0ull : sent.begin()->first));
            Writer w;
            header(w, kInput, flags, h);
            w.u32(static_cast<std::uint32_t>(frames_have));
            const std::uint64_t due = (flags & kBye) && !sent.empty() ? sent.begin()->first : first_due(sent, sent_at, h.rtt, t);
            auto it = due ? sent.find(due) : sent.end();
            const std::uint32_t first = it == sent.end() ? 0 : static_cast<std::uint32_t>(it->first);
            std::vector<const std::vector<Pad> *> list;
            for (; it != sent.end() && list.size() < static_cast<std::size_t>(kMaxFrames); ++it) {
                list.push_back(&it->second);
                sent_at[it->first] = t;
            }
            w.u32(first); w.u8(static_cast<std::uint8_t>(list.size())); w.u8(static_cast<std::uint8_t>(mine.size()));
            w.u32(static_cast<std::uint32_t>(latest_digest_frame)); w.u64(latest_digest);
            std::vector<Pad> previous(mine.size());
            for (const auto *v : list)
                for (std::size_t seat = 0; seat < v->size(); ++seat) w.pad_after((*v)[seat], previous[seat]);
            send(0, std::move(w.b));
        }
        fresh = bye_left > 0;  // goodbyes go out quickly
    }

    std::uint64_t newest_frame() const { return frames.empty() ? 0 : frames.rbegin()->first; }

    // host, under m: what the client may forget
    void advance_input_ack(Peer &p) const {
        while (p.inputs.count(p.input_ack + 1) || p.input_ack + 1 <= newest_frame()) ++p.input_ack;
    }

    // The host can confirm neutral frames and repeat inputs across a delay increase before
    // we play the frame announcing it. Every other target needs an input we actually made.
    bool possible_ack(std::uint64_t ack, const std::vector<Change> &changes) const {
        const auto through = std::max(last_target, first_frame + static_cast<std::uint64_t>(cfg.delay) - 1);
        if (ack <= through) return true;
        if (ack - through > kMaxDelay) return false;
        auto proposed = schedule;
        for (const Change &c : changes) insert_change(proposed, c);
        for (auto f = through + 1; f <= ack; ++f)
            if (!gap(f, proposed)) return false;
        return true;
    }

    // under m: a whole and possible packet of peer `p` came. Its time, round trip and address count only when it was sent after every
    // packet before it: a late or repeated one would give a round trip of seconds, keep a dead session alive, or send the host's
    // frames to an old address. Its clock cannot be ahead by more than the time without packets that ends a session.
    void heard_from(int who, const sockaddr_storage &from, socklen_t from_len, std::uint32_t their_send, std::uint32_t echo, std::uint32_t hold, std::uint32_t t) {
        Peer &p = peers[who];
        const std::uint32_t ahead = their_send - p.their_send;
        if (!p.heard) std::fprintf(stderr, "[net] player computer %d is here\n", who + 1);
        else if (static_cast<std::int32_t>(ahead) <= 0 || ahead > t - p.their_send_at + static_cast<std::uint32_t>(cfg.timeout_ms)) return;
        if (cfg.host) {  // the client's address may change (NAT); the host's is given
            std::memcpy(&p.addr, &from, from_len);
            p.addr_len = from_len;
            p.known = true;
        }
        p.heard = t;
        p.their_send = their_send;
        p.their_send_at = t;
        if (echo && t - echo >= hold && t - echo - hold <= static_cast<std::uint32_t>(cfg.timeout_ms)) p.rtt = static_cast<int>(t - echo - hold);
    }

    // under m. A packet is read to its end and checked before anything of it is used: a broken one changes nothing.
    void receive(const std::uint8_t *data, std::size_t size, const sockaddr_storage &from, socklen_t from_len, std::uint32_t received = now_ms()) {
        Reader r{data, data + size};
        if (r.u32() != kMagic || r.u32() != cfg.token) return;
        const std::uint8_t type = r.u8(), who = r.u8(), flags = r.u8();
        r.u8();
        const std::uint32_t their_send = r.u32(), echo = r.u32(), hold = r.u16();
        if (!r.ok || who >= cfg.peers || who == cfg.peer) return;
        if (cfg.host ? (type != kInput || who == 0) : (type != kFrames || who != 0)) return;
        Peer &p = peers[who];
        // Empty greetings can establish contact immediately. For everything that depends on
        // the first frame, keep the whole datagram, including its address and arrival time.
        auto defer = [&] {
            if (p.early.size() == kMaxEarly) p.early.pop_front();
            p.early.push_back({{data, data + size}, from, from_len, received});
        };
        if (cfg.host) {
            const std::uint64_t ack = r.u32();
            const std::uint64_t first = r.u32();
            const std::size_t count = r.u8(), seats = r.u8();
            const std::uint64_t dframe = r.u32(), dvalue = r.u64();
            if (!r.ok || (count && !first) || seats != static_cast<std::size_t>(std::count(cfg.owner.begin(), cfg.owner.end(), static_cast<int>(who)))) return;
            std::vector<Pad> previous(seats);
            std::vector<std::vector<Pad>> list(count, std::vector<Pad>(seats));
            for (std::vector<Pad> &v : list)
                for (std::size_t seat = 0; seat < seats; ++seat) v[seat] = r.pad_after(previous[seat]);
            if (!r.ok || r.p != r.end) return;
            // a client has no frame the host did not make, and gives input at most a delay after the frames it has
            if (dframe % kDigestEvery) return;
            if (!started && (ack || dframe || count)) return defer();
            // Before our first input, only the neutral frames and the initial delay are available.
            const auto ahead = static_cast<std::uint64_t>(last_target ? kMaxDelay : cfg.delay);
            if (ack > newest_frame() || dframe > newest_frame() || (count && first + count - 1 > newest_frame() + ahead)) return;
            heard_from(who, from, from_len, their_send, echo, hold, received);
            for (std::size_t i = 0; i < count; ++i)
                if (first + i > newest_frame()) p.inputs.emplace(first + i, std::move(list[i]));
            p.frames_ack = std::max(p.frames_ack, ack);
            advance_input_ack(p);
            if (dframe > p.digest_frame) {
                p.digest_frame = dframe;
                p.digest_value = dvalue;
            }
            check_digests();
            merge();
            if (flags & kBye) end("player computer " + std::to_string(who + 1) + " left");
        } else {
            const std::uint64_t input_ack = r.u32();
            const std::uint64_t first = r.u32();
            const std::size_t count = r.u8();
            const std::uint64_t desync = r.u32();
            const std::size_t nchanges = r.u8();
            if (nchanges > kWireChanges) return;
            std::vector<Change> changes(nchanges);
            for (Change &c : changes) {
                c.from = r.u32();
                c.delay = r.u8();
            }
            Frame previous{};
            std::vector<Frame> list(count);
            for (Frame &f : list)
                for (int port = 0; port < kPorts; ++port) f[port] = r.pad_after(previous[port]);
            if (!r.ok || r.p != r.end || (count && !first)) return;
            // Until our first input the host can only have made the neutral frames.
            if (!last_target && nchanges) return;
            if ((flags & kDesync) && !desync) return;
            if (!started && (input_ack || count || desync)) return defer();
            const auto limit = last_target ? std::max(last_target, frames_have) + kMaxDelay : frames_have;
            if ((count && first + count - 1 > limit) || desync > limit || desync % kDigestEvery) return;
            for (const Change &c : changes)
                if (c.delay < 1 || c.delay > kMaxDelay || c.from > limit) return;
            if (input_ack > limit || !possible_ack(input_ack, changes)) return;
            heard_from(who, from, from_len, their_send, echo, hold, received);
            for (const Change &c : changes) add_change(c.from, c.delay);
            sent.erase(sent.begin(), sent.upper_bound(input_ack));
            for (std::size_t i = 0; i < count; ++i)
                if (first + i > frames_have) frames.emplace(first + i, list[i]);
            while (frames.count(frames_have + 1)) ++frames_have;
            if (flags & kDesync) end("the computers no longer play the same match (from frame " + std::to_string(desync) + ")");
            if (flags & kBye) end("the host left");
            cv.notify_all();
        }
    }

    void check_digests() {
        for (int p = 1; p < cfg.peers; ++p) {
            Peer &c = peers[p];
            if (!c.digest_frame || desync_frame) continue;
            auto it = own_digests.find(c.digest_frame);
            if (it == own_digests.end()) continue;
            if (it->second != c.digest_value) {
                desync_frame = c.digest_frame;
                bye_left = 0;
                end("player computer " + std::to_string(p + 1) + " no longer plays the same match (frame " + std::to_string(desync_frame) + ")");
            }
        }
    }

    void loop() {
        std::vector<std::uint8_t> buffer(2048);
        std::uint32_t last_send = 0, last_log = now_ms();
        while (!quit.load()) {
            fd_set read_set;
            FD_ZERO(&read_set);
            FD_SET(sock, &read_set);
            timeval tv{0, 2000};
            const int ready = select(static_cast<int>(sock) + 1, &read_set, nullptr, nullptr, &tv);
            std::lock_guard<std::mutex> hold(m);
            if (ready > 0) {
                for (int n = 0; n < 64; ++n) {
                    sockaddr_storage from{};
                    socklen_t len = sizeof from;
#ifdef _WIN32
                    u_long pending = 0;
                    if (ioctlsocket(sock, FIONREAD, &pending) != 0 || !pending) { if (n) break; }
#endif
                    const auto got = recvfrom(sock, reinterpret_cast<char *>(buffer.data()), static_cast<int>(buffer.size()), kDontWait, reinterpret_cast<sockaddr *>(&from), &len);
                    if (got < 0) break;  // also when select() announced a packet the system then dropped (a wrong checksum)
                    receive(buffer.data(), static_cast<std::size_t>(got), from, len);
                }
            }
            const std::uint32_t t = now_ms();
            while (!held.empty() && static_cast<std::int32_t>(t - held.front().due) >= 0) {
                send_raw(held.front().peer, held.front().data);
                held.pop_front();
            }
            if ((fresh && t - last_send >= static_cast<std::uint32_t>(kSendEveryMs)) || t - last_send >= static_cast<std::uint32_t>(kKeepAliveMs)) {
                last_send = t;
                send_all();
            }
            if (!is_ended)
                for (int p = 0; p < cfg.peers; ++p) {
                    if (p == cfg.peer || (cfg.host == false && p != 0)) continue;
                    const std::uint32_t limit = static_cast<std::uint32_t>(peers[p].heard ? cfg.timeout_ms : cfg.boot_timeout_ms);
                    const std::uint32_t since = peers[p].heard ? peers[p].heard : started_at;
                    if (t - since > limit) end(p == 0 ? "no answer from the host" : "no answer from player computer " + std::to_string(p + 1));
                }
            if (cfg.host && t - rtt_sampled >= 100) {  // the round trip the delay follows: smoothed over about a second
                rtt_sampled = t;
                const int r = rtt_locked();
                if (r >= 0) {
                    if (rtt_avg < 0) rtt_avg = r;
                    rtt_dev += (std::abs(r - rtt_avg) - rtt_dev) * 0.1;
                    rtt_avg += (r - rtt_avg) * 0.1;
                }
            }
            if (t - last_log > 10000) {
                last_log = t;
                std::fprintf(stderr, "[net] frame %llu, round trip %d ms\n", static_cast<unsigned long long>(frames.empty() ? 0 : frames.rbegin()->first), rtt_locked());
            }
        }
    }

    std::uint32_t started_at = 0;

    int rtt_locked() const {
        int worst = -1;
        for (int p = 0; p < cfg.peers; ++p)
            if (p != cfg.peer && (cfg.host || p == 0)) worst = std::max(worst, peers[p].rtt);
        return worst;
    }
};

PacketTest::PacketTest(const Config &config) { session.impl_ = new Session::Impl(config); }
PacketTest::~PacketTest() {
    delete session.impl_;
    session.impl_ = nullptr;
}
void PacketTest::receive(const std::vector<std::uint8_t> &packet) {
    session.impl_->receive(packet.data(), packet.size(), {}, 0);
}
bool PacketTest::heard() const { return session.impl_->peers[session.impl_->cfg.host ? 1 : 0].heard != 0; }
std::size_t PacketTest::pending() const { return session.impl_->sent.size(); }

bool Session::start(const Config &config, std::string &why) {
#ifdef _WIN32
    static const bool wsa = [] { WSADATA d; return WSAStartup(MAKEWORD(2, 2), &d) == 0; }();
    if (!wsa) { why = "WSAStartup failed"; return false; }
#endif
    auto *s = new Impl(config);
    addrinfo hints{}, *found = nullptr;
    hints.ai_socktype = SOCK_DGRAM;
    if (config.host) {
        s->sock = socket(AF_INET6, SOCK_DGRAM, 0);
        if (s->sock != kNoSocket) {
            int off = 0;
            setsockopt(s->sock, IPPROTO_IPV6, IPV6_V6ONLY, reinterpret_cast<const char *>(&off), sizeof off);
            sockaddr_in6 a{};
            a.sin6_family = AF_INET6;
            a.sin6_addr = in6addr_any;
            a.sin6_port = htons(static_cast<std::uint16_t>(config.port));
            if (bind(s->sock, reinterpret_cast<sockaddr *>(&a), sizeof a) != 0) { close_socket(s->sock); s->sock = kNoSocket; }
        }
        if (s->sock == kNoSocket) {  // no IPv6
            s->sock = socket(AF_INET, SOCK_DGRAM, 0);
            sockaddr_in a{};
            a.sin_family = AF_INET;
            a.sin_addr.s_addr = htonl(INADDR_ANY);
            a.sin_port = htons(static_cast<std::uint16_t>(config.port));
            if (s->sock == kNoSocket || bind(s->sock, reinterpret_cast<sockaddr *>(&a), sizeof a) != 0) {
                why = "cannot listen on UDP port " + std::to_string(config.port) + " (is another game using it?)";
                delete s;
                return false;
            }
        }
    } else {
        const std::string service = std::to_string(config.port);
        if (getaddrinfo(config.address.c_str(), service.c_str(), &hints, &found) != 0 || !found) {
            why = "cannot find the host " + config.address;
            delete s;
            return false;
        }
        s->sock = socket(found->ai_family, SOCK_DGRAM, 0);
        if (s->sock == kNoSocket) { freeaddrinfo(found); why = "cannot open a UDP socket"; delete s; return false; }
        std::memcpy(&s->peers[0].addr, found->ai_addr, found->ai_addrlen);
        s->peers[0].addr_len = static_cast<socklen_t>(found->ai_addrlen);
        s->peers[0].known = true;
        freeaddrinfo(found);
    }
    s->started_at = now_ms();
    std::fprintf(stderr, "[net] %s, player computer %d of %d, ports %s, delay %d frames\n", config.host ? ("hosting on UDP port " + std::to_string(config.port)).c_str() : ("joining " + config.address + ":" + std::to_string(config.port)).c_str(),
                 config.peer + 1, config.peers, [&] { std::string t; for (int p : s->mine) t += (t.empty() ? "" : ",") + std::to_string(p + 1); return t; }().c_str(), config.delay);
    impl_ = s;
    s->thread = std::thread([s] { s->loop(); });
    return true;
}

void Session::stop() {
    if (!impl_) return;
    {
        std::lock_guard<std::mutex> hold(impl_->m);
        impl_->bye_left = 8;  // also carries a difference the host found, which may have ended the session a moment ago
        impl_->fresh = true;
    }
    for (int i = 0; i < 100; ++i) {  // goodbye goes out with the next few packets (and through a test's slow network)
        {
            std::lock_guard<std::mutex> hold(impl_->m);
            if (impl_->bye_left == 0 && impl_->held.empty()) break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    impl_->quit = true;
    if (impl_->thread.joinable()) impl_->thread.join();
    close_socket(impl_->sock);
    delete impl_;
    impl_ = nullptr;
}

Session::~Session() { stop(); }

Wait Session::exchange(std::uint64_t frame, const std::vector<Pad> &local, Frame &out, bool (*cancel)(), std::string &why) {
    Impl &s = *impl_;
    std::unique_lock<std::mutex> hold(s.m);
    // An ended session still plays the frames it has (a host that leaves sends the last ones with its goodbye): the loop below says
    // "ended" only for a frame that is not here.
    if (s.is_ended && !s.frames.count(frame)) { why = s.end_why; return Wait::ended; }
    if (!s.started) {
        s.started = true;
        s.first_frame = frame;
        if (!s.cfg.host) {  // the neutral frames need no host
            for (std::uint64_t f = frame; f < frame + static_cast<std::uint64_t>(s.cfg.delay); ++f) s.frames[f] = s.neutral_frame();
            s.frames_have = frame + static_cast<std::uint64_t>(s.cfg.delay) - 1;
        } else {
            s.merge();  // the first frames need no input
            for (int i = 1; i < s.cfg.peers; ++i) s.peers[i].input_ack = s.newest_frame();
        }
        for (int i = 0; i < s.cfg.peers; ++i) {
            auto &early = s.peers[i].early;
            for (const auto &packet : early)
                s.receive(packet.data.data(), packet.data.size(), packet.from, packet.len, packet.received);
            early.clear();
        }
    }
    std::vector<Pad> mine(s.mine.size());
    for (std::size_t i = 0; i < mine.size(); ++i) {
        if (i < local.size()) mine[i] = local[i];
        mine[i].connected = true;
    }
    if (s.cfg.host) s.merge();
    s.wait_frame = frame;
    ++s.st.frames;
    for (;;) {
        auto it = s.frames.find(frame);
        if (it != s.frames.end()) {
            out = it->second;
            // The players' input of this frame goes `delay` frames ahead, with the delay of this frame: having the frame, this computer
            // has every delay change up to it, like every other computer. A target at or before the last one (the delay went down) is
            // dropped: that frame already has an input.
            const std::uint64_t target = frame + static_cast<std::uint64_t>(s.delay_for(frame));
            if (target > s.last_target) {
                s.last_target = target;
                if (s.cfg.host) {
                    s.peers[0].inputs[target] = mine;
                    s.merge();
                } else {
                    s.sent[target] = mine;
                    s.fresh = true;
                }
            }
            if (s.wait_since) {
                const double waited = now_ms() - s.wait_since;
                ++s.st.waits;
                s.st.wait_ms_total += waited;
                s.st.wait_ms_max = std::max(s.st.wait_ms_max, waited);
            }
            // keep a few seconds of frames for clients that have not confirmed them
            std::uint64_t keep = frame > 600 ? frame - 600 : 0;
            if (s.cfg.host)
                for (int p = 1; p < s.cfg.peers; ++p) keep = std::min(keep, s.peers[p].frames_ack);
            s.frames.erase(s.frames.begin(), s.frames.lower_bound(keep));
            s.wait_since = 0;
            return Wait::ready;
        }
        if (s.is_ended) { why = s.end_why; s.wait_since = 0; return Wait::ended; }
        if (!s.wait_since) s.wait_since = now_ms();
        s.cv.wait_for(hold, std::chrono::milliseconds(10));
        if (!cancel) continue;
        hold.unlock();  // the game's cancel asks the session what it waits for (waiting_for locks too)
        const bool stop = cancel();
        hold.lock();
        if (stop) { why = "stopped"; s.wait_since = 0; return Wait::waiting; }
    }
}

void Session::digest(std::uint64_t frame, std::uint64_t value) {
    if (frame % kDigestEvery) return;
    Impl &s = *impl_;
    std::lock_guard<std::mutex> hold(s.m);
    if (s.cfg.host) {
        s.own_digests[frame] = value;
        while (s.own_digests.size() > 64) s.own_digests.erase(s.own_digests.begin());
        s.check_digests();
    } else {
        s.latest_digest_frame = frame;
        s.latest_digest = value;
    }
}

std::string Session::waiting_for() const {
    if (!impl_) return {};
    const Impl &s = *impl_;
    std::lock_guard<std::mutex> hold(s.m);
    if (!s.wait_since || now_ms() - s.wait_since < 300 || s.is_ended) return {};
    if (!s.cfg.host) return "Waiting for the host...";
    std::string who;
    for (int p = 1; p < s.cfg.peers; ++p) {
        auto it = s.peers[p].inputs.find(s.wait_frame);
        if (s.wait_frame >= s.first_frame + static_cast<std::uint64_t>(s.cfg.delay) && it == s.peers[p].inputs.end())
            who += (who.empty() ? "" : ", ") + std::to_string(p + 1);
    }
    return who.empty() ? std::string() : "Waiting for player computer " + who + "...";
}

int Session::delay() const {
    if (!impl_) return 0;
    std::lock_guard<std::mutex> hold(impl_->m);
    return impl_->delay_for(impl_->wait_frame);
}

int Session::rtt_ms() const {
    if (!impl_) return -1;
    std::lock_guard<std::mutex> hold(impl_->m);
    return impl_->rtt_locked();
}

bool Session::ended(std::string &why) const {
    if (!impl_) return false;
    std::lock_guard<std::mutex> hold(impl_->m);
    if (impl_->is_ended) why = impl_->end_why;
    return impl_->is_ended;
}

std::vector<int> Session::local_ports() const { return impl_ ? impl_->mine : std::vector<int>{}; }

Stats Session::stats() const {
    if (!impl_) return {};
    std::lock_guard<std::mutex> hold(impl_->m);
    Stats st = impl_->st;
    st.delay = impl_->delay_for(impl_->wait_frame);
    return st;
}

#endif

}  // namespace ps2::net
