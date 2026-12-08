#include "driver.h"

typedef struct fwd {
    const drv_sinks_t *sinks;
    uint32_t win;
} fwd_t;

static void fwd_source(void *ctx, uint32_t src, uint32_t true_count,
                       bool flagged, uint32_t est)
{
    fwd_t *f = (fwd_t *)ctx;
    f->sinks->on_source(f->sinks->ctx, f->win, src, true_count, flagged, est);
}

static void close_window(driver_t *drv)
{
    det_window_t w;
    fwd_t f;
    det_end_window(drv->det, &w);
    drv->sinks.on_window(drv->sinks.ctx, drv->cur, &w);
    f.sinks = &drv->sinks;
    f.win = drv->cur;
    det_each_source(drv->det, fwd_source, &f);
    drv->open = false;
}

static void open_window(driver_t *drv, uint32_t idx)
{
    drv->cur = idx;
    det_begin_window(drv->det);
    drv->open = true;
}

int drv_init(driver_t *drv, detector_t *det, int64_t start, int64_t end,
             int64_t T, const drv_sinks_t *sinks)
{
    int64_t n;
    if (end <= start || T <= 0) {
        return 1;
    }
    n = (end - start + T - 1) / T;
    if (n > (int64_t)UINT32_MAX) {
        return 2;
    }
    drv->det = det;
    drv->sinks = *sinks;
    drv->start = start;
    drv->end = end;
    drv->T = T;
    drv->n_windows = (uint32_t)n;
    drv->cur = 0u;
    drv->open = false;
    drv->accepted = 0u;
    drv->skipped = 0u;
    return 0;
}

uint32_t drv_n_windows(const driver_t *drv) { return drv->n_windows; }
uint64_t drv_accepted(const driver_t *drv) { return drv->accepted; }
uint64_t drv_skipped(const driver_t *drv) { return drv->skipped; }

int drv_push(driver_t *drv, int64_t t, uint32_t src)
{
    uint32_t w;
    if (t < drv->start || t >= drv->end) {
        drv->skipped++;
        return 0;
    }
    w = (uint32_t)((t - drv->start) / drv->T);
    if (!drv->open) {
        open_window(drv, 0u);
    }
    if (w < drv->cur) {
        return 1;
    }
    while (drv->cur < w) {
        uint32_t next = drv->cur + 1u;
        close_window(drv);
        open_window(drv, next);
    }
    det_event(drv->det, src);
    drv->accepted++;
    return 0;
}

void drv_finish(driver_t *drv)
{
    if (!drv->open) {
        open_window(drv, 0u);
    }
    for (;;) {
        close_window(drv);
        if (drv->cur + 1u >= drv->n_windows) {
            break;
        }
        open_window(drv, drv->cur + 1u);
    }
}
