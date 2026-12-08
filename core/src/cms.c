#include "pds/cms.h"

#include <math.h>
#include <string.h>

uint32_t pds_cms_width_for(size_t buf_bytes, uint32_t d)
{
    size_t w;

    if (d == 0u || d > PDS_CMS_MAX_D) {
        return 0u;
    }
    w = buf_bytes / ((size_t)4u * d);
    if (w > UINT32_MAX) {
        return 0u;
    }
    return (uint32_t)w;
}

pds_status_t pds_cms_init(pds_cms_t *cms, uint32_t *buf, size_t buf_bytes,
                          uint32_t d, uint64_t seed)
{
    uint32_t w;
    uint32_t r;

    if (cms == NULL || buf == NULL || d == 0u || d > PDS_CMS_MAX_D) {
        return PDS_ERR_ARG;
    }
    w = pds_cms_width_for(buf_bytes, d);
    if (w == 0u) {
        return PDS_ERR_BUF;
    }

    cms->cnt = buf;
    cms->d = d;
    cms->w = w;
    cms->bytes = (size_t)d * w * sizeof(uint32_t);
    memset(buf, 0, cms->bytes);
    for (r = 0; r < PDS_CMS_MAX_D; r++) {
        cms->zeros[r] = (r < d) ? w : 0u;
    }
    return pds_uhash_derive(cms->h, d, seed);
}

/* Increment the key's counter in every row (saturating) and return the
 * minimum of the post-increment values. */
static uint32_t increment_rows(pds_cms_t *s, uint32_t key)
{
    uint32_t min = UINT32_MAX;
    uint32_t r;

    for (r = 0; r < s->d; r++) {
        uint32_t *cell = &s->cnt[(size_t)r * s->w + pds_uhash_eval(&s->h[r], key, s->w)];
        if (*cell < UINT32_MAX) {
            if (*cell == 0u) {
                s->zeros[r]--; /* 0 -> 1: V_j is maintained incrementally */
            }
            (*cell)++;
        }
        if (*cell < min) {
            min = *cell;
        }
    }
    return min;
}

pds_status_t pds_cms_insert(pds_cms_t *cms, uint32_t key)
{
    if (cms == NULL || cms->cnt == NULL) {
        return PDS_ERR_ARG;
    }
    (void)increment_rows(cms, key);
    return PDS_OK;
}

pds_status_t pds_cms_estimate(const pds_cms_t *cms, uint32_t key, uint32_t *est)
{
    uint32_t min = UINT32_MAX;
    uint32_t r;

    if (cms == NULL || cms->cnt == NULL || est == NULL) {
        return PDS_ERR_ARG;
    }
    for (r = 0; r < cms->d; r++) {
        const uint32_t v = cms->cnt[(size_t)r * cms->w + pds_uhash_eval(&cms->h[r], key, cms->w)];
        if (v < min) {
            min = v;
        }
    }
    *est = min;
    return PDS_OK;
}

pds_status_t pds_cms_insert_then_estimate(pds_cms_t *cms, uint32_t key, uint32_t *est)
{
    if (cms == NULL || cms->cnt == NULL || est == NULL) {
        return PDS_ERR_ARG;
    }
    *est = increment_rows(cms, key);
    return PDS_OK;
}

pds_status_t pds_cms_reset(pds_cms_t *cms)
{
    uint32_t r;

    if (cms == NULL || cms->cnt == NULL) {
        return PDS_ERR_ARG;
    }
    memset(cms->cnt, 0, cms->bytes);
    for (r = 0; r < cms->d; r++) {
        cms->zeros[r] = cms->w;
    }
    return PDS_OK;
}

uint32_t pds_cms_counter(const pds_cms_t *cms, uint32_t row, uint32_t col)
{
    if (cms == NULL || cms->cnt == NULL || row >= cms->d || col >= cms->w) {
        return 0u;
    }
    return cms->cnt[(size_t)row * cms->w + col];
}

uint32_t pds_cms_row_zeros(const pds_cms_t *cms, uint32_t row)
{
    if (cms == NULL || row >= cms->d) {
        return 0u;
    }
    return cms->zeros[row];
}

pds_status_t pds_cms_cardinality(const pds_cms_t *cms, double *n_hat)
{
    double sum = 0.0;
    uint32_t r;

    if (cms == NULL || n_hat == NULL) {
        return PDS_ERR_ARG;
    }
    for (r = 0; r < cms->d; r++) {
        if (cms->zeros[r] == 0u) {
            return PDS_ERR_SATURATED;
        }
        sum += (double)cms->w * log((double)cms->w / (double)cms->zeros[r]);
    }
    *n_hat = sum / (double)cms->d;
    return PDS_OK;
}

size_t pds_cms_array_bytes(const pds_cms_t *cms)
{
    return (cms == NULL) ? 0u : cms->bytes;
}

double pds_cms_epsilon(uint32_t w)
{
    return (w == 0u) ? 0.0 : 2.718281828459045235360287 / (double)w; /* e / w */
}

double pds_cms_delta(uint32_t d)
{
    return exp(-(double)d);
}

double pds_cms_saturation_point(uint32_t w)
{
    return (w == 0u) ? 0.0 : (double)w * log((double)w);
}
