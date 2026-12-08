# Verify that libpds_core.a has no undefined references to libc allocation,
# stdio, or time functions. The core must be pure: caller-provided buffers
# only, no hidden allocation, no I/O, no time reads.
if(NOT DEFINED LIB)
    message(FATAL_ERROR "LIB not set")
endif()

set(FORBIDDEN
    malloc
    calloc
    realloc
    free
    printf
    fprintf
    fopen
    clock_gettime
    time
)

execute_process(
    COMMAND nm ${LIB}
    OUTPUT_VARIABLE NM_OUTPUT
    RESULT_VARIABLE NM_RESULT
)

if(NOT NM_RESULT EQUAL 0)
    message(FATAL_ERROR "nm failed on ${LIB}")
endif()

set(FOUND_FORBIDDEN "")
foreach(sym IN LISTS FORBIDDEN)
    # Undefined symbol lines look like: "                 U malloc"
    string(REGEX MATCHALL " U ${sym}\n" MATCHES "${NM_OUTPUT}")
    if(MATCHES)
        list(APPEND FOUND_FORBIDDEN ${sym})
    endif()
endforeach()

if(FOUND_FORBIDDEN)
    message(FATAL_ERROR "pds_core references forbidden libc symbols: ${FOUND_FORBIDDEN}")
else()
    message(STATUS "purity check passed: no forbidden libc symbols in ${LIB}")
endif()
