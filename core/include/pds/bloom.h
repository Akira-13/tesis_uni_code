#ifndef PDS_BLOOM_H
#define PDS_BLOOM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pds/status.h"

/* Maximum number of hash functions (k) supported. Bounds the cost of
 * add/contains and keeps struct sizing predictable on constrained
 * targets (Raspberry Pi / ESP32). */
#define PDS_BLOOM_MAX_K 16u

/* A classic Bloom filter over a caller-provided byte buffer. The core
 * never allocates: the caller owns `buf` and its lifetime. Indices are
 * derived from a single MurmurHash3_x64_128 pass via Kirsch-Mitzenmacher
 * double hashing: idx_i = (h1 + i*h2) mod m_bits, with h2 forced odd. */
typedef struct pds_bloom {
    uint8_t *buf;
    size_t buf_len;
    uint64_t m_bits;
    uint32_t k;
    uint32_t seed;
    uint64_t n_added;
} pds_bloom_t;

/* Number of bytes required to store `m_bits` bits (ceil(m_bits / 8)). */
size_t pds_bloom_bytes_for(uint64_t m_bits);

/* Initialize `bf` to use `buf` (of `buf_len` bytes) as backing storage for
 * `m_bits` bits and `k` hash functions, seeded with `seed`. Zeroes exactly
 * `buf_len` bytes of `buf` -- never touches memory beyond it.
 *
 * Returns:
 *   PDS_ERR_ARG if bf/buf is NULL, m_bits == 0, k == 0, or k > PDS_BLOOM_MAX_K
 *   PDS_ERR_BUF if buf_len < pds_bloom_bytes_for(m_bits)
 *   PDS_OK otherwise
 */
pds_status_t pds_bloom_init(pds_bloom_t *bf, uint8_t *buf, size_t buf_len,
                             uint64_t m_bits, uint32_t k, uint32_t seed);

/* Insert `key` (key_len bytes) into the filter. */
pds_status_t pds_bloom_add(pds_bloom_t *bf, const void *key, size_t key_len);

/* Test whether `key` is possibly present (never a false negative). */
pds_status_t pds_bloom_contains(const pds_bloom_t *bf, const void *key,
                                 size_t key_len, bool *out_present);

/* Atomically test-then-add: `*out_was_present` reports whether `key` was
 * already (possibly) present before this call; `key` is always inserted. */
pds_status_t pds_bloom_test_and_add(pds_bloom_t *bf, const void *key,
                                     size_t key_len, bool *out_was_present);

/* Zero the backing buffer (exactly buf_len bytes) and reset n_added to 0. */
pds_status_t pds_bloom_reset(pds_bloom_t *bf);

/* Payload memory usage in bytes (== buf_len, i.e. bytes_for(m_bits)). Does
 * not include sizeof(pds_bloom_t) itself. */
size_t pds_bloom_memory_bytes(const pds_bloom_t *bf);

/* Fraction of bits set, in parts-per-thousand (0..1000). */
uint32_t pds_bloom_fill_permille(const pds_bloom_t *bf);

#endif /* PDS_BLOOM_H */
