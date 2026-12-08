cmake_minimum_required(VERSION 3.20)
project(pds C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

include(CTest)

set(PDS_WARN_FLAGS -Wall -Wextra -Wpedantic -Wconversion -Werror)

# --- core: pure static library, no malloc/stdio/time ------------------------
# Sources are added incrementally as each unit is implemented (strict TDD).
add_library(pds_core STATIC
    core/src/key.c
    core/src/murmur3.c
    core/src/bloom_params.c
    core/src/bloom.c
)
target_include_directories(pds_core PUBLIC core/include)
target_compile_options(pds_core PRIVATE ${PDS_WARN_FLAGS})
target_link_libraries(pds_core PUBLIC m)

# --- Unity test framework (vendored at /opt/unity inside the dev container) -
set(UNITY_ROOT "/opt/unity" CACHE PATH "Path to Unity test framework source")

add_library(unity STATIC ${UNITY_ROOT}/src/unity.c)
target_include_directories(unity PUBLIC ${UNITY_ROOT}/src)
target_compile_definitions(unity PUBLIC UNITY_INCLUDE_DOUBLE)

# --- unit tests ---------------------------------------------------------
function(pds_add_unit_test name source)
    add_executable(${name} ${source})
    target_link_libraries(${name} PRIVATE pds_core unity)
    target_include_directories(${name} PRIVATE tests/support)
    add_test(NAME ${name} COMMAND ${name})
endfunction()

pds_add_unit_test(test_key tests/unit/test_key.c)
pds_add_unit_test(test_murmur3 tests/unit/test_murmur3.c)
pds_add_unit_test(test_bloom_params tests/unit/test_bloom_params.c)
pds_add_unit_test(test_bloom tests/unit/test_bloom.c)

# --- purity check: pds_core must not reference libc alloc/stdio/time --------
add_test(
    NAME purity
    COMMAND ${CMAKE_COMMAND}
            -DLIB=$<TARGET_FILE:pds_core>
            -P ${CMAKE_SOURCE_DIR}/cmake/check_purity.cmake
)
