#ifndef PDS_RUNNER_DETECTOR_H
#define PDS_RUNNER_DETECTOR_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "countmap.h"
#include "pds/cbf.h"
#include "pds/cms.h"

/* Per-window detector (thesis algorithm), host-only wrapper around the pure
 * core structures:
 *
 *   begin_window: R = 0, alarm_f = false, reset structure
 *   event(src):   R += 1; over = structure.insert_then_query(src, theta_f);
 *                 alarm_f |= over
 *   end_window:   D_hat = structure.LC_estimate (saturated if V == 0)
 *                 alarm_d = saturated || D_hat >= theta_D
 *                 alarm   = R >= theta_R && (alarm_f || alarm_d)
 *
 * Besides the structure under test, the detector keeps an exact per-window
 * source -> count map. That map is evaluation bookkeeping (true counts for
 * the per-source records), not part of the detector; for DET_EXACT it *is*
 * the structure (the reference detector). */

typedef enum det_kind { DET_CBF = 0, DET_CMS = 1, DET_EXACT = 2 } det_kind_t;

#define DET_DESIGN_N_D 1000u /* n_d used to pick k_opt for the CBF */
#define DET_CBF_K_MAX 8u
#define DET_CMS_ROWS 4u

typedef struct det_config {
    det_kind_t kind;
    size_t budget; /* B: bytes of the counter array (cbf/cms); ignored for exact */
    uint64_t seed; /* hash functions; the same seed feeds CBF and CMS */
    uint32_t theta_R;
    uint32_t theta_f;
    uint32_t theta_D;
    uint32_t f_max; /* largest per-source count seen in calibration (sets c) */
} det_config_t;

/* Geometry actually used (fields not applicable to the structure are 0). */
typedef struct det_info {
    uint32_t c, m, k; /* CBF */
    uint32_t d, w;    /* CMS */
    size_t array_bytes;
} det_info_t;

typedef struct det_window {
    uint32_t R;
    bool alarm_f;
    double D_hat; /* +inf when saturated */
    bool saturated;
    bool alarm_d;
    bool alarm;
} det_window_t;

typedef struct detector {
    det_config_t cfg;
    det_info_t info;
    pds_cbf_t cbf;
    pds_cms_t cms;
    uint8_t *cbf_buf;
    uint32_t *cms_buf;
    countmap_t truth;
    uint32_t R;
    bool alarm_f;
} detector_t;

/* Returns 0 on success, non-zero for an invalid configuration or an
 * allocation failure. */
int det_init(detector_t *d, const det_config_t *cfg);
void det_free(detector_t *d);
void det_info(const detector_t *d, det_info_t *out);

void det_begin_window(detector_t *d);
void det_event(detector_t *d, uint32_t src);
void det_end_window(detector_t *d, det_window_t *out);

/* Pure decision rule: sets *alarm_d and returns the final alarm. */
bool det_alarm_logic(const det_config_t *cfg, uint32_t R, bool alarm_f,
                     bool saturated, double D_hat, bool *alarm_d);

/* Visit every distinct source of the window just ended (first-seen order):
 * its exact count, whether the structure reports count >= theta_f for it at
 * window end, and the CMS min estimate (0 for CBF, the true count for
 * exact). Valid between det_end_window() and the next det_begin_window(). */
typedef void (*det_source_fn)(void *ctx, uint32_t src, uint32_t true_count,
                              bool flagged, uint32_t est);
void det_each_source(const detector_t *d, det_source_fn fn, void *ctx);

#endif /* PDS_RUNNER_DETECTOR_H */
