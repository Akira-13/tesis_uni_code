#include "countmap.h"

#include <stdlib.h>
#include <string.h>

#define INITIAL_TABLE_CAP 1024u

static uint32_t mix32(uint32_t h)
{
    h ^= h >> 16;
    h *= 0x85EBCA6Bu;
    h ^= h >> 13;
    h *= 0xC2B2AE35u;
    h ^= h >> 16;
    return h;
}

int countmap_init(countmap_t *m)
{
    memset(m, 0, sizeof(*m));
    m->table_cap = INITIAL_TABLE_CAP;
    m->dense_cap = INITIAL_TABLE_CAP / 2u;
    m->table = (uint32_t *)calloc(m->table_cap, sizeof(uint32_t));
    m->keys = (uint32_t *)malloc(m->dense_cap * sizeof(uint32_t));
    m->counts = (uint32_t *)malloc(m->dense_cap * sizeof(uint32_t));
    m->slots = (uint32_t *)malloc(m->dense_cap * sizeof(uint32_t));
    if (!m->table || !m->keys || !m->counts || !m->slots) {
        countmap_free(m);
        return -1;
    }
    return 0;
}

void countmap_free(countmap_t *m)
{
    free(m->table);
    free(m->keys);
    free(m->counts);
    free(m->slots);
    memset(m, 0, sizeof(*m));
}

void countmap_clear(countmap_t *m)
{
    uint32_t i;
    for (i = 0; i < m->size; i++) {
        m->table[m->slots[i]] = 0u;
    }
    m->size = 0u;
}

/* Slot holding `key`, or the empty slot where it would go. */
static uint32_t find_slot(const countmap_t *m, uint32_t key)
{
    uint32_t mask = m->table_cap - 1u;
    uint32_t s = mix32(key) & mask;
    while (m->table[s] != 0u && m->keys[m->table[s] - 1u] != key) {
        s = (s + 1u) & mask;
    }
    return s;
}

static int grow(countmap_t *m)
{
    uint32_t new_cap = m->table_cap * 2u;
    uint32_t new_dense = new_cap / 2u;
    uint32_t i;
    uint32_t *table = (uint32_t *)calloc(new_cap, sizeof(uint32_t));
    uint32_t *keys = (uint32_t *)realloc(m->keys, new_dense * sizeof(uint32_t));
    uint32_t *counts = (uint32_t *)realloc(m->counts, new_dense * sizeof(uint32_t));
    uint32_t *slots = (uint32_t *)realloc(m->slots, new_dense * sizeof(uint32_t));
    if (keys) {
        m->keys = keys;
    }
    if (counts) {
        m->counts = counts;
    }
    if (slots) {
        m->slots = slots;
    }
    if (!table || !keys || !counts || !slots) {
        /* Dense arrays that did grow stay valid at the old logical capacity. */
        free(table);
        return -1;
    }
    free(m->table);
    m->table = table;
    m->table_cap = new_cap;
    m->dense_cap = new_dense;
    for (i = 0; i < m->size; i++) {
        uint32_t s = find_slot(m, m->keys[i]);
        m->table[s] = i + 1u;
        m->slots[i] = s;
    }
    return 0;
}

uint32_t countmap_inc(countmap_t *m, uint32_t key)
{
    uint32_t s = find_slot(m, key);
    uint32_t idx;
    if (m->table[s] != 0u) {
        idx = m->table[s] - 1u;
        return ++m->counts[idx];
    }
    if (m->size >= m->dense_cap) {
        if (grow(m) != 0) {
            return 0u;
        }
        s = find_slot(m, key);
    }
    idx = m->size++;
    m->keys[idx] = key;
    m->counts[idx] = 1u;
    m->slots[idx] = s;
    m->table[s] = idx + 1u;
    return 1u;
}

uint32_t countmap_get(const countmap_t *m, uint32_t key)
{
    uint32_t s = find_slot(m, key);
    return m->table[s] != 0u ? m->counts[m->table[s] - 1u] : 0u;
}

uint32_t countmap_size(const countmap_t *m)
{
    return m->size;
}

void countmap_entry(const countmap_t *m, uint32_t i, uint32_t *key,
                    uint32_t *count)
{
    *key = m->keys[i];
    *count = m->counts[i];
}
