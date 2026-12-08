/* MurmurHash3_x64_128, adapted from Austin Appleby's public-domain
 * reference implementation (SMHasher). Block reads use memcpy so the
 * function is safe on architectures that fault on unaligned access. */
#include "pds/hash.h"

#include <string.h>

static uint64_t rotl64(uint64_t x, int r)
{
    return (x << r) | (x >> (64 - r));
}

static uint64_t fmix64(uint64_t k)
{
    k ^= k >> 33;
    k *= 0xff51afd7ed558ccdULL;
    k ^= k >> 33;
    k *= 0xc4ceb9fe1a85ec53ULL;
    k ^= k >> 33;
    return k;
}

static uint64_t getblock64(const uint8_t *p, size_t block_index)
{
    uint64_t v;
    memcpy(&v, p + block_index * 8u, sizeof(v));
    return v;
}

void pds_murmur3_x64_128(const void *key, size_t len, uint32_t seed,
                          uint64_t *h1_out, uint64_t *h2_out)
{
    const uint8_t *data = (const uint8_t *)key;
    const size_t nblocks = len / 16u;
    const uint64_t c1 = 0x87c37b91114253d5ULL;
    const uint64_t c2 = 0x4cf5ad432745937fULL;
    uint64_t h1 = seed;
    uint64_t h2 = seed;
    size_t i;
    size_t tail_len;
    const uint8_t *tail;
    uint64_t k1;
    uint64_t k2;

    for (i = 0; i < nblocks; i++) {
        k1 = getblock64(data, i * 2u + 0u);
        k2 = getblock64(data, i * 2u + 1u);

        k1 *= c1;
        k1 = rotl64(k1, 31);
        k1 *= c2;
        h1 ^= k1;

        h1 = rotl64(h1, 27);
        h1 += h2;
        h1 = h1 * 5u + 0x52dce729u;

        k2 *= c2;
        k2 = rotl64(k2, 33);
        k2 *= c1;
        h2 ^= k2;

        h2 = rotl64(h2, 31);
        h2 += h1;
        h2 = h2 * 5u + 0x38495ab5u;
    }

    /* Tail: built with explicit little-endian byte shifts (not a switch
     * with fallthrough) so behavior is independent of host endianness and
     * does not trigger -Wimplicit-fallthrough under -Werror. */
    tail_len = len & 15u;
    tail = data + nblocks * 16u;
    k1 = 0;
    k2 = 0;
    for (i = 0; i < tail_len; i++) {
        uint64_t b = (uint64_t)tail[i];
        if (i < 8u) {
            k1 |= b << (8u * i);
        } else {
            k2 |= b << (8u * (i - 8u));
        }
    }
    if (tail_len > 8u) {
        k2 *= c2;
        k2 = rotl64(k2, 33);
        k2 *= c1;
        h2 ^= k2;
    }
    if (tail_len > 0u) {
        k1 *= c1;
        k1 = rotl64(k1, 31);
        k1 *= c2;
        h1 ^= k1;
    }

    h1 ^= (uint64_t)len;
    h2 ^= (uint64_t)len;

    h1 += h2;
    h2 += h1;

    h1 = fmix64(h1);
    h2 = fmix64(h2);

    h1 += h2;
    h2 += h1;

    *h1_out = h1;
    *h2_out = h2;
}
