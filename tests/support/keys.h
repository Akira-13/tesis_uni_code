#ifndef PDS_TEST_KEYS_H
#define PDS_TEST_KEYS_H

#include <stdint.h>

/* MurmurHash3 32-bit finalizer: a bijection on uint32_t. */
static inline uint32_t test_fmix32(uint32_t h)
{
    h ^= h >> 16;
    h *= 0x85EBCA6Bu;
    h ^= h >> 13;
    h *= 0xC2B2AE35u;
    h ^= h >> 16;
    return h;
}

/* i-th key of the stream identified by `salt`. For a fixed salt, distinct
 * `i` always give distinct keys (composition of two bijections), so ranges
 * of `i` can be used to build provably disjoint "member" / "non-member"
 * sets of pseudo-random IPv4-like keys. Test-only. */
static inline uint32_t test_key(uint32_t salt, uint32_t i)
{
    return test_fmix32(i + test_fmix32(salt));
}

#endif /* PDS_TEST_KEYS_H */
