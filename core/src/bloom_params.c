#include "pds/bloom_params.h"

#include <math.h>
#include <stddef.h>

pds_status_t pds_bloom_params_for(uint64_t n, double p, uint64_t *m_bits,
                                   uint32_t *k)
{
    double m_real;
    double k_real;

    if (m_bits == NULL || k == NULL) {
        return PDS_ERR_ARG;
    }
    if (n == 0u) {
        return PDS_ERR_ARG;
    }
    if (!(p > 0.0) || !(p < 1.0)) {
        return PDS_ERR_ARG;
    }

    m_real = ceil(-(double)n * log(p) / (log(2.0) * log(2.0)));
    *m_bits = (uint64_t)m_real;

    k_real = round(((double)*m_bits / (double)n) * log(2.0));
    if (k_real < 1.0) {
        k_real = 1.0;
    }
    *k = (uint32_t)k_real;

    return PDS_OK;
}

double pds_bloom_expected_fpr(uint64_t m, uint32_t k, uint64_t n)
{
    double exponent = -((double)k * (double)n) / (double)m;
    return pow(1.0 - exp(exponent), (double)k);
}
