#include "quota/session.hpp"

#include <locale>
#include <sstream>
#include <stdexcept>

namespace quota {

Command parse(std::string_view line) {
    std::istringstream input{std::string{line}};
    input.imbue(std::locale::classic());
    std::string verb, key, quantity, extra;
    input >> verb;
    if (verb == "LEFT" && !(input >> extra)) {
        return {Op::query};
    }
    if (verb != "HOLD" || !(input >> key >> quantity) || (input >> extra)
        || key.size() != 2 || key[0] < 'A' || key[0] > 'Z'
        || key[1] < '0' || key[1] > '9') {
        return {Op::bad_format};
    }
    if (quantity.size() != 1 || quantity[0] < '0' || quantity[0] > '9') {
        return {Op::bad_quantity};
    }
    return {Op::hold, {key[0], key[1]}, quantity[0] - '0'};
}

std::string Session::execute(std::string_view line) {
    const auto command = parse(line);
    switch (command.op) {
        case Op::query: return "LEFT " + std::to_string(quota_.left());
        case Op::bad_format: return "ERR FORMAT";
        case Op::bad_quantity: return "ERR QTY";
        case Op::hold: break;
    }
    const auto result = quota_.hold(command.id, command.quantity);
    switch (result.status) {
        case Status::ok: return "OK " + std::to_string(result.remaining.value());
        case Status::bad_quantity: return "ERR QTY";
        case Status::shortfall: return "ERR SHORT";
        case Status::conflict: return "ERR CONFLICT";
    }
    throw std::logic_error("Unexpected quota status");
}

}  // namespace quota
