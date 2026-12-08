#ifndef PDS_RUNNER_COUNTMAP_H
#define PDS_RUNNER_COUNTMAP_H

#include <stdint.h>

/* Exact per-key event counter (uint32 key -> uint32 count) used for the
 * evaluation bookkeeping and for the `exact` reference detector. Host-only
 * (uses malloc); never part of pds_core.
 *
 * Entries are stored densely in first-seen order, indexed by an
 * open-addressing table that grows by doubling. clear() is O(size), so a
 * map that once grew large does not penalise later small windows. */

typedef struct countmap {
    uint32_t *keys;   /* dense, first-seen order */
    uint32_t *counts; /* parallel to keys */
    uint32_t *slots;  /* table slot of each dense entry (for O(size) clear) */
    uint32_t *table;  /* 0 = empty, otherwise dense index + 1 */
    uint32_t size;
    uint32_t dense_cap;
    uint32_t table_cap; /* power of two */
} countmap_t;

/* Returns 0 on success, -1 on allocation failure. */
int countmap_init(countmap_t *m);
void countmap_free(countmap_t *m);
void countmap_clear(countmap_t *m);

/* Increment `key` and return its new count; returns 0 on allocation failure
 * (a real count is never 0). */
uint32_t countmap_inc(countmap_t *m, uint32_t key);

/* Current count of `key` (0 if absent). */
uint32_t countmap_get(const countmap_t *m, uint32_t key);

uint32_t countmap_size(const countmap_t *m);

/* i-th entry in first-seen order; requires i < size. */
void countmap_entry(const countmap_t *m, uint32_t i, uint32_t *key,
                    uint32_t *count);

#endif /* PDS_RUNNER_COUNTMAP_H */
