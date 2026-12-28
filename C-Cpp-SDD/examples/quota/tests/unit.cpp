#include "quota/quota.hpp"
#include "quota/session.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <string_view>

namespace {
using namespace quota;

// Do not use assert here: it can disappear in a Release build.
#define CHECK(expr) do { if (!(expr)) throw std::runtime_error( \
    std::string{"line "} + std::to_string(__LINE__) + ": " #expr); } while (false)

constexpr RequestId a{'A', '1'};
constexpr RequestId b{'B', '2'};

void success(Result result, int snapshot) {
    CHECK(result.status == Status::ok);
    CHECK(result.remaining == snapshot);
}

void failure(Result result, Status expected) {
    CHECK(result.status == expected);
    CHECK(!result.remaining.has_value());
}

void U01_R01() {
    const Quota q;
    CHECK(q.left() == 5);
    CHECK(q.left() == 5);
}

void U02_R01() {
    Quota first, second;
    success(first.hold(a, 2), 3);
    success(second.hold(a, 1), 4);
    CHECK(first.left() == 3 && second.left() == 4);
}

void U03_R02() {
    Quota q;
    success(q.hold(a, 1), 4);
    CHECK(q.left() == 4);
}

void U04_R02() {
    Quota q;
    success(q.hold(a, 5), 0);
    CHECK(q.left() == 0);
}

void U05_R02() {
    Quota q;
    success(q.hold(a, 2), 3);
    success(q.hold(b, 3), 0);
    CHECK(q.left() == 0);
}

void U06_R03() {
    Quota q;
    for (int value : {-1, 0, 6}) {
        failure(q.hold(a, value), Status::bad_quantity);
        CHECK(q.left() == 5);
    }
    success(q.hold(a, 1), 4);
}

void U07_R03() {
    Quota q;
    success(q.hold(a, 5), 0);
    failure(q.hold(a, 6), Status::bad_quantity);
    CHECK(q.left() == 0);
}

void U08_R04() {
    Quota q;
    success(q.hold(a, 4), 1);
    failure(q.hold(b, 2), Status::shortfall);
    CHECK(q.left() == 1);
}

void U09_R04() {
    Quota q;
    success(q.hold(a, 4), 1);
    failure(q.hold(b, 2), Status::shortfall);
    success(q.hold(b, 1), 0);
    CHECK(q.left() == 0);
}

void U10_R05() {
    Quota q;
    success(q.hold(a, 1), 4);
    for (int i = 0; i < 2; ++i) {
        success(q.hold(a, 1), 4);
        CHECK(q.left() == 4);
    }
}

void U11_R05() {
    Quota q;
    success(q.hold(a, 2), 3);
    success(q.hold(b, 1), 2);
    success(q.hold(a, 2), 3);
    CHECK(q.left() == 2);
}

void U12_R05() {
    Quota q;
    success(q.hold(a, 5), 0);
    success(q.hold(a, 5), 0);
    CHECK(q.left() == 0);
}

void U13_R06() {
    Quota q;
    success(q.hold(a, 2), 3);
    failure(q.hold(a, 1), Status::conflict);
    success(q.hold(a, 2), 3);
    CHECK(q.left() == 3);
}

void U14_R06() {
    Quota q;
    success(q.hold(a, 4), 1);
    failure(q.hold(a, 2), Status::conflict);
    CHECK(q.left() == 1);
}

void U15_R01() {
    CHECK(parse("  LEFT  ").op == Op::query);
}

void U16_R02() {
    const auto cmd = parse(" HOLD  Z9\t3 ");
    const RequestId expected{'Z', '9'};
    CHECK(cmd.op == Op::hold && cmd.id == expected && cmd.quantity == 3);
}

void U17_R03() {
    for (const char* line : {"", "GET", "LEFT x", "HOLD", "HOLD A1", "HOLD A1 2 x",
                             "HOLD a1 2", "HOLD A11 2", "HOLD A１ 2", "HOLD XX xyz"}) {
        CHECK(parse(line).op == Op::bad_format);
    }
}

void U18_R03() {
    for (const char* token : {"01", "+1", "-1", "1.0", "X", "１"}) {
        CHECK(parse(std::string{"HOLD A1 "} + token).op == Op::bad_quantity);
    }
}

void U19_R03() {
    const auto low = parse("HOLD A1 0");
    const auto high = parse("HOLD A1 6");
    CHECK(low.op == Op::hold && low.quantity == 0);
    CHECK(high.op == Op::hold && high.quantity == 6);
}

void U20_R03() {
    Quota q;
    failure(q.hold(a, std::numeric_limits<int>::min()), Status::bad_quantity);
    failure(q.hold(a, std::numeric_limits<int>::max()), Status::bad_quantity);
    CHECK(q.left() == 5);
    success(q.hold(a, 5), 0);
}

void U21_R02() {
    std::string line = "HOLD A1 2";
    const auto cmd = parse(line);
    line[5] = 'Z';
    line[6] = '9';
    line[8] = '5';
    CHECK(cmd.op == Op::hold && cmd.id == a && cmd.quantity == 2);
}

void U22_R05() {
    Quota q;
    constexpr RequestId ids[]{a, b, {'C', '3'}, {'D', '4'}, {'E', '5'}};
    int expected = 4;
    for (auto key : ids) {
        success(q.hold(key, 1), expected--);
    }
    failure(q.hold({'F', '6'}, 1), Status::shortfall);
    success(q.hold(a, 1), 4);
    success(q.hold(ids[4], 1), 0);
    CHECK(q.left() == 0);
}

struct Test {
    std::string_view name;
    void (*run)();
};

constexpr Test cases[]{
#include "units.inc"
};
}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "Expected a test ID, e.g. U11_R05\n";
        return EXIT_FAILURE;
    }
    for (const auto& test : cases) {
        if (test.name != argv[1]) {
            continue;
        }
        try {
            test.run();
            return EXIT_SUCCESS;
        } catch (const std::exception& e) {
            std::cerr << test.name << " failed at " << e.what() << '\n';
            return EXIT_FAILURE;
        }
    }
    std::cerr << "Unknown test " << argv[1] << '\n';
    return EXIT_FAILURE;
}
