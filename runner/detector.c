#include "detector.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "pds/cbf_params.h"
#include "pds/status.h"

bool det_alarm_logic(const det_config_t *cfg, uint32_t R, bool alarm_f,
                     bool saturated, double D_hat, bool *alarm_d)
{
    bool ad = saturated || D_hat >= (double)cfg->theta_D;
    *alarm_d = ad;
    return R >= cfg->theta_R && (alarm_f || ad);
}

int det_init(detector_t *d, const det_config_t *cfg)
{
    memset(d, 0, sizeof(*d));
    d->cfg = *cfg;
    if (cfg->theta_f == 0u) {
        return 1;
    }
    if (countmap_init(&d->truth) != 0) {
        return 2;
    }

    if (cfg->kind == DET_CBF) {
        pds_cbf_params_t p;
        if (cfg->budget == 0u ||
            pds_cbf_params(cfg->budget, cfg->theta_f, cfg->f_max, DET_DESIGN_N_D,
                           DET_CBF_K_MAX, &p) != PDS_OK) {
            goto fail;
        }
        d->cbf_buf = (uint8_t *)malloc(cfg->budget);
        if (!d->cbf_buf ||
            pds_cbf_init(&d->cbf, d->cbf_buf, cfg->budget, p.c, p.k, cfg->seed) != PDS_OK) {
            goto fail;
        }
        d->info.c = p.c;
        d->info.m = d->cbf.m;
        d->info.k = p.k;
        d->info.array_bytes = pds_cbf_array_bytes(&d->cbf);
    } else if (cfg->kind == DET_CMS) {
        if (cfg->budget == 0u) {
            goto fail;
        }
        d->cms_buf = (uint32_t *)malloc(cfg->budget);
        if (!d->cms_buf ||
            pds_cms_init(&d->cms, d->cms_buf, cfg->budget, DET_CMS_ROWS, cfg->seed) != PDS_OK) {
            goto fail;
        }
        d->info.d = d->cms.d;
        d->info.w = d->cms.w;
        d->info.array_bytes = pds_cms_array_bytes(&d->cms);
    } else if (cfg->kind != DET_EXACT) {
        goto fail;
    }
    return 0;

fail:
    det_free(d);
    return 3;
}

void det_free(detector_t *d)
{
    countmap_free(&d->truth);
    free(d->cbf_buf);
    free(d->cms_buf);
    d->cbf_buf = NULL;
    d->cms_buf = NULL;
}

void det_info(const detector_t *d, det_info_t *out)
{
    *out = d->info;
}

void det_begin_window(detector_t *d)
{
    d->R = 0u;
    d->alarm_f = false;
    countmap_clear(&d->truth);
    if (d->cfg.kind == DET_CBF) {
        (void)pds_cbf_reset(&d->cbf);
    } else if (d->cfg.kind == DET_CMS) {
        (void)pds_cms_reset(&d->cms);
    }
}

void det_event(detector_t *d, uint32_t src)
{
    bool over = false;
    uint32_t cnt = countmap_inc(&d->truth, src);
    d->R++;
    switch (d->cfg.kind) {
    case DET_CBF:
        (void)pds_cbf_insert_then_query(&d->cbf, src, d->cfg.theta_f, &over);
        break;
    case DET_CMS: {
        uint32_t est = 0u;
        (void)pds_cms_insert_then_estimate(&d->cms, src, &est);
        over = est >= d->cfg.theta_f;
        break;
    }
    case DET_EXACT:
        over = cnt >= d->cfg.theta_f;
        break;
    }
    if (over) {
        d->alarm_f = true;
    }
}

void det_end_window(detector_t *d, det_window_t *out)
{
    double n_hat = 0.0;
    bool saturated = false;

    switch (d->cfg.kind) {
    case DET_CBF:
        saturated = pds_cbf_cardinality(&d->cbf, &n_hat) == PDS_ERR_SATURATED;
        break;
    case DET_CMS:
        saturated = pds_cms_cardinality(&d->cms, &n_hat) == PDS_ERR_SATURATED;
        break;
    case DET_EXACT:
        n_hat = (double)countmap_size(&d->truth);
        break;
    }
    if (saturated) {
        n_hat = INFINITY;
    }
    out->R = d->R;
    out->alarm_f = d->alarm_f;
    out->D_hat = n_hat;
    out->saturated = saturated;
    out->alarm = det_alarm_logic(&d->cfg, d->R, d->alarm_f, saturated, n_hat,
                                 &out->alarm_d);
}

void det_each_source(const detector_t *d, det_source_fn fn, void *ctx)
{
    uint32_t i;
    for (i = 0; i < countmap_size(&d->truth); i++) {
        uint32_t src, cnt, est = 0u;
        bool flagged = false;
        countmap_entry(&d->truth, i, &src, &cnt);
        switch (d->cfg.kind) {
        case DET_CBF:
            (void)pds_cbf_query(&d->cbf, src, d->cfg.theta_f, &flagged);
            break;
        case DET_CMS:
            (void)pds_cms_estimate(&d->cms, src, &est);
            flagged = est >= d->cfg.theta_f;
            break;
        case DET_EXACT:
            est = cnt;
            flagged = cnt >= d->cfg.theta_f;
            break;
        }
        fn(ctx, src, cnt, flagged, est);
    }
}
