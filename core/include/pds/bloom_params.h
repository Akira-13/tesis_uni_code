#ifndef PDS_BLOOM_PARAMS_H
#define PDS_BLOOM_PARAMS_H

#include <stdint.h>

#include "pds/status.h"

/* Compute the bit-array size `m_bits` and hash count `k` for a Bloom
 * filter sized for `n` expected elements and target false-positive
 * probability `p`:
 *   m = ceil(-n * ln(p) / (ln 2)^2)
 *   k = max(1, round((m / n) * ln 2))
 *
 * Returns PDS_ERR_ARG if n == 0, p is not strictly inside (0, 1), or an
 * output pointer is NULL. Uses libm (this is the only core file allowed
 * to link against it). */
pds_status_t pds_bloom_params_for(uint64_t n, double p, uint64_t *m_bits,
                                   uint32_t *k);

/* Theoretical false-positive rate for a filter with `m` bits, `k` hash
 * functions, and `n` inserted elements: (1 - e^(-k*n/m))^k. */
double pds_bloom_expected_fpr(uint64_t m, uint32_t k, uint64_t n);

#endif /* PDS_BLOOM_PARAMS_H */
