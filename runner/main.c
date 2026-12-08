/* pds_run: stream one scenario's events through one detector configuration.
 *
 * Host-only tool (malloc/stdio/clock allowed). Memory use is fixed: a
 * 1 MiB read buffer, the structure under test and the per-window exact map.
 * See output.h for the output formats. */

#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "driver.h"
#include "output.h"

#define EVENT_RECORD_BYTES 16u
#define READ_RECORDS 65536u

typedef struct args {
    const char *events, *out_windows, *out_sources, *structure;
    int64_t eval_start, eval_end, T_us;
    uint64_t budget, seed;
    uint64_t theta_R, theta_f, theta_D, f_max;
    unsigned have;
} args_t;

enum {
    A_EVENTS = 1u << 0, A_START = 1u << 1, A_END = 1u << 2, A_T = 1u << 3,
    A_STRUCT = 1u << 4, A_BUDGET = 1u << 5, A_SEED = 1u << 6, A_TR = 1u << 7,
    A_TF = 1u << 8, A_TD = 1u << 9, A_FMAX = 1u << 10, A_OUTW = 1u << 11,
    A_OUTS = 1u << 12,
    A_ALL = (1u << 13) - 1u
};

typedef struct sink_ctx {
    FILE *fw, *fs;
    int err;
} sink_ctx_t;

static void on_window(void *ctx, uint32_t idx, const det_window_t *w)
{
    sink_ctx_t *s = (sink_ctx_t *)ctx;
    char row[160];
    size_t n = out_format_window_row(row, sizeof(row), idx, w);
    if (n == 0u || fwrite(row, 1, n, s->fw) != n) {
        s->err = 1;
    }
}

static void on_source(void *ctx, uint32_t win, uint32_t src, uint32_t true_count,
                      bool flagged, uint32_t est)
{
    sink_ctx_t *s = (sink_ctx_t *)ctx;
    uint8_t rec[OUT_SOURCE_RECORD_BYTES];
    out_pack_source(rec, win, src, true_count, flagged, est);
    if (fwrite(rec, 1, sizeof(rec), s->fs) != sizeof(rec)) {
        s->err = 1;
    }
}

static int parse_u64(const char *s, uint64_t *out)
{
    char *end = NULL;
    errno = 0;
    *out = strtoull(s, &end, 10);
    return errno == 0 && end != s && *end == '\0';
}

static int parse_i64(const char *s, int64_t *out)
{
    char *end = NULL;
    errno = 0;
    *out = strtoll(s, &end, 10);
    return errno == 0 && end != s && *end == '\0';
}

static int parse_args(int argc, char **argv, args_t *a)
{
    int i;
    memset(a, 0, sizeof(*a));
    for (i = 1; i + 1 < argc; i += 2) {
        const char *k = argv[i];
        const char *v = argv[i + 1];
        int ok = 1;
        if (!strcmp(k, "--events")) { a->events = v; a->have |= A_EVENTS; }
        else if (!strcmp(k, "--out-windows")) { a->out_windows = v; a->have |= A_OUTW; }
        else if (!strcmp(k, "--out-sources")) { a->out_sources = v; a->have |= A_OUTS; }
        else if (!strcmp(k, "--structure")) { a->structure = v; a->have |= A_STRUCT; }
        else if (!strcmp(k, "--eval-start-us")) { ok = parse_i64(v, &a->eval_start); a->have |= A_START; }
        else if (!strcmp(k, "--eval-end-us")) { ok = parse_i64(v, &a->eval_end); a->have |= A_END; }
        else if (!strcmp(k, "--T-us")) { ok = parse_i64(v, &a->T_us); a->have |= A_T; }
        else if (!strcmp(k, "--budget")) { ok = parse_u64(v, &a->budget); a->have |= A_BUDGET; }
        else if (!strcmp(k, "--seed")) { ok = parse_u64(v, &a->seed); a->have |= A_SEED; }
        else if (!strcmp(k, "--theta-R")) { ok = parse_u64(v, &a->theta_R); a->have |= A_TR; }
        else if (!strcmp(k, "--theta-f")) { ok = parse_u64(v, &a->theta_f); a->have |= A_TF; }
        else if (!strcmp(k, "--theta-D")) { ok = parse_u64(v, &a->theta_D); a->have |= A_TD; }
        else if (!strcmp(k, "--f-max")) { ok = parse_u64(v, &a->f_max); a->have |= A_FMAX; }
        else { fprintf(stderr, "unknown option %s\n", k); return 0; }
        if (!ok) {
            fprintf(stderr, "bad value for %s: %s\n", k, v);
            return 0;
        }
    }
    if (i != argc) {
        fprintf(stderr, "option %s needs a value\n", argv[argc - 1]);
        return 0;
    }
    if (a->have != A_ALL) {
        fprintf(stderr, "missing required options (have mask 0x%x)\n", a->have);
        return 0;
    }
    return 1;
}

static int structure_kind(const char *s, det_kind_t *k)
{
    if (!strcmp(s, "cbf")) { *k = DET_CBF; return 1; }
    if (!strcmp(s, "cms")) { *k = DET_CMS; return 1; }
    if (!strcmp(s, "exact")) { *k = DET_EXACT; return 1; }
    return 0;
}

static double now_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint32_t rd_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static int64_t rd_i64(const uint8_t *p)
{
    uint64_t v = (uint64_t)rd_u32(p) | ((uint64_t)rd_u32(p + 4) << 32);
    return (int64_t)v;
}

int main(int argc, char **argv)
{
    args_t a;
    det_config_t cfg;
    detector_t det;
    driver_t drv;
    drv_sinks_t sinks;
    sink_ctx_t sc;
    det_info_t info;
    FILE *fe, *fw, *fs;
    uint8_t *buf;
    double t0, wall;
    int rc = 0;
    size_t got;

    if (!parse_args(argc, argv, &a)) {
        return 2;
    }
    memset(&cfg, 0, sizeof(cfg));
    if (!structure_kind(a.structure, &cfg.kind)) {
        fprintf(stderr, "unknown structure %s\n", a.structure);
        return 2;
    }
    cfg.budget = (size_t)a.budget;
    cfg.seed = a.seed;
    cfg.theta_R = (uint32_t)a.theta_R;
    cfg.theta_f = (uint32_t)a.theta_f;
    cfg.theta_D = (uint32_t)a.theta_D;
    cfg.f_max = (uint32_t)a.f_max;

    if (det_init(&det, &cfg) != 0) {
        fprintf(stderr, "invalid detector configuration\n");
        return 2;
    }
    memset(&sc, 0, sizeof(sc));
    sinks.on_window = on_window;
    sinks.on_source = on_source;
    sinks.ctx = &sc;
    if (drv_init(&drv, &det, a.eval_start, a.eval_end, a.T_us, &sinks) != 0) {
        fprintf(stderr, "invalid evaluation interval or T\n");
        det_free(&det);
        return 2;
    }

    fe = fopen(a.events, "rb");
    fw = fopen(a.out_windows, "wb");
    fs = fopen(a.out_sources, "wb");
    buf = (uint8_t *)malloc((size_t)READ_RECORDS * EVENT_RECORD_BYTES);
    if (!fe || !fw || !fs || !buf) {
        fprintf(stderr, "cannot open files or allocate buffer: %s\n", strerror(errno));
        rc = 1;
        goto done;
    }
    sc.fw = fw;
    sc.fs = fs;
    fputs(OUT_WINDOWS_HEADER, fw);

    t0 = now_s();
    while ((got = fread(buf, EVENT_RECORD_BYTES, READ_RECORDS, fe)) > 0u) {
        size_t i;
        for (i = 0; i < got; i++) {
            const uint8_t *r = buf + i * EVENT_RECORD_BYTES;
            if (drv_push(&drv, rd_i64(r), rd_u32(r + 8)) != 0) {
                fprintf(stderr, "events are not sorted by time\n");
                rc = 1;
                goto done;
            }
        }
    }
    if (ferror(fe)) {
        fprintf(stderr, "read error on %s\n", a.events);
        rc = 1;
        goto done;
    }
    drv_finish(&drv);
    wall = now_s() - t0;

    if (sc.err || fclose(fw) != 0 || fclose(fs) != 0) {
        fprintf(stderr, "write error\n");
        fw = fs = NULL;
        rc = 1;
        goto done;
    }
    fw = fs = NULL;

    det_info(&det, &info);
    fprintf(stderr,
            "{\"structure\":\"%s\",\"budget\":%" PRIu64 ",\"seed\":%" PRIu64
            ",\"c\":%u,\"m\":%u,\"k\":%u,\"d\":%u,\"w\":%u,\"array_bytes\":%zu,"
            "\"n_windows\":%u,\"events_accepted\":%" PRIu64
            ",\"events_skipped\":%" PRIu64 ",\"wall_s\":%.6f,\"events_per_s\":%.0f}\n",
            a.structure, a.budget, a.seed, info.c, info.m, info.k, info.d,
            info.w, info.array_bytes, drv_n_windows(&drv), drv_accepted(&drv),
            drv_skipped(&drv), wall,
            wall > 0.0 ? (double)drv_accepted(&drv) / wall : 0.0);

done:
    if (fe) fclose(fe);
    if (fw) fclose(fw);
    if (fs) fclose(fs);
    free(buf);
    det_free(&det);
    return rc;
}
