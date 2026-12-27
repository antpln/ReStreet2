// A second save cannot see work that is absent from the file. Check what the running machine observes after a failed swap.
#include "gs/gif.hpp"
#include "gs/gs.hpp"
#include "hw.hpp"
#include "iop/kernel.hpp"
#include "iop/sif.hpp"
#include "iop/sio2.hpp"
#include "kernel.hpp"
#include "ps2/memory.hpp"
#include "ps2/os.hpp"
#include "ps2/state.hpp"
#include "ps2/system.hpp"
#include "ps2/vu_ops.hpp"
#include "vif.hpp"
#include "vu_micro.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>

namespace {
namespace fs = std::filesystem;
namespace iop = ps2::iop;
namespace sif = ps2::sif;
namespace sio2 = ps2::iop::sio2;
int failed = 0;
void check(bool ok, const char *what) {
    if (!ok) { ++failed; std::fprintf(stderr, "FAIL: %s\n", what); }
}

constexpr std::uint32_t kPacket = 0x120000, kList = 0x121000, kRecv = 0x122000, kMarker = 0x123000;
constexpr std::uint32_t kExtra = 0x12345678, kAbsent = 0x12345679;
bool server(std::uint32_t, std::uint32_t, std::uint32_t, std::uint32_t, std::uint32_t) { return false; }

std::uint32_t send(std::uint32_t dst, std::uint32_t command, std::uint32_t arg, std::uint32_t sid = 0) {
    const std::uint32_t packet[10] = {40, 0, command, 0, arg, 0, 0, 0, sid, 0};
    const std::uint32_t list[4] = {kPacket, dst, sizeof packet, 0};
    std::memcpy(ps2::g_ram + kPacket, packet, sizeof packet);
    std::memcpy(ps2::g_ram + kList, list, sizeof list);
    return sif::set_dma(kList, 1);
}

void advance(std::int64_t cycles) {
    ps2::set_budget(ps2::g_cpu, cycles);
    ps2::g_cpu.budget = 0;
    sif::pump();
}

// Link a synthetic timrman import table without starting a guest thread.
std::uint32_t timer_imports() {
    std::vector<std::uint8_t> elf(0x200);
    const auto put = [&](unsigned at, auto v) { std::memcpy(elf.data() + at, &v, sizeof v); };
    std::memcpy(elf.data(), "\177ELF\1\1\1", 7);
    put(16, std::uint16_t{0xFF80}); put(18, std::uint16_t{8}); put(20, 1u);
    put(28, 52u); put(40, std::uint16_t{52}); put(42, std::uint16_t{32}); put(44, std::uint16_t{2});
    put(52, 0x70000080u); put(56, 0x80u);
    put(84, 1u); put(88, 0x100u); put(100, 0x100u); put(104, 0x100u);
    put(0x100, 0x41E00000u); put(0x108, 0x101u);
    std::memcpy(elf.data() + 0x10C, "timrman", 7);
    for (unsigned n = 4; n <= 23; ++n) {
        put(0x114 + (n - 4) * 8, 0x03E00008u);
        put(0x118 + (n - 4) * 8, 0x24000000u | n);
    }
    const int id = iop::link_module(elf, "timer.irx");
    return iop::kernel::modules().at(id).base + 0x14;
}

void missing_server(const std::string &path) {
    sif::register_hle_server(kExtra, server);
    if (!ps2::save_state(path)) { check(false, "save with an extra HLE server"); return; }
    // A real IOP reset removes the extra server. The intact file passes the structural check and fails in SIF.
    send(0, 0x80000003u, 0);
    const auto imports = timer_imports();
    const auto timer = [&](unsigned n, unsigned a, unsigned b = 0, unsigned c = 0) {
        iop::Cpu cpu{};
        cpu.r[4] = a; cpu.r[5] = b; cpu.r[6] = c;
        iop::call_hle(cpu, iop::ram32(imports + (n - 4) * 8) & 0x03FFFFFFu);
        return cpu.r[2];
    };
    const auto id = timer(4, 1, 32, 1);
    timer(22, id, 1);
    timer(11, id, 16);
    timer(7, id, 0x10);
    iop::run(8192);
    const auto ticks = timer(10, id);
    check(ticks > 16, "the timer has passed its compare value");
    // A module patched an import after linking it. An undo must not link the word a second time.
    const auto patch = iop::ram32(imports + 8);
    iop::set_ram32(imports, patch);
    send(0x1E000, 0x80000002u, kRecv);
    send(0x1E000, 0x80000009u, 0, kAbsent);
    advance(4 * ps2::kEeClock + 1);
    check(ps2::ld32(kRecv + 8) == 0x80000008u, "the first bind timed out");
    sif::packet_processed();
    ps2::st32(kRecv + 8, 0);
    const auto dma = send(0x40000, 0, 0);
    check(!(sif::get_reg(4) & 0x70000) && sif::dma_stat(dma) == 0, "boot and DMA are in progress");

    // Map the large motor to the first byte, then turn it on.
    sio2::write(0x1F808200, (4 << 8) | (4 << 18));
    sio2::write(0x1F808204, (4 << 8) | (4 << 18));
    for (int v : {1, 0x4D, 0, 1, 1, 0x42, 0, 55}) sio2::write(0x1F808260, v);
    check(sio2::rumble(0) == 55 << 8, "pad motor is running");

    ps2::gs::signal(0x61, 0);
    ps2::gs::signal(0x61, 0);
    // A PATH1 LABEL, still waiting for its delivery fence.
    const std::uint64_t label[] = {0x1000000000008001ull, 0xE, 0xFFFFFFFF00001234ull, 0x62};
    ps2::gif::transfer(1, reinterpret_cast<const std::uint8_t *>(label), 2);
    // Double-buffered VIF1 holds MSCAL until the next flush. A checkpoint must not run this program.
    const std::uint32_t program[] = {0x8000033Cu, 0x400002FFu, 0x8000033Cu, 0x000002FFu};
    std::memcpy(ps2::g_vu1_code, program, sizeof program);
    ps2::vu::code_changed(1);
    const std::uint32_t commands[] = {0x02000100, 0x03000000, 0x04000007, 0x14000000};
    ps2::vif::transfer_words(1, commands, 4);
    const auto itop = ps2::vu::itop();
    ps2::st32(kMarker, 42);
    bool lost = true;
    check(!ps2::swap_state(path, &lost) && !lost && ps2::ld32(kMarker) == 42, "a missing server refuses the swap and restores RAM");
    check(!(sif::get_reg(4) & 0x70000), "the IOP is still booting");
    check(sif::dma_stat(dma) == 0, "the same DMA is still busy");
    check(sio2::rumble(0) == 55 << 8, "the pad motor is still running");
    check(timer(10, id) == ticks, "the timer did not restart");
    check(timer(8, id) & 0x800u, "the unread compare flag is still set");
    check(iop::ram32(imports) == patch, "the running module kept its patched import");
    check((ps2::hw::read64(0x12001080) >> 32) == 0, "taking the undo copy did not deliver LABEL early");
    ps2::gif::deliver_path1_before(UINT32_MAX / 2);
    check((ps2::hw::read64(0x12001080) >> 32) == 0x1234, "LABEL is still waiting at the fence");
    check(ps2::vu::itop() == itop, "the checkpoint did not run a deferred MSCAL");
    ps2::vif::flush(1);
    check(ps2::vu::itop() == 7, "the deferred program runs at the flush");
    const auto first = ps2::scheduled_at(ps2::hw::kEventGsFinish);
    advance(1);
    ps2::gs::raise_finish();
    check(ps2::scheduled_at(ps2::hw::kEventGsFinish) == first + 1, "the second FINISH follows the first");
    send(0x1E000, 0x80000009u, 0, kAbsent);
    advance(ps2::kEeClock / 60 + 1);
    check(ps2::ld32(kRecv + 8) == 0x80000008u, "a repeated bind still takes one frame");

    bool ee_called = false, iop_called = false;
    ps2::schedule(ps2::hw::kEventIop, ps2::now(), [&] { ee_called = true; });
    iop::kernel::schedule(iop::kernel::now() + 100, [&] { iop_called = true; });
    check(!ps2::swap_state(path, &lost) && !lost && ps2::ld32(kMarker) == 42, "a live callback that cannot be saved is safe too");
    ps2::preempt(ps2::g_cpu);
    check(ee_called && iop_called, "the original EE and IOP callbacks still run");
}

// Version 8 used to skip the structural pass. Make it from a v10 file by writing the two sections whose layouts changed.
void past_servers(const fs::path &file) {
    const auto path = ps2::os::utf8(file);
    ps2::write_states_as(10);
    const bool saved = ps2::save_state(path);
    ps2::write_states_as(0);
    if (!saved) { check(false, "save version 10"); return; }
    std::ifstream in(file, std::ios::binary | std::ios::ate);
    if (in.tellg() < 12) { check(false, "open version 10 state"); return; }
    std::vector<std::uint8_t> data(static_cast<std::size_t>(in.tellg()));
    in.seekg(0);
    if (!in.read(reinterpret_cast<char *>(data.data()), data.size())) { check(false, "read version 10 state"); return; }
    in.close();
    const std::uint32_t version = 8;
    std::memcpy(data.data() + 8, &version, 4);
    const auto replace = [&](const char *name, const char *next, auto write) {
        ps2::state::Writer w;
        w.set_version(version);
        write(w);
        char tag[8] = {}, following[8] = {};
        std::memcpy(tag, name, std::strlen(name));
        std::memcpy(following, next, std::strlen(next));
        const auto first = std::search(data.begin(), data.end(), tag, tag + 8);
        const auto last = std::search(first, data.end(), following, following + 8);
        if (last == data.end()) return false;
        data.insert(data.erase(first, last), w.out.begin(), w.out.end());
        return true;
    };
    if (!replace("eekern", "eehw", ps2::kernel::state) || !replace("gs", "gif", ps2::gs::state)) {
        check(false, "locate version 10 sections");
        return;
    }
    const auto write = [&] {
        std::ofstream out(file, std::ios::binary);
        out.write(reinterpret_cast<const char *>(data.data()), data.size());
        out.close();
        check(bool(out), "write the test state");
    };
    write();
    check(ps2::swap_state(path), "the original version 8 state loads");
    sif::register_hle_server(kExtra, server);
    const auto dma = send(0x40000, 0, 0);
    bool lost = true;
    const std::uint32_t unsupported = UINT32_MAX;
    std::memcpy(data.data() + 8, &unsupported, 4);
    write();
    check(!ps2::swap_state(path, &lost) && !lost && sif::dma_stat(dma) == 0, "another version leaves DMA busy");
    std::memcpy(data.data() + 8, &version, 4);
    write();
    fs::resize_file(file, data.size() - 9);
    check(!ps2::swap_state(path, &lost) && !lost && sif::dma_stat(dma) == 0, "a cut in SIF leaves DMA busy");
    // The bad tail used to fail only after SIF replaced the server map with one that lacks the live server.
    data.push_back(1);
    data.insert(data.end(), {'e', 'n', 'd', 0, 0, 0, 0, 0});
    write();
    check(!ps2::swap_state(path, &lost) && !lost, "a bad tail cannot take away a live HLE server needed by undo");
    send(0x1E000, 0x80000002u, kRecv);
    send(0x1E000, 0x80000009u, 0, kExtra);
    check(ps2::ld32(kRecv + 36) == (kExtra ^ 0xACACACACu), "the live HLE server still answers a bind");
}
}

int main() {
    ps2::boot(0x00100000u, {});
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const auto file = fs::temp_directory_path() / ("ps2-state-undo-" + std::to_string(stamp) + ".state");
    missing_server(ps2::os::utf8(file));
    ps2::iop::reset();
    past_servers(file);
    std::error_code error;
    fs::remove(file, error);
    std::printf("state undo: %d failed\n", failed);
    return failed ? 1 : 0;
}
