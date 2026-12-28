# Check the direct link graph, including any targets added by the tests.
function(require_links target expected)
    get_property(actual TARGET "${target}" PROPERTY LINK_LIBRARIES)
    if(NOT "${actual}" STREQUAL "${expected}")
        message(FATAL_ERROR "Unexpected links for ${target}: [${actual}], expected [${expected}]")
    endif()
endfunction()

require_links(quota_domain "")
require_links(quota_protocol "quota_domain")
require_links(quota_cli "quota_protocol")

# Deliberately narrow for this small example. Check literal includes, not C++ semantics.
function(check_includes module)
    file(GLOB_RECURSE files CONFIGURE_DEPENDS
        "${PROJECT_SOURCE_DIR}/${module}/*.hpp" "${PROJECT_SOURCE_DIR}/${module}/*.cpp"
        "${PROJECT_SOURCE_DIR}/${module}/*.h" "${PROJECT_SOURCE_DIR}/${module}/*.cc")
    foreach(path IN LISTS files)
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
        file(STRINGS "${path}" directives REGEX "^[ \t]*#[ \t]*include[ \t]*[<\"]")
        foreach(directive IN LISTS directives)
            string(REGEX MATCH "[<\"]([^>\"]+)[>\"]" match "${directive}")
            if(NOT CMAKE_MATCH_1 IN_LIST ARGN)
                message(FATAL_ERROR "Forbidden include in ${path}: ${directive}")
            endif()
        endforeach()
    endforeach()
endfunction()

check_includes(domain quota/quota.hpp array cstddef optional)
check_includes(protocol quota/quota.hpp quota/session.hpp string string_view locale sstream stdexcept)
check_includes(app quota/session.hpp iostream string)
