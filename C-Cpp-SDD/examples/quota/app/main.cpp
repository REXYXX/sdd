#include "quota/session.hpp"

#include <iostream>
#include <string>

int main() {
    quota::Session session;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::cout << session.execute(line) << '\n';
    }
    return std::cin.bad() || !std::cout ? 1 : 0;
}
