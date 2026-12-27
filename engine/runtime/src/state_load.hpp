#pragma once

#include "ps2/state.hpp"

#include <functional>
#include <utility>

namespace ps2::state {

// A swap's private copy goes back into the same machine. It must neither drain pending work like a save
// for disk nor reset host state like a load from disk.
struct Backup final : Writer {};
struct Restore final : Reader { using Reader::Reader; };

inline bool undo(const Stream &s) {
    return dynamic_cast<const Backup *>(&s) || dynamic_cast<const Restore *>(&s);
}

// A section can finish reading before a later section (or even the final tag) fails. Leave values that
// the stream cannot restore alone until the whole file has been accepted. Standalone section readers
// still do their fixups at once. The machine is stopped until commit, including the synchronous GS pass.
struct Load : Reader {
    using Reader::Reader;
    std::vector<void (*)()> fixups;
    std::vector<std::function<void()>> pending;
    void commit() {
        // Relinking imports and moving stubs can allocate. Finish both before discarding live queues and callbacks.
        for (auto &apply : fixups) apply();
        for (auto &apply : pending) apply();
    }
};

template <typename F>
void after_load(Stream &s, F apply) {
    if (!s.loading() || undo(s)) return;
    if (auto *load = dynamic_cast<Load *>(&s)) load->pending.emplace_back(std::move(apply));
    else apply();
}

inline void fixup(Stream &s, void (*apply)()) {
    if (!s.loading() || undo(s)) return;
    if (auto *load = dynamic_cast<Load *>(&s)) load->fixups.push_back(apply);
    else apply();
}

}
