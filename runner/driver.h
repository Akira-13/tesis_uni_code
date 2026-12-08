#ifndef PDS_RUNNER_DRIVER_H
#define PDS_RUNNER_DRIVER_H

#include <stdbool.h>
#include <stdint.h>

#include "detector.h"

/* Window sequencer: feeds a time-sorted event stream to a detector, one
 * window of T microseconds at a time, aligned to the evaluation-interval
 * start. Windows are half-open [start + i*T, start + (i+1)*T), so an event
 * exactly on a boundary belongs to the next window. Every window of
 * [start, end) is emitted, including empty ones (the last one may be
 * partial: ceil((end - start) / T) windows). Events outside [start, end) are
 * skipped and counted. No I/O here: results go out through callbacks. */

typedef struct drv_sinks {
    void (*on_window)(void *ctx, uint32_t idx, const det_window_t *w);
    void (*on_source)(void *ctx, uint32_t win, uint32_t src, uint32_t true_count,
                      bool flagged, uint32_t est);
    void *ctx;
} drv_sinks_t;

typedef struct driver {
    detector_t *det;
    drv_sinks_t sinks;
    int64_t start, end, T;
    uint32_t n_windows;
    uint32_t cur;       /* index of the open window */
    bool open;
    uint64_t accepted, skipped;
} driver_t;

/* 0 on success; non-zero if end <= start, T <= 0, or the window count does
 * not fit in 32 bits. */
int drv_init(driver_t *drv, detector_t *det, int64_t start, int64_t end,
             int64_t T, const drv_sinks_t *sinks);
uint32_t drv_n_windows(const driver_t *drv);
uint64_t drv_accepted(const driver_t *drv);
uint64_t drv_skipped(const driver_t *drv);

/* 0 on success, non-zero if the event belongs to a window earlier than the
 * current one (input not sorted). */
int drv_push(driver_t *drv, int64_t t, uint32_t src);

/* Close the open window and emit every remaining (empty) window. */
void drv_finish(driver_t *drv);

#endif /* PDS_RUNNER_DRIVER_H */
