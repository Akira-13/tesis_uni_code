#include "pds/cbf_params.h"

#include <math.h>

#include "pds/cbf.h"

/* P(X >= theta) for X ~ Binom(N, 1/m), theta >= 1, N >= 1, m >= 2.
 *
 * The pmf is built by the stable recurrence
 *   pmf(0)   = (1 - p)^N,
 *   pmf(l+1) = pmf(l) * (N - l) / (l + 1) * p / (1 - p),
 * which, unlike differences of lgamma() values, has no cancellation error
 * (relative error ~1e-15 instead of ~1e-10 for N ~ 1e4). pmf(0) is
 * evaluated in log space, exp(N * log1p(-p)); if it underflows the mean N*p
 * exceeds ~700 >> theta and the tail is 1 anyway. */
static double binom_upper_tail(uint32_t theta, double N, uint32_t m)
{
    const double p = 1.0 / (double)m;
    const double odds = p / (1.0 - p);
    const double mean = N * p;
    double pmf = exp(N * log1p(-p));
    double cdf = 0.0;
    double sum = 0.0;
    double l;
    uint32_t i;

    for (i = 0u; i < theta; i++) {
        cdf += pmf;
        pmf *= (N - (double)i) / ((double)i + 1.0) * odds;
    }
    /* here pmf == Binom(theta; N, p) */

    if ((double)theta <= mean + 1.0) {
        /* The lower part holds the small mass: 1 - CDF(theta - 1). */
        sum = 1.0 - cdf;
        return (sum < 0.0) ? 0.0 : sum;
    }

    /* theta lies beyond the mode: sum the (decreasing) upper terms directly
     * so that a tiny tail keeps full relative precision. */
    for (l = (double)theta; l <= N; l += 1.0) {
        sum += pmf;
        if (pmf < 1e-18 * sum) {
            break;
        }
        pmf *= (N - l) / (l + 1.0) * odds;
    }
    return sum;
}

double pds_cbf_pfp(uint32_t theta, uint32_t k, uint32_t m, uint32_t n)
{
    double N;
    double tail;

    if (k == 0u || m == 0u) {
        return (double)NAN;
    }
    if (theta == 0u) {
        return 1.0;
    }
    N = (double)k * (double)n;
    if (N < (double)theta) {
        return 0.0; /* includes n == 0: fewer increments than theta */
    }
    if (m == 1u) {
        tail = 1.0; /* every increment hits the only counter */
    } else {
        tail = binom_upper_tail(theta, N, m);
    }
    return pow(tail, (double)k);
}

pds_status_t pds_cbf_params(size_t buf_len, uint32_t theta_f, uint32_t f_max,
                            uint32_t n_d, uint32_t k_max, pds_cbf_params_t *out)
{
    uint32_t need;
    uint32_t c = 1u;
    uint32_t k;
    uint32_t best_k = 1u;
    double best = 2.0;

    if (out == NULL || theta_f == 0u || n_d == 0u || k_max == 0u ||
        k_max > PDS_CBF_MAX_K) {
        return PDS_ERR_ARG;
    }

    need = (theta_f > f_max) ? theta_f : f_max;
    while (c <= PDS_CBF_MAX_C && ((1u << c) - 1u) < need) {
        c++;
    }
    if (c > PDS_CBF_MAX_C) {
        return PDS_ERR_ARG;
    }

    out->c = c;
    out->m = pds_cbf_counters_for(buf_len, c);
    if (out->m == 0u) {
        return PDS_ERR_BUF;
    }

    for (k = 1u; k <= PDS_CBF_K_SEARCH_MAX; k++) {
        const double p = pds_cbf_pfp(theta_f, k, out->m, n_d);
        if (p < best) { /* strict: ties keep the smaller k */
            best = p;
            best_k = k;
        }
    }
    out->k_opt = best_k;
    out->k = (best_k < k_max) ? best_k : k_max;
    out->p_fp = pds_cbf_pfp(theta_f, out->k, out->m, n_d);
    return PDS_OK;
}

double pds_cbf_saturation_point(uint32_t m, uint32_t k)
{
    if (m == 0u || k == 0u) {
        return 0.0;
    }
    return ((double)m / (double)k) * log((double)m);
}
