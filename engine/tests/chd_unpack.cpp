// No game data: damaged .chd files given to the unpacker (recomp/chdunpack) are refused, or still give the right image; never a crash,
// a hang or a wrong image. tests/test_chd_unpack.py builds this with the sanitizers and runs it on the files of tests/chd_fixtures.py.
//
//     chd_unpack ROUNDS DIR    every NAME.chd of DIR must unpack to the image whose SHA-1 is in NAME.sha1, then ROUNDS damaged copies of each (the same every run)
//     chd_unpack zstd FRAME EXPECTED    one Zstandard frame decodes to the bytes of EXPECTED
#define main chdunpack_main
#include "../recomp/chdunpack/chdunpack.cpp"
#undef main

#include <chrono>
#include <fstream>
#include <iterator>
#include <random>

#include <sys/resource.h>

namespace {

using Bytes = std::vector<uint8_t>;

Bytes load(const fs::path &p) {
    std::ifstream in(p, std::ios::binary);
    return Bytes(std::istreambuf_iterator<char>(in), {});
}

void save(const fs::path &p, const Bytes &b) { std::ofstream(p, std::ios::binary).write((const char *)b.data(), (std::streamsize)b.size()); }

std::string sha1_of(const Bytes &b) {
    Sha1 sha;
    uint8_t digest[20];
    sha.update(b.data(), b.size());
    sha.finish(digest);
    std::string text;
    for (const uint8_t v : digest) {
        char two[3];
        std::snprintf(two, sizeof two, "%02x", v);
        text += two;
    }
    return text;
}

int failed = 0;
void fail(const std::string &what) {
    if (++failed <= 20) std::fprintf(stderr, "FAIL: %s\n", what.c_str());
}

// The numbers of std::mt19937 are the same with every library; its distributions are not, so they are not used.
Bytes damage(const Bytes &good, uint64_t map_offset, bool compressed, std::mt19937 &rnd, std::string &what) {
    Bytes b = good;
    const auto below = [&](size_t n) { return (size_t)rnd() % std::max<size_t>(n, 1); };
    const int kind = (int)below(8);
    size_t lo = 0, hi = b.size();
    if (kind == 0) {
        b.resize(below(b.size()));
        what = "cut to " + std::to_string(b.size()) + " bytes";
        return b;
    }
    if (kind == 1) hi = 124;                                                        // the header
    else if (kind == 2) lo = (size_t)map_offset, hi = std::min(hi, lo + 80);        // the map's header and its Huffman tree
    else if (compressed && kind < 7) lo = 124, hi = (size_t)map_offset;             // the hunks: what the codecs read
    const int count = 1 + (int)below(4);
    static const uint8_t extreme[] = {0, 0xFF, 0x7F, 0x80, 1};
    for (int i = 0; i < count; ++i) {
        const size_t at = lo + below(hi - lo);
        const size_t how = below(3);
        if (how == 0) b[at] ^= (uint8_t)(1u << below(8));
        else if (how == 1) b[at] = (uint8_t)rnd();
        else
            for (size_t k = at, n = 1 + below(8); k < std::min(hi, at + n); ++k) b[k] = extreme[below(5)];
        what += "byte " + std::to_string(at) + " ";
    }
    return b;
}

}  // namespace

int main(int argc, char **argv) {
    if (argc == 4 && !std::strcmp(argv[1], "zstd")) {
        const Bytes frame = load(argv[2]), expect = load(argv[3]);
        Bytes out(expect.size());
        try {
            if (zstd_decode(frame.data(), frame.size(), out.data(), out.size()) != out.size() || out != expect) fail("the frame gave other bytes");
        } catch (const ChdError &e) {
            fail(e.what());
        }
        return failed != 0;
    }
    if (argc != 3) return 2;
    const int rounds = std::atoi(argv[1]);
    const fs::path dir = argv[2], bad = dir / "damaged.tmp", out = dir / "out.tmp";
    std::vector<fs::path> files;
    for (const auto &e : fs::directory_iterator(dir))
        if (e.path().extension() == ".chd") files.push_back(e.path());
    std::sort(files.begin(), files.end());
    if (!files.empty()) {   // in a file as large as a DVD (sparse, so it takes no room) a map of 1.25 GiB would fit: it is refused before it is read
        Bytes b = load(files[0]);
        const uint64_t map_offset = be(b.data() + 40, 8);
        b[map_offset] = 0x50;
        save(bad, b);
        fs::resize_file(bad, 4ull << 30);
        const auto peak = [] {
            rusage use{};
            getrusage(RUSAGE_SELF, &use);
#ifdef __APPLE__
            return (uint64_t)use.ru_maxrss;
#else
            return (uint64_t)use.ru_maxrss * 1024;
#endif
        };
        const uint64_t before = peak();
        try {
            convert(bad, out, 1);
            fail("map of 1.25 GiB in a large file: accepted");
        } catch (const std::exception &) {
        }
        if (peak() - before > (256u << 20)) fail("map of 1.25 GiB in a large file: it was read into memory");
    }
    int refused = 0, same = 0;
    double slowest = 0;
    for (const fs::path &p : files) {
        const std::string name = p.stem().string();
        const Bytes good = load(p), text = load(fs::path(p).replace_extension(".sha1"));
        const std::string expect(text.begin(), text.end());
        for (int jobs : {1, 3}) {
            try {
                convert(p, out, jobs);
                if (sha1_of(load(out)) != expect) fail(name + ": the image differs");
            } catch (const std::exception &e) {
                fail(name + ": " + e.what());
            }
        }
        const uint64_t map_offset = be(good.data() + 40, 8), meta_offset = be(good.data() + 48, 8);
        // Fields that size memory or steer a loop, at their extremes: refused without first asking for the memory.
        struct Case { const char *what; uint64_t at; Bytes bytes; };
        const Bytes self(good.begin() + 48, good.begin() + 56);
        std::vector<Case> cases = {{"image size 2^62", 32, {0x40, 0, 0, 0, 0, 0, 0, 0}}, {"image size 2^64 - 1", 32, Bytes(8, 0xFF)}, {"image size 0", 32, Bytes(8, 0)},
                                   {"image size 15 GiB", 32, {0, 0, 0, 3, 0xC0, 0, 0, 0}},
                                   {"hunks of almost 4 GiB", 56, {0xFF, 0xFF, 0xF0, 0, 0, 0, 8, 0}}, {"track list that leads back to itself", meta_offset + 8, self},
                                   {"track list past the end", 48, {0, 0, 1, 0, 0, 0, 0, 0}}};
        if (good[16]) {
            cases.push_back({"map of 4 GiB", map_offset, Bytes(4, 0xFF)});
            cases.push_back({"map with fields of 255 bits", map_offset + 12, Bytes(3, 0xFF)});
        }
        for (const Case &c : cases) {
            Bytes b = good;
            std::copy(c.bytes.begin(), c.bytes.end(), b.begin() + (ptrdiff_t)c.at);
            save(bad, b);
            fs::remove(out);
            try {
                convert(bad, out, 1);
                fail(name + ", " + c.what + ": accepted");
            } catch (const std::exception &e) {
                if (sentence(e).find("memory") != std::string::npos) fail(name + ", " + c.what + ": ran out of memory");
            }
        }
        std::mt19937 rnd(20261223);
        for (int i = 0; i < rounds; ++i) {
            std::string what;
            save(bad, damage(good, map_offset, good[16] != 0, rnd, what));
            fs::remove(out);
            const auto start = std::chrono::steady_clock::now();
            try {
                convert(bad, out, 1);
                ++same;
                // an uncompressed file carries no checksum, so its data cannot be judged
                if (good[16] && sha1_of(load(out)) != expect) fail(name + ", " + what + ": accepted, and the image is wrong");
            } catch (const std::exception &e) {
                ++refused;
                if (std::strstr(e.what(), "std::") || std::strstr(e.what(), "vector")) fail(name + ", " + what + ": says \"" + e.what() + "\"");
                if (fs::exists(out) || fs::exists(fs::path(out) += ".part")) fail(name + ", " + what + ": an image was left behind");
            }
            slowest = std::max(slowest, std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count());
        }
    }
    std::fprintf(stderr, "chd unpack: %zu files, %d damaged copies refused, %d still right, slowest %.2f s, %d failed\n", files.size(), refused, same, slowest, failed);
    return failed || files.empty();
}
