#ifndef PDS_TEST_PRNG_H
#define PDS_TEST_PRNG_H

#include <stdint.h>

/* splitmix64 (Sebastiano Vigna, public domain). Used only in tests to
 * generate deterministic, reproducible pseudo-random keys from a fixed
 * seed -- never used by the core, which never reads randomness itself. */
static inline uint64_t splitmix64_next(uint64_t *state)
{
    uint64_t z = (*state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

#endif /* PDS_TEST_PRNG_H */
