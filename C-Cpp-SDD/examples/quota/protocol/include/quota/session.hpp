#pragma once

#include "quota/quota.hpp"

#include <string>
#include <string_view>

namespace quota {

enum class Op { query, hold, bad_format, bad_quantity };

struct Command {
    Op op;
    RequestId id{};
    int quantity = 0;
};

// The returned command does not borrow memory from the input.
[[nodiscard]] Command parse(std::string_view line);

class Session final {
public:
    [[nodiscard]] std::string execute(std::string_view line);

private:
    Quota quota_;
};

}  // namespace quota
