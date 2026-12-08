#ifndef PDS_CMS_H
#define PDS_CMS_H

#include <stddef.h>
#include <stdint.h>

#include "pds/status.h"
#include "pds/uhash.h"

/* Count-Min Sketch over IPv4 keys (host-order uint32_t).
 *
 * The sketch owns no memory: the caller provides a buffer of B bytes
 * (uint32_t-aligned by type) split into d rows of w 32-bit counters, with
 * w = floor(B / (4 d)); the d*w*4 bytes actually used are exactly the
 * budget when B is a multiple of 4d (B = 4096, d = 4 -> w = 256).
 *
 *   insert(key)       increments one counter per row (row j uses its own
 *                     universal hash into [0, w)), SATURATING at UINT32_MAX.
 *   estimate(key)     min over rows; never below the true count.
 *
 * Per-row zero counts V_j are maintained incrementally (decremented on a
 * 0 -> 1 transition; counters never decrement within a window), so the
 * linear-counting cardinality estimate
 *
 *     n_hat = mean_j  w * ln(w / V_j)
 *
 * is O(d). If any V_j == 0 the sketch is saturated and the estimate is
 * undefined. V_j and the hash parameters live in the struct and are
 * accounted separately from the array (pds_cms_array_bytes()). */

#define PDS_CMS_MAX_D 8u
#define PDS_CMS_DEFAULT_D 4u

typedef struct pds_cms {
    uint32_t *cnt;   /* d rows of w counters, row-major, caller-owned */
    size_t bytes;    /* d * w * 4: bytes of the array owned by the sketch */
    uint32_t d;      /* rows */
    uint32_t w;      /* counters per row */
    uint32_t zeros[PDS_CMS_MAX_D]; /* V_j: zero counters per row */
    pds_uhash_t h[PDS_CMS_MAX_D];
} pds_cms_t;

/* floor(buf_bytes / (4 d)); 0 if d is not in [1, PDS_CMS_MAX_D] or the
 * width does not fit in a uint32_t. */
uint32_t pds_cms_width_for(size_t buf_bytes, uint32_t d);

/* Initialize over `buf` (buf_bytes bytes; the d*w*4 used bytes are zeroed).
 * Returns PDS_ERR_ARG for NULL pointers or d outside [1, MAX_D], PDS_ERR_BUF
 * if the buffer is too small for one counter per row. */
pds_status_t pds_cms_init(pds_cms_t *cms, uint32_t *buf, size_t buf_bytes,
                          uint32_t d, uint64_t seed);

pds_status_t pds_cms_insert(pds_cms_t *cms, uint32_t key);

/* *est = min over rows of the key's counters. */
pds_status_t pds_cms_estimate(const pds_cms_t *cms, uint32_t key, uint32_t *est);

/* Fused: increment the key's counters, then return the (post-insert)
 * estimate in *est. */
pds_status_t pds_cms_insert_then_estimate(pds_cms_t *cms, uint32_t key,
                                          uint32_t *est);

/* Zero the used array and restore every V_j = w. Hashes are kept. */
pds_status_t pds_cms_reset(pds_cms_t *cms);

/* Counter at (row, col); 0 if out of range. For tests/diagnostics. */
uint32_t pds_cms_counter(const pds_cms_t *cms, uint32_t row, uint32_t col);

/* V_j for `row` (0 if out of range). */
uint32_t pds_cms_row_zeros(const pds_cms_t *cms, uint32_t row);

/* Linear-counting estimate of distinct keys; PDS_ERR_SATURATED (and *n_hat
 * untouched) if any row has no zero counter left. */
pds_status_t pds_cms_cardinality(const pds_cms_t *cms, double *n_hat);

/* Bytes of the counter array owned by the sketch (d * w * 4). */
size_t pds_cms_array_bytes(const pds_cms_t *cms);

/* Accuracy guarantee helpers: with probability >= 1 - delta the estimate
 * exceeds the true count by at most epsilon * N (N = total insertions). */
double pds_cms_epsilon(uint32_t w); /* e / w */
double pds_cms_delta(uint32_t d);   /* e^-d */

/* Saturation point w ln w: distinct keys at which a row is expected to run
 * out of zero counters (~1420 for w = 256). */
double pds_cms_saturation_point(uint32_t w);

#endif /* PDS_CMS_H */
