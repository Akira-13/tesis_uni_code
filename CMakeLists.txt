cmake_minimum_required(VERSION 3.20)
project(pds C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

option(PDS_BUILD_TESTS "Build unit tests (needs Unity, see UNITY_ROOT)" ON)

if(PDS_BUILD_TESTS)
    include(CTest)
endif()

set(PDS_WARN_FLAGS -Wall -Wextra -Wpedantic -Wconversion -Werror)

# --- core: pure static library, no malloc/stdio/time ------------------------
# Sources are added incrementally as each unit is implemented (strict TDD).
add_library(pds_core STATIC
    core/src/key.c
    core/src/uhash.c
    core/src/cbf.c
    core/src/cbf_params.c
    core/src/cms.c
)
target_include_directories(pds_core PUBLIC core/include)
target_compile_options(pds_core PRIVATE ${PDS_WARN_FLAGS})
target_link_libraries(pds_core PUBLIC m)

# --- host-only experiment runner (malloc/stdio allowed; NOT part of pds_core)
add_library(pds_runner_lib STATIC
    runner/countmap.c
    runner/detector.c
    runner/driver.c
    runner/output.c
)
target_include_directories(pds_runner_lib PUBLIC runner)
target_compile_options(pds_runner_lib PRIVATE ${PDS_WARN_FLAGS})
target_link_libraries(pds_runner_lib PUBLIC pds_core)

add_executable(pds_run runner/main.c)
target_compile_options(pds_run PRIVATE ${PDS_WARN_FLAGS})
target_link_libraries(pds_run PRIVATE pds_runner_lib)

if(PDS_BUILD_TESTS)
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
    pds_add_unit_test(test_uhash tests/unit/test_uhash.c)
    pds_add_unit_test(test_cbf tests/unit/test_cbf.c)
    pds_add_unit_test(test_cbf_params tests/unit/test_cbf_params.c)
    pds_add_unit_test(test_cms tests/unit/test_cms.c)

    # --- purity check: pds_core must not reference libc alloc/stdio/time --------
    add_test(
        NAME purity
        COMMAND ${CMAKE_COMMAND}
                -DLIB=$<TARGET_FILE:pds_core>
                -P ${CMAKE_SOURCE_DIR}/cmake/check_purity.cmake
    )

    # --- theory tests: heavier statistical checks, kept apart from the unit tests
    add_executable(test_theory tests/theory/test_theory.c)
    target_link_libraries(test_theory PRIVATE pds_core unity)
    target_include_directories(test_theory PRIVATE tests/support)
    add_test(NAME test_theory COMMAND test_theory)
    set_tests_properties(test_theory PROPERTIES LABELS theory TIMEOUT 120)

    # --- runner unit tests ---------------------------------------------------
    function(pds_add_runner_test name source)
        add_executable(${name} ${source})
        target_link_libraries(${name} PRIVATE pds_runner_lib unity)
        add_test(NAME ${name} COMMAND ${name})
    endfunction()

    pds_add_runner_test(test_countmap tests/runner/test_countmap.c)
    pds_add_runner_test(test_detector tests/runner/test_detector.c)
    pds_add_runner_test(test_driver tests/runner/test_driver.c)
    pds_add_runner_test(test_output tests/runner/test_output.c)
endif()
