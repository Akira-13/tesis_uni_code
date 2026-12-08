#ifndef PDS_CBF_H
#define PDS_CBF_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pds/status.h"
#include "pds/uhash.h"

/* Counting Bloom Filter in threshold mode (Kim et al., count-thresholding).
 *
 * The filter owns no memory: the caller provides a byte buffer of B bytes
 * holding m = floor(8B / c) packed c-bit counters (1 <= c <= 8). Counter
 * i occupies bits [i*c, (i+1)*c) of the buffer (LSB-first within a byte,
 * counters may straddle byte boundaries); bytes past B are never touched.
 *
 * Keys are IPv4 addresses in host order. Each of the k hash functions maps
 * the key into [0, m) (universal hashing, see uhash.h).
 *
 *   insert(key)         increments the k counters, SATURATING at 2^c - 1
 *                       (a counter never wraps around).
 *   query(key, theta)   true iff all k counters are >= theta.
 *
 * If two hash functions send the same key to the same counter, that counter
 * is incremented once per colliding function, i.e. twice (or more) for a
 * single insert. This is deliberate: it keeps insert independent of the
 * other indices (no dedup pass) and matches the analysis, which treats the
 * k*n increments as independent balls.
 *
 * Counters never decrement within a window, so the number V of zero
 * counters is maintained incrementally (decremented on every 0 -> 1
 * transition) and read in O(1) for linear-counting cardinality estimation
 *
 *     n_hat = (m / k) * ln(m / V).
 *
 * V == 0 means the filter is saturated and the estimate is undefined.
 *
 * Memory accounting: the counter array is exactly the caller's buffer
 * (pds_cbf_array_bytes()); V and the hash parameters live in the struct
 * (sizeof(pds_cbf_t)) and are reported separately. */

#define PDS_CBF_MAX_K 16u
#define PDS_CBF_MAX_C 8u

typedef struct pds_cbf {
    uint8_t *buf;       /* packed counters, caller-owned */
    size_t buf_len;     /* B: bytes of buf owned (and zeroed) by the filter */
    uint32_t m;         /* number of counters = floor(8 * B / c) */
    uint32_t c;         /* bits per counter */
    uint32_t k;         /* number of hash functions */
    uint32_t max_count; /* 2^c - 1, the saturation value */
    uint32_t zeros;     /* V: number of counters currently equal to 0 */
    pds_uhash_t h[PDS_CBF_MAX_K];
} pds_cbf_t;

/* Number of c-bit counters that fit in `buf_len` bytes: floor(8 * buf_len / c).
 * Returns 0 when c is outside [1, PDS_CBF_MAX_C] or the count does not fit
 * in a uint32_t. */
uint32_t pds_cbf_counters_for(size_t buf_len, uint32_t c);

/* Initialize the filter over `buf` (`buf_len` bytes, zeroed by this call),
 * with c-bit counters and k hash functions derived from `seed`.
 *
 * Returns:
 *   PDS_ERR_ARG if cbf/buf is NULL, c not in [1, 8] or k not in [1, MAX_K]
 *   PDS_ERR_BUF if the buffer holds no counter (or more than 2^32 - 1)
 *   PDS_OK otherwise */
pds_status_t pds_cbf_init(pds_cbf_t *cbf, uint8_t *buf, size_t buf_len,
                          uint32_t c, uint32_t k, uint64_t seed);

/* Increment the k counters of `key` (saturating). */
pds_status_t pds_cbf_insert(pds_cbf_t *cbf, uint32_t key);

/* *over = all k counters of `key` >= theta. theta must be in [1, 2^c - 1]. */
pds_status_t pds_cbf_query(const pds_cbf_t *cbf, uint32_t key, uint32_t theta,
                           bool *over);

/* Fused insert-then-query: increments the counters of `key`, then reports
 * in *over whether all of them (after the whole increment) are >= theta. */
pds_status_t pds_cbf_insert_then_query(pds_cbf_t *cbf, uint32_t key,
                                       uint32_t theta, bool *over);

/* Zero exactly buf_len bytes and restore V = m. Hash functions are kept. */
pds_status_t pds_cbf_reset(pds_cbf_t *cbf);

/* Value of counter `idx` (0 if idx >= m). Mainly for tests/diagnostics. */
uint32_t pds_cbf_counter(const pds_cbf_t *cbf, uint32_t idx);

/* V: number of zero counters (O(1), maintained incrementally). */
uint32_t pds_cbf_zero_counters(const pds_cbf_t *cbf);

/* Linear-counting estimate of the number of distinct inserted keys,
 * n_hat = (m / k) ln(m / V). Returns PDS_ERR_SATURATED (and leaves *n_hat
 * untouched) when V == 0. */
pds_status_t pds_cbf_cardinality(const pds_cbf_t *cbf, double *n_hat);

/* Bytes of the counter array owned by the filter (== buf_len). */
size_t pds_cbf_array_bytes(const pds_cbf_t *cbf);

#endif /* PDS_CBF_H */
