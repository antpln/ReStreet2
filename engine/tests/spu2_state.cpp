// No game data: the sound chip's part of a save state (spu2::state()). A good one loads back to the same bytes; a damaged one whose
// sound memory has another size is refused and leaves the memory whole (everything indexes it with a mask and no other check), and
// positions outside their buffers come back inside. Build: ninja ps2spu2statetest
#include "iop/iop.hpp"
#include "iop/spu2.hpp"
#include "ps2/state.hpp"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <vector>

namespace {

int failed = 0;
void check(bool ok, const char *what) {
    if (ok) return;
    ++failed;
    std::fprintf(stderr, "FAIL: %s\n", what);
}

class Memory : public ps2::state::Stream {
public:
    Memory(bool saving, std::vector<std::uint8_t> &data) : Stream(saving), data_(data) {}
    void bytes(void *p, std::size_t n) override {
        if (saving()) {
            const auto *from = static_cast<const std::uint8_t *>(p);
            data_.insert(data_.end(), from, from + n);
            return;
        }
        if (n > data_.size() - at_) throw std::runtime_error("short state");
        if (n) std::memcpy(p, data_.data() + at_, n);
        at_ += n;
    }

private:
    std::vector<std::uint8_t> &data_;
    std::size_t at_ = 0;
};

std::vector<std::uint8_t> save() {
    std::vector<std::uint8_t> out;
    Memory s(true, out);
    ps2::iop::spu2::state(s);
    return out;
}

bool load(std::vector<std::uint8_t> data) {
    Memory s(false, data);
    try {
        ps2::iop::spu2::state(s);
    } catch (const std::exception &) {
        return false;
    }
    return true;
}

void reg(std::uint32_t offset, std::uint32_t value) { ps2::iop::spu2::write(0x1F900000u + offset, value, 2); }

}  // namespace

int main() {
    ps2::iop::reset();
    reg(0x1A8, 0xF);  // the transfer address: the last word of the sound memory
    reg(0x1AA, 0xFFFF);
    reg(0x1AC, 0x1234);
    reg(0x1A8, 0xF);
    reg(0x1AA, 0xFFFF);
    const std::vector<std::uint8_t> good = save();
    check(load(good) && save() == good, "a good state loads back to the same bytes");

    constexpr std::size_t kCount = 8;  // behind the section's tag
    std::uint32_t words;
    std::memcpy(&words, good.data() + kCount, 4);
    for (const std::uint32_t wrong : {0u, 16u, words - 1, words + 1, 0xFFFFFFFFu}) {
        std::vector<std::uint8_t> bad = good;
        std::memcpy(bad.data() + kCount, &wrong, 4);
        check(!load(bad), "another size of the sound memory is refused");
    }
    check(ps2::iop::spu2::ram()[words - 1] == 0x1234, "a refused state leaves the sound memory whole");

    // core 0's transfer address is 0xFFFFF in the good state and nowhere else in it: find it and send it outside
    std::vector<std::uint8_t> far = good;
    const std::uint32_t last = words - 1, outside = 0x7FFFFFFFu;
    bool found = false;
    for (std::size_t at = kCount + 4 + words * 2; at + 4 <= far.size() && !found; ++at)
        if (std::memcmp(far.data() + at, &last, 4) == 0) {
            std::memcpy(far.data() + at, &outside, 4);
            found = true;
        }
    check(found && load(far), "the state with a far transfer address loads");
    reg(0x1AC, 0x4321);  // written at the transfer address
    check(ps2::iop::spu2::ram()[words - 1] == 0x4321, "the transfer address stays inside the sound memory");

    std::printf("spu2 state: %d failed\n", failed);
    return failed ? 1 : 0;
}
