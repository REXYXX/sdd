cmake_minimum_required(VERSION 3.21)
project(quota_example VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(MSVC)
    add_compile_options(/W4 /WX /permissive- /utf-8)
elseif(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    add_compile_options(-Wall -Wextra -Wpedantic -Werror)
endif()

add_library(quota_domain STATIC domain/quota.cpp)
target_include_directories(quota_domain PUBLIC domain/include)

add_library(quota_protocol STATIC protocol/session.cpp)
target_include_directories(quota_protocol PUBLIC protocol/include)
target_link_libraries(quota_protocol PUBLIC quota_domain)

add_executable(quota_cli app/main.cpp)
target_link_libraries(quota_cli PRIVATE quota_protocol)

include(CTest)
if(BUILD_TESTING)
    add_subdirectory(tests)
endif()
include(cmake/Architecture.cmake)
