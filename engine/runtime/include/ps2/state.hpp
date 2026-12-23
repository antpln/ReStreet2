#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <deque>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

namespace ps2::state {

class Stream {
public:
    explicit Stream(bool saving, bool checking = false) : saving_(saving), checking_(checking) {}
    virtual ~Stream() = default;
    bool saving() const { return saving_; }
    bool loading() const { return !saving_ && !checking_; }
    bool checking() const { return checking_; }
    void set_version(std::uint32_t v) { version_ = v; }
    std::uint32_t version() const { return version_; }
    virtual void bytes(void *data, std::size_t size) = 0;
    // A structural pass reads only control fields into locals. Ordinary bytes (including RAM) are skipped.
    virtual void field(void *data, std::size_t size) { bytes(data, size); }
    // Throws when a load asks for more bytes than the file has left. Called before memory is made for a count from the file, so a
    // damaged count is an error and not gigabytes of zeros.
    virtual void need(std::uint64_t) const {}

    template <typename T>
    void pod(T &v) {
        static_assert(std::is_trivially_copyable_v<T>);
        if constexpr (std::is_same_v<T, bool>) {
            if (!saving()) {
                std::uint8_t bit;
                field(&bit, 1);
                if (bit > 1) throw std::runtime_error("invalid boolean in the state file");
                if (loading()) v = bit != 0;
                return;
            }
        }
        bytes(&v, sizeof v);
    }

    virtual void size(std::size_t &v) {
        std::uint64_t wide = v;
        field(&wide, sizeof wide);
        if (wide > SIZE_MAX) throw std::runtime_error("invalid position in the state file");
        if (loading()) v = static_cast<std::size_t>(wide);
    }

    void tag(const char *name) {
        char text[8] = {};
        std::strncpy(text, name, sizeof text);
        char got[8];
        std::memcpy(got, text, sizeof got);
        field(got, sizeof got);
        if (!saving() && std::memcmp(got, text, sizeof got) != 0) throw std::runtime_error(std::string("state section mismatch at ") + name);
        if (!saving()) check_section(name);
    }

    virtual void check_section(const char *) {}

    std::uint32_t count(std::size_t n) {
        std::uint32_t v = static_cast<std::uint32_t>(n);
        field(&v, sizeof v);
        if (!saving()) need(v);  // each element consumes at least one byte, including nested containers
        return v;
    }

    void str(std::string &s) {
        const std::uint32_t n = count(s.size());
        if (checking()) return bytes(nullptr, n);
        if (loading()) s.resize(n);
        bytes(s.data(), n);
    }

    template <typename T>
    void vec(std::vector<T> &v) {
        static_assert(std::is_trivially_copyable_v<T>);
        const std::uint32_t n = count(v.size());
        if (!saving()) {
            need(static_cast<std::uint64_t>(n) * sizeof(T));
            if (checking()) return bytes(nullptr, static_cast<std::size_t>(n) * sizeof(T));
            v.resize(n);
        }
        bytes(v.data(), static_cast<std::size_t>(n) * sizeof(T));
    }

    template <typename T, typename F>
    void vec(std::vector<T> &v, F each) {
        const std::uint32_t n = count(v.size());
        if (saving()) {
            for (T &item : v) each(item);
            return;
        }
        if (loading()) v.clear();
        for (std::uint32_t i = 0; i < n; ++i) {
            if (checking()) { T item{}; each(item); }
            else each(v.emplace_back());
        }
    }

    template <typename T>
    void deque(std::deque<T> &d) {
        static_assert(std::is_trivially_copyable_v<T>);
        const std::uint32_t n = count(d.size());
        if (!saving()) {
            need(static_cast<std::uint64_t>(n) * sizeof(T));
            if (checking()) return bytes(nullptr, static_cast<std::size_t>(n) * sizeof(T));
            d.assign(n, T{});
        }
        for (T &item : d) pod(item);
    }

    template <typename T, typename F>
    void deque(std::deque<T> &d, F each) {
        const std::uint32_t n = count(d.size());
        if (saving()) {
            for (T &item : d) each(item);
            return;
        }
        if (loading()) d.clear();
        for (std::uint32_t i = 0; i < n; ++i) {
            if (checking()) { T item{}; each(item); }
            else each(d.emplace_back());
        }
    }

    template <typename T>
    void set(std::set<T> &s) {
        static_assert(std::is_trivially_copyable_v<T>);
        const std::uint32_t n = count(s.size());
        if (saving()) {
            for (T item : s) pod(item);
            return;
        }
        need(static_cast<std::uint64_t>(n) * sizeof(T));
        if (checking()) return bytes(nullptr, static_cast<std::size_t>(n) * sizeof(T));
        s.clear();
        for (std::uint32_t i = 0; i < n; ++i) {
            T item{};
            pod(item);
            s.insert(item);
        }
    }

    template <typename K, typename V, typename F>
    void map(std::map<K, V> &m, F each) {
        static_assert(std::is_trivially_copyable_v<K>);
        const std::uint32_t n = count(m.size());
        if (saving()) {
            for (auto &[k, v] : m) {
                K key = k;
                pod(key);
                each(v);
            }
            return;
        }
        if (loading()) m.clear();
        for (std::uint32_t i = 0; i < n; ++i) {
            K key{};
            pod(key);
            if (checking()) { V item{}; each(item); }
            else each(m[key]);
        }
    }

    template <typename K, typename V>
    void map(std::map<K, V> &m) {
        map(m, [this](V &v) { pod(v); });
    }

    template <typename V, typename F>
    void string_map(std::map<std::string, V> &m, F each) {
        const std::uint32_t n = count(m.size());
        if (saving()) {
            for (auto &[k, v] : m) {
                std::string key = k;
                str(key);
                each(v);
            }
            return;
        }
        if (loading()) m.clear();
        for (std::uint32_t i = 0; i < n; ++i) {
            std::string key;
            str(key);
            if (checking()) { V item{}; each(item); }
            else each(m[key]);
        }
    }

private:
    bool saving_, checking_;
    std::uint32_t version_{};
};

class Writer : public Stream {
public:
    Writer() : Stream(true) {}
    void bytes(void *data, std::size_t size) override {
        if (!size) return;
        const auto *p = static_cast<const std::uint8_t *>(data);
        out.insert(out.end(), p, p + size);
    }
    std::vector<std::uint8_t> out;
};

class Reader : public Stream {
public:
    Reader(const std::uint8_t *data, std::size_t size, bool check = false) : Stream(false, check), at_(data), left_(size) {}
    void bytes(void *data, std::size_t size) override {
        field(checking() ? nullptr : data, size);
    }
    void field(void *data, std::size_t size) override {
        need(size);
        if (!size) return;
        if (data) std::memcpy(data, at_, size);
        at_ += size;
        left_ -= size;
    }
    void need(std::uint64_t size) const override {
        if (size > left_) throw std::runtime_error("state file is truncated or has an invalid count");
    }
    std::size_t remaining() const { return left_; }
    const std::uint8_t *current() const { return at_; }

private:
    const std::uint8_t *at_;
    std::size_t left_;
};

}
