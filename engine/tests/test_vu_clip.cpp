// vclip_value (the CLIP of the compiled VU programs, vector instructions) against clip_value (the scalar rule) - no game needed.
// Build and run: clang++ -O2 -msse4.1 -std=gnu++20 -Iruntime/include tests/test_vu_clip.cpp -o /tmp/vuclip && /tmp/vuclip
// Every 32-bit pattern as lane x (with its negation in y and the next pattern in z) against six limits, shared between the processors (two
// minutes of work for one), while one thread tries random registers with random and edge limits. Prints PASS or the first difference.
#include "ps2/vu_ops.hpp"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <random>
#include <thread>
#include <vector>

using namespace ps2;

// Under the sanitizers every 67th pattern (an odd step, so all the low bits change; each exponent still gets over 100,000 patterns): the values are
// compared in full by the normal build, and every pattern runs the same few lines, which is what the sanitizers look at.
// Only x86 has the vector form: elsewhere vclip_value calls clip_value, and this test compares it with itself.
#ifdef PS2_SANITIZED
static constexpr std::uint64_t kStep = 67;
#else
static constexpr std::uint64_t kStep = 1;
#endif

static bool check(const Reg128 &s, std::uint32_t w, std::uint32_t before) {
    Vu0Regs r{};
    r.clip = before;
    const std::uint32_t a = vuops::clip_value(r, s, w), b = vuops::vclip_value(r, s, w);
    if (a == b) return true;
    std::printf("FAIL: %08X %08X %08X w %08X: scalar %06X vector %06X\n", s.w[0], s.w[1], s.w[2], w, a, b);
    return false;
}

int main(int argc, char **argv) {
    const bool quick = argc > 1 && argv[1][0] == 'q';  // "quick": the random part only
    static const std::uint32_t edges[] = {0x00000000, 0x80000000, 0x00000001, 0x807FFFFF, 0x00800000, 0x80800000, 0x3F800000, 0xBF800000,
                                          0x3F800001, 0x3F7FFFFF, 0x7F7FFFFF, 0xFF7FFFFF, 0x7F800000, 0xFF800000, 0x7FFFFFFF, 0xFFFFFFFF,
                                          0x7FC00000, 0x40000000, 0xC0000000, 0x00400000, 0x4B000000, 0x0F000000};
    static const std::uint32_t limits[] = {0x00000000, 0x007FFFFF, 0x3F800000, 0xBF800001, 0x7F7FFFFF, 0xFFFFFFFF};
    std::atomic<bool> failed{false};
    // One piece is one limit with 2^24 / kStep patterns; a piece starts where the one before it stopped, so none is left out.
    constexpr std::uint64_t kPatterns = 0xFFFFFFFFu / kStep + 1u, kPiece = (1u << 24) / kStep + 1u, kPieces = (kPatterns + kPiece - 1u) / kPiece;
    std::atomic<std::uint64_t> next{0};
    const auto patterns = [&] {
        for (std::uint64_t n; !failed && (n = next++) < kPieces * std::size(limits);) {
            const std::uint32_t w = limits[n / kPieces];
            const std::uint64_t first = n % kPieces * kPiece, end = std::min(first + kPiece, kPatterns);
            for (std::uint64_t i = first; i < end; ++i) {
                const std::uint32_t x = static_cast<std::uint32_t>(i * kStep);
                Reg128 s{};
                s.w[0] = x;
                s.w[1] = x ^ 0x80000000u;
                s.w[2] = x + 1u;
                s.w[3] = ~x;
                if (!check(s, w, x & 0xFFFFFFu)) { failed = true; return; }
            }
        }
    };
    const auto random = [&] {
        std::mt19937 rng(7);
        for (int i = 0; i < 50000000 && !failed; ++i) {
            Reg128 s{};
            for (int k = 0; k < 4; ++k) s.w[k] = (rng() & 3) ? rng() : edges[rng() % (sizeof edges / sizeof edges[0])];
            const std::uint32_t w = (rng() & 1) ? rng() : (rng() & 1) ? s.w[rng() % 3] : edges[rng() % (sizeof edges / sizeof edges[0])];
            if (!check(s, w, rng())) { failed = true; return; }
        }
    };
    std::vector<std::thread> threads;
    threads.emplace_back(random);
    if (!quick)
        for (unsigned k = std::max(1u, std::thread::hardware_concurrency()); k > 0; --k) threads.emplace_back(patterns);
    for (std::thread &t : threads) t.join();
    if (failed) return 1;
    std::puts("PASS: vclip_value equals clip_value");
    return 0;
}
