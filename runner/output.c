#include "output.h"

#include <stdio.h>
#include <string.h>

size_t out_format_window_row(char *buf, size_t cap, uint32_t idx,
                             const det_window_t *w)
{
    char dhat[40];
    int n;
    if (w->saturated) {
        dhat[0] = '\0';
    } else {
        (void)snprintf(dhat, sizeof(dhat), "%.6f", w->D_hat);
    }
    n = snprintf(buf, cap, "%u,%u,%d,%s,%d,%d,%d\n", (unsigned)idx,
                 (unsigned)w->R, w->alarm_f ? 1 : 0, dhat, w->saturated ? 1 : 0,
                 w->alarm_d ? 1 : 0, w->alarm ? 1 : 0);
    if (n < 0 || (size_t)n >= cap) {
        if (cap > 0u) {
            buf[0] = '\0';
        }
        return 0u;
    }
    return (size_t)n;
}

static void put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

void out_pack_source(uint8_t rec[OUT_SOURCE_RECORD_BYTES], uint32_t win,
                     uint32_t src, uint32_t true_count, bool flagged,
                     uint32_t est)
{
    memset(rec, 0, OUT_SOURCE_RECORD_BYTES);
    put_u32(rec + 0, win);
    put_u32(rec + 4, src);
    put_u32(rec + 8, true_count);
    rec[12] = flagged ? 1u : 0u;
    put_u32(rec + 16, est);
}
