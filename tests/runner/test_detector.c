#include <math.h>
#include <string.h>

#include "unity.h"
#include "detector.h"

void setUp(void) {}
void tearDown(void) {}

static det_config_t cfg_of(det_kind_t kind, size_t budget)
{
    det_config_t c;
    memset(&c, 0, sizeof(c));
    c.kind = kind;
    c.budget = budget;
    c.seed = 1u;
    c.theta_R = 4u;
    c.theta_f = 3u;
    c.theta_D = 2u;
    c.f_max = 20u;
    return c;
}

/* Collects the per-source records of one window. */
typedef struct {
    uint32_t src[64];
    uint32_t true_count[64];
    bool flagged[64];
    uint32_t est[64];
    uint32_t n;
} collected_t;

static void collect(void *ctx, uint32_t src, uint32_t true_count, bool flagged,
                    uint32_t est)
{
    collected_t *c = (collected_t *)ctx;
    c->src[c->n] = src;
    c->true_count[c->n] = true_count;
    c->flagged[c->n] = flagged;
    c->est[c->n] = est;
    c->n++;
}

/* ---- alarm logic truth table ------------------------------------------------------ */

static void test_alarm_truth_table(void)
{
    det_config_t c = cfg_of(DET_EXACT, 0u); /* theta_R = 4, theta_D = 2 */
    bool alarm_d = false;
    uint32_t R;
    int f, d_high;

    for (R = 3u; R <= 4u; R++) {
        for (f = 0; f <= 1; f++) {
            for (d_high = 0; d_high <= 1; d_high++) {
                double D_hat = d_high ? 2.0 : 1.0;
                bool want_d = d_high != 0;
                bool want = (R >= 4u) && (f || want_d);
                bool got = det_alarm_logic(&c, R, f != 0, false, D_hat, &alarm_d);
                TEST_ASSERT_EQUAL(want_d, alarm_d);
                TEST_ASSERT_EQUAL(want, got);
            }
        }
    }
}

static void test_alarm_d_fires_at_threshold_exactly(void)
{
    det_config_t c = cfg_of(DET_EXACT, 0u);
    bool alarm_d = true;
    det_alarm_logic(&c, 10u, false, false, 1.999, &alarm_d);
    TEST_ASSERT_FALSE(alarm_d);
    det_alarm_logic(&c, 10u, false, false, 2.0, &alarm_d);
    TEST_ASSERT_TRUE(alarm_d);
}

static void test_saturation_forces_alarm_d_but_not_alarm_below_theta_R(void)
{
    det_config_t c = cfg_of(DET_EXACT, 0u);
    bool alarm_d = false;
    bool got = det_alarm_logic(&c, 10u, false, true, 0.0, &alarm_d);
    TEST_ASSERT_TRUE(alarm_d);
    TEST_ASSERT_TRUE(got);
    got = det_alarm_logic(&c, 3u, false, true, 0.0, &alarm_d);
    TEST_ASSERT_TRUE(alarm_d);
    TEST_ASSERT_FALSE(got);
}

/* ---- init and parameters ---------------------------------------------------------- */

static void test_init_rejects_bad_configs(void)
{
    detector_t d;
    det_config_t c = cfg_of(DET_CBF, 4096u);
    c.theta_f = 0u;
    TEST_ASSERT_NOT_EQUAL(0, det_init(&d, &c));
    c = cfg_of(DET_CBF, 0u);
    TEST_ASSERT_NOT_EQUAL(0, det_init(&d, &c));
    c = cfg_of(DET_CMS, 8u); /* less than one counter per row */
    TEST_ASSERT_NOT_EQUAL(0, det_init(&d, &c));
}

static void test_cbf_geometry_for_4kb(void)
{
    detector_t d;
    det_info_t info;
    det_config_t c = cfg_of(DET_CBF, 4096u);
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_info(&d, &info);
    TEST_ASSERT_EQUAL_UINT32(5u, info.c);              /* max(theta_f, f_max) = 20 -> 5 bits */
    TEST_ASSERT_EQUAL_UINT32(6553u, info.m);           /* floor(8 * 4096 / 5) */
    TEST_ASSERT_TRUE(info.k >= 1u && info.k <= 8u);
    TEST_ASSERT_EQUAL_UINT32(4096u, (uint32_t)info.array_bytes);
    det_free(&d);
}

static void test_cms_geometry_for_4kb(void)
{
    detector_t d;
    det_info_t info;
    det_config_t c = cfg_of(DET_CMS, 4096u);
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_info(&d, &info);
    TEST_ASSERT_EQUAL_UINT32(4u, info.d);
    TEST_ASSERT_EQUAL_UINT32(256u, info.w);
    TEST_ASSERT_EQUAL_UINT32(4096u, (uint32_t)info.array_bytes);
    det_free(&d);
}

/* ---- exact reference: hand-computed values ----------------------------------------- */

static void test_exact_window_matches_hand_computation(void)
{
    detector_t d;
    det_window_t w;
    collected_t col;
    det_config_t c = cfg_of(DET_EXACT, 0u);
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));

    det_begin_window(&d);
    det_event(&d, 7u);
    det_event(&d, 7u);
    det_event(&d, 9u);
    det_event(&d, 7u);
    det_end_window(&d, &w);

    TEST_ASSERT_EQUAL_UINT32(4u, w.R);
    TEST_ASSERT_TRUE(w.alarm_f);        /* source 7 reached theta_f = 3 */
    TEST_ASSERT_FALSE(w.saturated);
    TEST_ASSERT_EQUAL_DOUBLE(2.0, w.D_hat);
    TEST_ASSERT_TRUE(w.alarm_d);        /* D = 2 >= theta_D = 2 */
    TEST_ASSERT_TRUE(w.alarm);          /* R = 4 >= theta_R = 4 */

    memset(&col, 0, sizeof(col));
    det_each_source(&d, collect, &col);
    TEST_ASSERT_EQUAL_UINT32(2u, col.n);
    TEST_ASSERT_EQUAL_UINT32(7u, col.src[0]);
    TEST_ASSERT_EQUAL_UINT32(3u, col.true_count[0]);
    TEST_ASSERT_TRUE(col.flagged[0]);
    TEST_ASSERT_EQUAL_UINT32(3u, col.est[0]);
    TEST_ASSERT_EQUAL_UINT32(9u, col.src[1]);
    TEST_ASSERT_EQUAL_UINT32(1u, col.true_count[1]);
    TEST_ASSERT_FALSE(col.flagged[1]);
    TEST_ASSERT_EQUAL_UINT32(1u, col.est[1]);
    det_free(&d);
}

static void test_empty_window_yields_zero_row_without_alarm(void)
{
    detector_t d;
    det_window_t w;
    det_kind_t kinds[3] = {DET_CBF, DET_CMS, DET_EXACT};
    int i;
    for (i = 0; i < 3; i++) {
        det_config_t c = cfg_of(kinds[i], 4096u);
        collected_t col;
        memset(&col, 0, sizeof(col));
        TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
        det_begin_window(&d);
        det_end_window(&d, &w);
        TEST_ASSERT_EQUAL_UINT32(0u, w.R);
        TEST_ASSERT_FALSE(w.alarm_f);
        TEST_ASSERT_FALSE(w.saturated);
        TEST_ASSERT_EQUAL_DOUBLE(0.0, w.D_hat);
        TEST_ASSERT_FALSE(w.alarm_d);
        TEST_ASSERT_FALSE(w.alarm);
        det_each_source(&d, collect, &col);
        TEST_ASSERT_EQUAL_UINT32(0u, col.n);
        det_free(&d);
    }
}

/* ---- sketches ---------------------------------------------------------------------- */

static void test_cbf_flags_a_heavy_source_and_estimates_small_d(void)
{
    detector_t d;
    det_window_t w;
    collected_t col;
    det_config_t c = cfg_of(DET_CBF, 4096u);
    c.theta_D = 100u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    det_event(&d, 12345u);
    det_event(&d, 12345u);
    det_event(&d, 12345u);
    det_end_window(&d, &w);
    TEST_ASSERT_EQUAL_UINT32(3u, w.R);
    TEST_ASSERT_TRUE(w.alarm_f);
    TEST_ASSERT_FALSE(w.saturated);
    TEST_ASSERT_DOUBLE_WITHIN(0.05, 1.0, w.D_hat);
    TEST_ASSERT_FALSE(w.alarm_d);
    TEST_ASSERT_FALSE(w.alarm); /* R = 3 < theta_R = 4 */
    memset(&col, 0, sizeof(col));
    det_each_source(&d, collect, &col);
    TEST_ASSERT_EQUAL_UINT32(1u, col.n);
    TEST_ASSERT_EQUAL_UINT32(3u, col.true_count[0]);
    TEST_ASSERT_TRUE(col.flagged[0]);
    TEST_ASSERT_EQUAL_UINT32(0u, col.est[0]); /* CBF has no count estimate */
    det_free(&d);
}

static void test_cbf_below_threshold_is_not_flagged(void)
{
    detector_t d;
    det_window_t w;
    det_config_t c = cfg_of(DET_CBF, 4096u);
    c.theta_D = 100u;
    c.theta_R = 1u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    det_event(&d, 5u);
    det_event(&d, 5u);
    det_end_window(&d, &w);
    TEST_ASSERT_FALSE(w.alarm_f);
    TEST_ASSERT_FALSE(w.alarm);
    det_free(&d);
}

static void test_cms_reports_estimates_and_flags(void)
{
    detector_t d;
    det_window_t w;
    collected_t col;
    det_config_t c = cfg_of(DET_CMS, 4096u);
    c.theta_D = 100u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    det_event(&d, 111u);
    det_event(&d, 111u);
    det_event(&d, 111u);
    det_event(&d, 222u);
    det_end_window(&d, &w);
    TEST_ASSERT_TRUE(w.alarm_f);
    TEST_ASSERT_TRUE(w.alarm); /* R = 4, alarm_f */
    TEST_ASSERT_DOUBLE_WITHIN(0.1, 2.0, w.D_hat);
    memset(&col, 0, sizeof(col));
    det_each_source(&d, collect, &col);
    TEST_ASSERT_EQUAL_UINT32(2u, col.n);
    TEST_ASSERT_EQUAL_UINT32(3u, col.true_count[0]);
    TEST_ASSERT_TRUE(col.est[0] >= 3u);   /* CMS never underestimates */
    TEST_ASSERT_TRUE(col.flagged[0]);
    TEST_ASSERT_EQUAL_UINT32(1u, col.true_count[1]);
    TEST_ASSERT_TRUE(col.est[1] >= 1u);
    det_free(&d);
}

/* ---- saturation -------------------------------------------------------------------- */

static void test_cbf_saturation_sets_alarm_d_and_infinite_estimate(void)
{
    detector_t d;
    det_window_t w;
    uint32_t i;
    det_config_t c = cfg_of(DET_CBF, 1u); /* a handful of counters */
    c.theta_D = 1000000u;                 /* unreachable unless saturated */
    c.theta_f = 3u;
    c.f_max = 3u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    for (i = 0; i < 200u; i++) {
        det_event(&d, 1000u + i);
    }
    det_end_window(&d, &w);
    TEST_ASSERT_TRUE(w.saturated);
    TEST_ASSERT_TRUE(isinf(w.D_hat));
    TEST_ASSERT_TRUE(w.alarm_d);
    TEST_ASSERT_TRUE(w.alarm);
    det_free(&d);
}

static void test_cms_saturation_sets_alarm_d(void)
{
    detector_t d;
    det_window_t w;
    det_config_t c = cfg_of(DET_CMS, 16u); /* w = 1: every row is full after one event */
    c.theta_D = 1000000u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    det_event(&d, 1u);
    det_event(&d, 2u);
    det_event(&d, 3u);
    det_event(&d, 4u);
    det_end_window(&d, &w);
    TEST_ASSERT_TRUE(w.saturated);
    TEST_ASSERT_TRUE(w.alarm_d);
    TEST_ASSERT_TRUE(w.alarm);
    det_free(&d);
}

/* ---- reset between windows --------------------------------------------------------- */

static void test_state_is_reset_between_windows(void)
{
    det_kind_t kinds[3] = {DET_CBF, DET_CMS, DET_EXACT};
    int i;
    for (i = 0; i < 3; i++) {
        detector_t d;
        det_window_t w;
        collected_t col;
        det_config_t c = cfg_of(kinds[i], 4096u);
        c.theta_D = 100u;
        TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));

        det_begin_window(&d);
        det_event(&d, 77u);
        det_event(&d, 77u);
        det_end_window(&d, &w);
        TEST_ASSERT_FALSE(w.alarm_f);

        det_begin_window(&d);
        det_event(&d, 77u);
        det_event(&d, 77u);
        det_end_window(&d, &w);
        TEST_ASSERT_EQUAL_UINT32(2u, w.R);       /* R restarted */
        TEST_ASSERT_FALSE(w.alarm_f);            /* count restarted: 2 < theta_f */
        TEST_ASSERT_DOUBLE_WITHIN(0.05, 1.0, w.D_hat);
        memset(&col, 0, sizeof(col));
        det_each_source(&d, collect, &col);
        TEST_ASSERT_EQUAL_UINT32(1u, col.n);
        TEST_ASSERT_EQUAL_UINT32(2u, col.true_count[0]);
        det_free(&d);
    }
}

static void test_alarm_f_does_not_leak_into_next_window(void)
{
    detector_t d;
    det_window_t w;
    det_config_t c = cfg_of(DET_CBF, 4096u);
    c.theta_D = 100u;
    c.theta_R = 1u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    det_begin_window(&d);
    det_event(&d, 8u);
    det_event(&d, 8u);
    det_event(&d, 8u);
    det_end_window(&d, &w);
    TEST_ASSERT_TRUE(w.alarm);
    det_begin_window(&d);
    det_event(&d, 9u);
    det_end_window(&d, &w);
    TEST_ASSERT_FALSE(w.alarm_f);
    TEST_ASSERT_FALSE(w.alarm);
    det_free(&d);
}

/* Same seed -> identical behaviour on identical input. */
static void test_deterministic_for_equal_seed(void)
{
    detector_t a, b;
    det_window_t wa, wb;
    uint32_t i;
    det_config_t c = cfg_of(DET_CBF, 1024u);
    c.theta_D = 1000000u;
    TEST_ASSERT_EQUAL_INT(0, det_init(&a, &c));
    TEST_ASSERT_EQUAL_INT(0, det_init(&b, &c));
    det_begin_window(&a);
    det_begin_window(&b);
    for (i = 0; i < 300u; i++) {
        det_event(&a, i * 7u);
        det_event(&b, i * 7u);
    }
    det_end_window(&a, &wa);
    det_end_window(&b, &wb);
    TEST_ASSERT_EQUAL_DOUBLE(wa.D_hat, wb.D_hat);
    TEST_ASSERT_EQUAL(wa.alarm_f, wb.alarm_f);
    det_free(&a);
    det_free(&b);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_alarm_truth_table);
    RUN_TEST(test_alarm_d_fires_at_threshold_exactly);
    RUN_TEST(test_saturation_forces_alarm_d_but_not_alarm_below_theta_R);
    RUN_TEST(test_init_rejects_bad_configs);
    RUN_TEST(test_cbf_geometry_for_4kb);
    RUN_TEST(test_cms_geometry_for_4kb);
    RUN_TEST(test_exact_window_matches_hand_computation);
    RUN_TEST(test_empty_window_yields_zero_row_without_alarm);
    RUN_TEST(test_cbf_flags_a_heavy_source_and_estimates_small_d);
    RUN_TEST(test_cbf_below_threshold_is_not_flagged);
    RUN_TEST(test_cms_reports_estimates_and_flags);
    RUN_TEST(test_cbf_saturation_sets_alarm_d_and_infinite_estimate);
    RUN_TEST(test_cms_saturation_sets_alarm_d);
    RUN_TEST(test_state_is_reset_between_windows);
    RUN_TEST(test_alarm_f_does_not_leak_into_next_window);
    RUN_TEST(test_deterministic_for_equal_seed);
    return UNITY_END();
}
