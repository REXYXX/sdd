#include "quota/quota.hpp"
#include "quota/session.hpp"

#include <type_traits>

using namespace quota;

// A change to any of these contracts must be reviewed independently of the implementation.
static_assert(std::is_same_v<decltype(&Quota::left), int (Quota::*)() const noexcept>);
static_assert(std::is_same_v<decltype(&Quota::hold), Result (Quota::*)(RequestId, int) noexcept>);
static_assert(std::is_same_v<decltype(&parse), Command (*)(std::string_view)>);
static_assert(std::is_same_v<decltype(&Session::execute), std::string (Session::*)(std::string_view)>);
static_assert(std::is_same_v<decltype(Command::id), std::array<char, 2>>);
static_assert(std::is_same_v<decltype(Result::remaining), std::optional<int>>);
static_assert(std::is_nothrow_default_constructible_v<Quota>);
static_assert(!std::is_copy_constructible_v<Quota> && !std::is_copy_assignable_v<Quota>);
static_assert(!std::is_move_constructible_v<Quota> && !std::is_move_assignable_v<Quota>);
static_assert(!std::is_copy_constructible_v<Session> && !std::is_move_constructible_v<Session>);
