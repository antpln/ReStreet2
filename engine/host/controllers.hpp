#pragma once
// Controller names and player assignments, tested without SDL in tests/test_controllers.py.
#include <array>
#include <cctype>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace controllers {

constexpr int kPlayers = 4;

// Valve's Linux virtual gamepad has its own USB ID. The built-in Deck
// controller (28de:1205) and real Xbox pads are direct input devices.
constexpr bool steam_virtual(std::uint16_t vendor, std::uint16_t product) {
    return vendor == 0x28de && product == 0x11ff;
}

enum class Source { automatic, steam, direct, mixed };

inline Source input_source(const std::string &name) {
    if (name == "steam") return Source::steam;
    if (name == "direct") return Source::direct;
    if (name == "mixed") return Source::mixed;
    return Source::automatic;
}

constexpr bool accepts(Source mode, bool steam_available, bool is_steam) {
    if (mode == Source::mixed) return true;
    const bool use_steam = mode == Source::steam || (mode == Source::automatic && steam_available);
    return use_steam == is_steam;
}

enum class Family { playstation, xbox, nintendo, steam, keyboard, other };

struct Model {
    Family family;
    std::string name;
};

// `type` is SDL_GameControllerType as a number; USB / Bluetooth vendor and product decide first, because SDL 2 has no type for the newer ones.
inline Model identify(std::uint16_t vendor, std::uint16_t product, int type, const std::string &name) {
    using F = Family;
    struct Known {
        std::uint16_t vendor, product;
        F family;
        const char *name;
    };
    static const Known known[] = {
        {0x054C, 0x0268, F::playstation, "PS3 DualShock 3"},   {0x054C, 0x05C4, F::playstation, "PS4 DualShock 4"},
        {0x054C, 0x09CC, F::playstation, "PS4 DualShock 4"},   {0x054C, 0x0BA0, F::playstation, "PS4 DualShock 4"},
        {0x054C, 0x0CE6, F::playstation, "PS5 DualSense"},     {0x054C, 0x0DF2, F::playstation, "PS5 DualSense Edge"},
        {0x045E, 0x028E, F::xbox, "Xbox 360"},                 {0x045E, 0x0719, F::xbox, "Xbox 360 wireless"},
        {0x045E, 0x02D1, F::xbox, "Xbox One"},                 {0x045E, 0x02DD, F::xbox, "Xbox One"},
        {0x045E, 0x02EA, F::xbox, "Xbox One S"},               {0x045E, 0x02E0, F::xbox, "Xbox One S"},
        {0x045E, 0x02FD, F::xbox, "Xbox One S"},               {0x045E, 0x02E3, F::xbox, "Xbox Elite"},
        {0x045E, 0x0B00, F::xbox, "Xbox Elite 2"},             {0x045E, 0x0B05, F::xbox, "Xbox Elite 2"},
        {0x045E, 0x0B22, F::xbox, "Xbox Elite 2"},             {0x045E, 0x0B12, F::xbox, "Xbox Series X|S"},
        {0x045E, 0x0B13, F::xbox, "Xbox Series X|S"},          {0x057E, 0x2006, F::nintendo, "Switch Joy-Con (left)"},
        {0x057E, 0x2007, F::nintendo, "Switch Joy-Con (right)"}, {0x057E, 0x2008, F::nintendo, "Switch Joy-Con pair"},
        {0x057E, 0x2009, F::nintendo, "Switch Pro"},           {0x057E, 0x200E, F::nintendo, "Switch Joy-Con grip"},
        {0x057E, 0x2066, F::nintendo, "Switch 2 Joy-Con (right)"}, {0x057E, 0x2067, F::nintendo, "Switch 2 Joy-Con (left)"},
        {0x057E, 0x2068, F::nintendo, "Switch 2 Joy-Con pair"}, {0x057E, 0x2069, F::nintendo, "Switch 2 Pro"},
        {0x057E, 0x2073, F::nintendo, "Switch 2 GameCube"},    {0x28DE, 0x1102, F::steam, "Steam Controller"},
        {0x28DE, 0x1142, F::steam, "Steam Controller"},        {0x28DE, 0x1205, F::steam, "Steam Deck"},
        {0x28DE, 0x11FF, F::steam, "Steam Input"},
    };
    for (const Known &k : known)
        if (k.vendor == vendor && k.product == product) return {k.family, k.name};
    switch (type) {  // SDL_GameControllerType: other makers' copies of these controllers
    case 1: return {F::xbox, "Xbox 360 type"};
    case 2: return {F::xbox, "Xbox One type"};
    case 3: return {F::playstation, "PS3 type"};
    case 4: return {F::playstation, "PS4 type"};
    case 5: return {F::nintendo, "Switch Pro type"};
    case 7: return {F::playstation, "PS5 type"};
    case 11: return {F::nintendo, "Switch Joy-Con (left)"};
    case 12: return {F::nintendo, "Switch Joy-Con (right)"};
    case 13: return {F::nintendo, "Switch Joy-Con pair"};
    default: break;
    }
    const F family = vendor == 0x054C ? F::playstation : vendor == 0x045E ? F::xbox : vendor == 0x057E ? F::nintendo : F::other;
    return {family, name.empty() ? "Controller" : name};
}

// what the bottom and the right button are called on it: they are Cross and Circle for the game
inline const char *bottom_button(Family f) { return f == Family::playstation ? "Cross" : f == Family::nintendo ? "B" : f == Family::keyboard ? "Enter" : "A"; }
inline const char *right_button(Family f) { return f == Family::playstation ? "Circle" : f == Family::nintendo ? "A" : f == Family::keyboard ? "Backspace" : "B"; }
inline const char *start_button(Family f) {
    return f == Family::playstation ? "Options" : f == Family::nintendo ? "+" : f == Family::xbox || f == Family::steam ? "Menu" : "Start";
}

// The players' colours in the game: red, blue, yellow, green.
struct Color {
    std::uint8_t r, g, b;
};
inline Color player_color(int player) {
    static const Color colors[kPlayers] = {{226, 60, 52}, {64, 150, 235}, {236, 196, 50}, {90, 200, 70}};
    return colors[player >= 0 && player < kPlayers ? player : 0];
}

// SDL can report a Bluetooth address with colons on one transport and dashes on another.
// Only fold complete addresses. Other serial numbers are opaque and can be case-sensitive.
inline std::string device_key(std::string key) {
    const auto space = key.find(' ');
    if (space == std::string::npos || key.size() - space != 18) return key;
    const char separator = key[space + 3];
    if (separator != '-' && separator != ':') return key;
    for (std::size_t i = 0; i < 17; ++i) {
        const char c = key[space + 1 + i];
        if (i % 3 == 2 ? c != separator : !std::isxdigit(static_cast<unsigned char>(c))) return key;
    }
    for (std::size_t i = space + 1; i < key.size(); ++i) {
        char &c = key[i];
        if (c == '-') c = ':';
        if (c >= 'A' && c <= 'F') c += 'a' - 'A';
    }
    return key;
}

// The seats. A device has an id (its connection) and a key (the controller itself, the same when it comes back).
class Seats {
public:
    struct Device {
        int id;
        std::string key;
        int player;  // -1: connected but not playing
    };
    int first = 0, limit = kPlayers;  // controllers take the seats first .. limit - 1 by themselves
    std::array<std::string, kPlayers> remembered;

    int preferred(const std::string &key) const {
        for (const auto *seats : {&disconnected_, &remembered})
            for (int p = 0; p < limit; ++p)
                if (!key.empty() && (*seats)[p] == key && at(p) < 0) return p;
        return -1;
    }
    int add(int id, const std::string &raw_key) {
        if (const Device *d = find(id)) return d->player;
        const std::string key = device_key(raw_key);
        int seat = preferred(key);
        if (seat < 0) seat = free_seat();
        if (seat >= 0) disconnected_[seat].clear();
        devices_.push_back({id, key, seat});
        return seat;
    }
    void remove(int id) {
        for (std::size_t i = 0; i < devices_.size(); ++i)
            if (devices_[i].id == id) {
                const Device &d = devices_[i];
                if (d.player >= 0) disconnected_[d.player] = d.key;
                devices_.erase(devices_.begin() + static_cast<std::ptrdiff_t>(i));
                return;
            }
    }
    // takes the first free seat; false when it has one already or none is free
    bool join(int id) {
        Device *d = find(id);
        if (!d || d->player >= 0) return false;
        for (int p = 0; p < limit && d->player < 0; ++p)  // (a player who asks may have the keyboard's seat too)
            if (p >= first && at(p) < 0) d->player = p;
        for (int p = 0; p < limit && d->player < 0; ++p)
            if (at(p) < 0) d->player = p;
        remember();
        return d->player >= 0;
    }
    bool leave(int id) {
        Device *d = find(id);
        if (!d || d->player < 0) return false;
        remembered[d->player].clear();
        d->player = -1;
        remember();
        return true;
    }
    // one seat up or down; whoever sits there changes places
    bool move(int id, int step) {
        Device *d = find(id);
        if (!d || d->player < 0) return false;
        const int to = d->player + step;
        if (to < 0 || to >= limit) return false;
        const int other = at(to), from = d->player;
        if (Device *o = find(other)) o->player = from;
        else remembered[from].clear();
        d->player = to;
        remember();
        return true;
    }
    int at(int player) const {  // the id of the device on a seat, -1: nobody
        for (const Device &d : devices_)
            if (d.player == player) return d.id;
        return -1;
    }
    int player(int id) const {
        for (const Device &d : devices_)
            if (d.id == id) return d.player;
        return -1;
    }
    const std::vector<Device> &devices() const { return devices_; }

    std::string text() const {
        std::string t;
        for (int p = 0; p < kPlayers; ++p)
            if (!remembered[p].empty()) t += "player" + std::to_string(p + 1) + " = " + remembered[p] + "\n";
        return t;
    }
    // Return the keyboard seat. Only an explicit zero disables it, so a damaged file stays playable.
    int read(const std::string &text) {
        int keyboard = 0;
        std::size_t at = 0;
        while (at < text.size()) {
            std::size_t end = text.find('\n', at);
            if (end == std::string::npos) end = text.size();
            std::string line = text.substr(at, end - at);
            at = end + 1;
            if (!line.empty() && line.back() == '\r') line.pop_back();
            constexpr char prefix[] = "keyboard = ";
            if (first == 0 && line.starts_with(prefix)) {
                const auto digit = line.find_first_not_of(" \t", sizeof(prefix) - 1);
                if (digit != std::string::npos && line[digit] >= '0' && line[digit] <= '0' + limit &&
                    line.find_first_not_of(" \t", digit + 1) == std::string::npos)
                    keyboard = line[digit] - '1';
            }
            if (line.compare(0, 6, "player") == 0 && line.size() > 10 && line[6] >= '1' && line[6] <= '4' && line.compare(7, 3, " = ") == 0)
                remembered[line[6] - '1'] = device_key(line.substr(10));
        }
        return keyboard;
    }

private:
    std::vector<Device> devices_;
    std::array<std::string, kPlayers> disconnected_;  // reconnects this session, never written to disk
    Device *find(int id) {
        for (Device &d : devices_)
            if (d.id == id) return &d;
        return nullptr;
    }
    int free_seat() const {
        for (int p = first; p < limit; ++p)
            if (at(p) < 0) return p;
        return -1;
    }
    void remember() {
        for (const Device &d : devices_)
            if (d.player >= 0) {
                disconnected_[d.player].clear();
                remembered[d.player] = d.key;
            }
    }
};

}  // namespace controllers
