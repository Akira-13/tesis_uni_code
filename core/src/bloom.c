#include "pds/bloom.h"

#include <stddef.h>
#include <string.h>

#include "pds/hash.h"

size_t pds_bloom_bytes_for(uint64_t m_bits)
{
    return (size_t)((m_bits + 7u) / 8u);
}

pds_status_t pds_bloom_init(pds_bloom_t *bf, uint8_t *buf, size_t buf_len,
                             uint64_t m_bits, uint32_t k, uint32_t seed)
{
    size_t required;

    if (bf == NULL || buf == NULL) {
        return PDS_ERR_ARG;
    }
    if (m_bits == 0u || k == 0u || k > PDS_BLOOM_MAX_K) {
        return PDS_ERR_ARG;
    }

    required = pds_bloom_bytes_for(m_bits);
    if (buf_len < required) {
        return PDS_ERR_BUF;
    }

    memset(buf, 0, buf_len);

    bf->buf = buf;
    bf->buf_len = buf_len;
    bf->m_bits = m_bits;
    bf->k = k;
    bf->seed = seed;
    bf->n_added = 0u;

    return PDS_OK;
}

static void bit_set(uint8_t *buf, uint64_t idx)
{
    buf[idx / 8u] |= (uint8_t)(1u << (idx % 8u));
}

static bool bit_test(const uint8_t *buf, uint64_t idx)
{
    return (buf[idx / 8u] & (uint8_t)(1u << (idx % 8u))) != 0u;
}

static void bloom_indices(const pds_bloom_t *bf, const void *key, size_t key_len,
                           uint64_t indices[PDS_BLOOM_MAX_K])
{
    uint64_t h1 = 0;
    uint64_t h2 = 0;
    uint32_t i;

    pds_murmur3_x64_128(key, key_len, bf->seed, &h1, &h2);
    h2 |= 1u; /* Kirsch-Mitzenmacher: force h2 odd for full coverage of m. */

    for (i = 0; i < bf->k; i++) {
        indices[i] = (h1 + (uint64_t)i * h2) % bf->m_bits;
    }
}

pds_status_t pds_bloom_add(pds_bloom_t *bf, const void *key, size_t key_len)
{
    uint64_t indices[PDS_BLOOM_MAX_K];
    uint32_t i;

    if (bf == NULL || bf->buf == NULL || key == NULL) {
        return PDS_ERR_ARG;
    }

    bloom_indices(bf, key, key_len, indices);
    for (i = 0; i < bf->k; i++) {
        bit_set(bf->buf, indices[i]);
    }
    bf->n_added++;

    return PDS_OK;
}

pds_status_t pds_bloom_contains(const pds_bloom_t *bf, const void *key,
                                 size_t key_len, bool *out_present)
{
    uint64_t indices[PDS_BLOOM_MAX_K];
    uint32_t i;

    if (bf == NULL || bf->buf == NULL || key == NULL || out_present == NULL) {
        return PDS_ERR_ARG;
    }

    bloom_indices(bf, key, key_len, indices);
    for (i = 0; i < bf->k; i++) {
        if (!bit_test(bf->buf, indices[i])) {
            *out_present = false;
            return PDS_OK;
        }
    }
    *out_present = true;

    return PDS_OK;
}

pds_status_t pds_bloom_test_and_add(pds_bloom_t *bf, const void *key,
                                     size_t key_len, bool *out_was_present)
{
    uint64_t indices[PDS_BLOOM_MAX_K];
    uint32_t i;
    bool all_set = true;

    if (bf == NULL || bf->buf == NULL || key == NULL || out_was_present == NULL) {
        return PDS_ERR_ARG;
    }

    bloom_indices(bf, key, key_len, indices);
    for (i = 0; i < bf->k; i++) {
        if (!bit_test(bf->buf, indices[i])) {
            all_set = false;
        }
        bit_set(bf->buf, indices[i]);
    }
    bf->n_added++;

    *out_was_present = all_set;

    return PDS_OK;
}

pds_status_t pds_bloom_reset(pds_bloom_t *bf)
{
    if (bf == NULL || bf->buf == NULL) {
        return PDS_ERR_ARG;
    }

    memset(bf->buf, 0, bf->buf_len);
    bf->n_added = 0u;

    return PDS_OK;
}

size_t pds_bloom_memory_bytes(const pds_bloom_t *bf)
{
    if (bf == NULL) {
        return 0u;
    }
    return bf->buf_len;
}

uint32_t pds_bloom_fill_permille(const pds_bloom_t *bf)
{
    uint64_t set_bits = 0u;
    uint64_t idx;

    if (bf == NULL || bf->buf == NULL || bf->m_bits == 0u) {
        return 0u;
    }

    for (idx = 0; idx < bf->m_bits; idx++) {
        if (bit_test(bf->buf, idx)) {
            set_bits++;
        }
    }

    return (uint32_t)((set_bits * 1000u) / bf->m_bits);
}
