#ifndef PDS_CBF_PARAMS_H
#define PDS_CBF_PARAMS_H

#include <stddef.h>
#include <stdint.h>

#include "pds/status.h"

/* Parameter selection for the threshold-mode Counting Bloom Filter.
 *
 * Uses libm (lgamma, log, pow): this is configuration-time code, not part
 * of the per-packet path. */

/* Upper bound of the search for the optimal k (k_opt is the argmin of the
 * false-positive probability over k in [1, PDS_CBF_K_SEARCH_MAX]). */
#define PDS_CBF_K_SEARCH_MAX 128u

typedef struct pds_cbf_params {
    uint32_t c;     /* bits per counter */
    uint32_t m;     /* number of counters, floor(8B / c) */
    uint32_t k_opt; /* unconstrained argmin_k p_fp */
    uint32_t k;     /* min(k_opt, k_max): the value to deploy */
    double p_fp;    /* p_fp(theta_f, k, m, n_d) at the chosen k */
} pds_cbf_params_t;

/* Count-thresholding false-positive probability (Kim et al., 2019):
 *
 *   p_fp(theta) = (1 - sum_{l=0}^{theta-1} Binom(l; k*n, 1/m))^k
 *
 * where `n` is the number of insertions in the window, so k*n counter
 * increments land on m counters. The binomial terms are built with the
 * stable pmf recurrence (starting from exp(N log1p(-1/m)), no lgamma
 * differences); the upper tail is summed directly when it is the small
 * side, so tiny probabilities keep full relative precision (~1e-12).
 *
 * Returns NaN if m == 0 or k == 0; 1.0 if theta == 0; 0.0 if n == 0. */
double pds_cbf_pfp(uint32_t theta, uint32_t k, uint32_t m, uint32_t n);

/* Choose (c, m, k) for a budget of `buf_len` bytes:
 *   c = smallest c with 2^c - 1 >= max(theta_f, f_max)
 *   m = floor(8 * buf_len / c)
 *   k_opt = argmin_{1 <= k <= PDS_CBF_K_SEARCH_MAX} p_fp(theta_f, k, m, n_d)
 *           (ties resolved towards the smaller k)
 *   k = min(k_opt, k_max)
 *
 * Returns PDS_ERR_ARG if out == NULL, theta_f == 0, n_d == 0, k_max not in
 * [1, 16], or c would exceed 8 bits; PDS_ERR_BUF if no counter fits. */
pds_status_t pds_cbf_params(size_t buf_len, uint32_t theta_f, uint32_t f_max,
                            uint32_t n_d, uint32_t k_max, pds_cbf_params_t *out);

/* Saturation point (m / k) ln m: the number of distinct keys at which the
 * expected number of zero counters reaches 1 and linear counting breaks
 * down. */
double pds_cbf_saturation_point(uint32_t m, uint32_t k);

#endif /* PDS_CBF_PARAMS_H */
