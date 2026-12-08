#include "pds/cbf.h"

#include <math.h>
#include <string.h>

uint32_t pds_cbf_counters_for(size_t buf_len, uint32_t c)
{
    uint64_t m;

    if (c == 0u || c > PDS_CBF_MAX_C) {
        return 0u;
    }
    m = ((uint64_t)buf_len * 8u) / c;
    if (m > UINT32_MAX) {
        return 0u;
    }
    return (uint32_t)m;
}

/* Counter `idx` lives at bits [idx*c, idx*c + c) of the buffer. Since
 * c <= 8 it spans at most two bytes; the second byte is only touched when
 * the counter actually crosses a byte boundary, so with idx < m the access
 * never goes past buf_len (the counter's last bit is < 8 * buf_len). */
static uint32_t counter_get(const pds_cbf_t *f, uint32_t idx)
{
    const uint64_t bit = (uint64_t)idx * f->c;
    const size_t byte = (size_t)(bit >> 3);
    const uint32_t shift = (uint32_t)(bit & 7u);
    uint32_t v = (uint32_t)f->buf[byte] >> shift;

    if (shift + f->c > 8u) {
        v |= (uint32_t)f->buf[byte + 1u] << (8u - shift);
    }
    return v & f->max_count;
}

static void counter_set(pds_cbf_t *f, uint32_t idx, uint32_t value)
{
    const uint64_t bit = (uint64_t)idx * f->c;
    const size_t byte = (size_t)(bit >> 3);
    const uint32_t shift = (uint32_t)(bit & 7u);
    const uint32_t mask = f->max_count << shift; /* may exceed 8 bits */

    f->buf[byte] = (uint8_t)(((uint32_t)f->buf[byte] & ~mask & 0xFFu) |
                             ((value << shift) & 0xFFu));
    if (shift + f->c > 8u) {
        f->buf[byte + 1u] = (uint8_t)(((uint32_t)f->buf[byte + 1u] & ~(mask >> 8)) |
                                      ((value << shift) >> 8));
    }
}

pds_status_t pds_cbf_init(pds_cbf_t *cbf, uint8_t *buf, size_t buf_len,
                          uint32_t c, uint32_t k, uint64_t seed)
{
    uint32_t m;

    if (cbf == NULL || buf == NULL) {
        return PDS_ERR_ARG;
    }
    if (c == 0u || c > PDS_CBF_MAX_C || k == 0u || k > PDS_CBF_MAX_K) {
        return PDS_ERR_ARG;
    }
    m = pds_cbf_counters_for(buf_len, c);
    if (m == 0u) {
        return PDS_ERR_BUF;
    }

    memset(buf, 0, buf_len);
    cbf->buf = buf;
    cbf->buf_len = buf_len;
    cbf->m = m;
    cbf->c = c;
    cbf->k = k;
    cbf->max_count = (1u << c) - 1u;
    cbf->zeros = m;
    return pds_uhash_derive(cbf->h, k, seed);
}

static void indices(const pds_cbf_t *f, uint32_t key, uint32_t idx[PDS_CBF_MAX_K])
{
    uint32_t i;
    for (i = 0; i < f->k; i++) {
        idx[i] = pds_uhash_eval(&f->h[i], key, f->m);
    }
}

static void increment_all(pds_cbf_t *f, const uint32_t idx[PDS_CBF_MAX_K])
{
    uint32_t i;
    for (i = 0; i < f->k; i++) {
        const uint32_t v = counter_get(f, idx[i]);
        if (v < f->max_count) {
            if (v == 0u) {
                f->zeros--; /* 0 -> 1: V is maintained incrementally */
            }
            counter_set(f, idx[i], v + 1u);
        }
    }
}

static bool all_at_least(const pds_cbf_t *f, const uint32_t idx[PDS_CBF_MAX_K],
                         uint32_t theta)
{
    uint32_t i;
    for (i = 0; i < f->k; i++) {
        if (counter_get(f, idx[i]) < theta) {
            return false;
        }
    }
    return true;
}

static bool theta_valid(const pds_cbf_t *f, uint32_t theta)
{
    return theta >= 1u && theta <= f->max_count;
}

pds_status_t pds_cbf_insert(pds_cbf_t *cbf, uint32_t key)
{
    uint32_t idx[PDS_CBF_MAX_K];

    if (cbf == NULL || cbf->buf == NULL) {
        return PDS_ERR_ARG;
    }
    indices(cbf, key, idx);
    increment_all(cbf, idx);
    return PDS_OK;
}

pds_status_t pds_cbf_query(const pds_cbf_t *cbf, uint32_t key, uint32_t theta,
                           bool *over)
{
    uint32_t idx[PDS_CBF_MAX_K];

    if (cbf == NULL || cbf->buf == NULL || over == NULL || !theta_valid(cbf, theta)) {
        return PDS_ERR_ARG;
    }
    indices(cbf, key, idx);
    *over = all_at_least(cbf, idx, theta);
    return PDS_OK;
}

pds_status_t pds_cbf_insert_then_query(pds_cbf_t *cbf, uint32_t key,
                                       uint32_t theta, bool *over)
{
    uint32_t idx[PDS_CBF_MAX_K];

    if (cbf == NULL || cbf->buf == NULL || over == NULL || !theta_valid(cbf, theta)) {
        return PDS_ERR_ARG;
    }
    indices(cbf, key, idx); /* hashed once, shared by both phases */
    increment_all(cbf, idx);
    *over = all_at_least(cbf, idx, theta);
    return PDS_OK;
}

pds_status_t pds_cbf_reset(pds_cbf_t *cbf)
{
    if (cbf == NULL || cbf->buf == NULL) {
        return PDS_ERR_ARG;
    }
    memset(cbf->buf, 0, cbf->buf_len);
    cbf->zeros = cbf->m;
    return PDS_OK;
}

uint32_t pds_cbf_counter(const pds_cbf_t *cbf, uint32_t idx)
{
    if (cbf == NULL || cbf->buf == NULL || idx >= cbf->m) {
        return 0u;
    }
    return counter_get(cbf, idx);
}

uint32_t pds_cbf_zero_counters(const pds_cbf_t *cbf)
{
    return (cbf == NULL) ? 0u : cbf->zeros;
}

pds_status_t pds_cbf_cardinality(const pds_cbf_t *cbf, double *n_hat)
{
    if (cbf == NULL || n_hat == NULL) {
        return PDS_ERR_ARG;
    }
    if (cbf->zeros == 0u) {
        return PDS_ERR_SATURATED;
    }
    *n_hat = ((double)cbf->m / (double)cbf->k) *
             log((double)cbf->m / (double)cbf->zeros);
    return PDS_OK;
}

size_t pds_cbf_array_bytes(const pds_cbf_t *cbf)
{
    return (cbf == NULL) ? 0u : cbf->buf_len;
}
