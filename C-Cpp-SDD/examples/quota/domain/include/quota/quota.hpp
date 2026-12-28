#pragma once

#include <array>
#include <cstddef>
#include <optional>

namespace quota {

// The protocol validates the two characters. Records own both bytes.
using RequestId = std::array<char, 2>;

enum class Status { ok, bad_quantity, shortfall, conflict };

struct Result {
    Status status;
    std::optional<int> remaining;  // Only successful requests carry a snapshot.
};

class Quota final {
public:
    static constexpr int capacity = 5;
    Quota() = default;
    Quota(const Quota&) = delete;
    Quota& operator=(const Quota&) = delete;
    Quota(Quota&&) = delete;
    Quota& operator=(Quota&&) = delete;

    [[nodiscard]] int left() const noexcept { return remaining_; }
    [[nodiscard]] Result hold(RequestId id, int quantity) noexcept;

private:
    struct Record {
        RequestId id;
        int quantity;
        int snapshot;
    };

    // Each new success consumes at least one slot, and slots are never released.
    std::array<Record, capacity> records_{};
    std::size_t used_ = 0;
    int remaining_ = capacity;
};

}  // namespace quota
