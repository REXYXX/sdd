#include "quota/quota.hpp"

namespace quota {

Result Quota::hold(RequestId id, int quantity) noexcept {
    if (quantity < 1 || quantity > capacity) {
        return {Status::bad_quantity, std::nullopt};
    }

    // A repeat must return its original snapshot even if no slots remain.
    for (std::size_t i = 0; i < used_; ++i) {
        const auto& record = records_[i];
        if (record.id == id) {
            if (record.quantity != quantity) {
                return {Status::conflict, std::nullopt};
            }
            return {Status::ok, record.snapshot};
        }
    }

    if (quantity > remaining_) {
        return {Status::shortfall, std::nullopt};
    }
    remaining_ -= quantity;
    records_[used_++] = {id, quantity, remaining_};
    return {Status::ok, remaining_};
}

}  // namespace quota
