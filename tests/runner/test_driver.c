#include <string.h>

#include "unity.h"
#include "driver.h"

void setUp(void) {}
void tearDown(void) {}

#define MAX_W 16
#define MAX_S 64

typedef struct {
    uint32_t n_windows;
    uint32_t win_idx[MAX_W];
    det_window_t win[MAX_W];
    uint32_t n_sources;
    uint32_t src_win[MAX_S];
    uint32_t src[MAX_S];
    uint32_t true_count[MAX_S];
    bool flagged[MAX_S];
} log_t;

static void on_window(void *ctx, uint32_t idx, const det_window_t *w)
{
    log_t *l = (log_t *)ctx;
    l->win_idx[l->n_windows] = idx;
    l->win[l->n_windows] = *w;
    l->n_windows++;
}

static void on_source(void *ctx, uint32_t win, uint32_t src, uint32_t true_count,
                      bool flagged, uint32_t est)
{
    log_t *l = (log_t *)ctx;
    (void)est;
    l->src_win[l->n_sources] = win;
    l->src[l->n_sources] = src;
    l->true_count[l->n_sources] = true_count;
    l->flagged[l->n_sources] = flagged;
    l->n_sources++;
}

static det_config_t exact_cfg(void)
{
    det_config_t c;
    memset(&c, 0, sizeof(c));
    c.kind = DET_EXACT;
    c.theta_R = 3u;
    c.theta_f = 3u;
    c.theta_D = 100u;
    c.f_max = 20u;
    return c;
}

/* Eval interval [100, 140), T = 10 -> 4 windows. */
#define START 100
#define END 140
#define T 10

static void setup(detector_t *d, driver_t *drv, log_t *l)
{
    det_config_t c = exact_cfg();
    drv_sinks_t s;
    memset(l, 0, sizeof(*l));
    s.on_window = on_window;
    s.on_source = on_source;
    s.ctx = l;
    TEST_ASSERT_EQUAL_INT(0, det_init(d, &c));
    TEST_ASSERT_EQUAL_INT(0, drv_init(drv, d, START, END, T, &s));
}

static void test_window_count_is_ceil_of_interval_over_T(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    TEST_ASSERT_EQUAL_UINT32(4u, drv_n_windows(&drv));
    det_free(&d);
}

static void test_non_multiple_interval_gets_a_partial_last_window(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    det_config_t c = exact_cfg();
    drv_sinks_t s = {on_window, on_source, &l};
    memset(&l, 0, sizeof(l));
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    TEST_ASSERT_EQUAL_INT(0, drv_init(&drv, &d, 0, 25, 10, &s));
    TEST_ASSERT_EQUAL_UINT32(3u, drv_n_windows(&drv));
    drv_finish(&drv);
    TEST_ASSERT_EQUAL_UINT32(3u, l.n_windows);
    det_free(&d);
}

static void test_empty_windows_are_emitted_in_order(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    uint32_t i;
    setup(&d, &drv, &l);
    drv_finish(&drv); /* no events at all */
    TEST_ASSERT_EQUAL_UINT32(4u, l.n_windows);
    for (i = 0; i < 4u; i++) {
        TEST_ASSERT_EQUAL_UINT32(i, l.win_idx[i]);
        TEST_ASSERT_EQUAL_UINT32(0u, l.win[i].R);
        TEST_ASSERT_FALSE(l.win[i].alarm);
    }
    TEST_ASSERT_EQUAL_UINT32(0u, l.n_sources);
    det_free(&d);
}

static void test_event_at_boundary_goes_to_next_window(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 100, 1u));  /* first instant of window 0 */
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 109, 1u));  /* last instant of window 0 */
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 110, 1u));  /* boundary -> window 1 */
    drv_finish(&drv);
    TEST_ASSERT_EQUAL_UINT32(4u, l.n_windows);
    TEST_ASSERT_EQUAL_UINT32(2u, l.win[0].R);
    TEST_ASSERT_EQUAL_UINT32(1u, l.win[1].R);
    det_free(&d);
}

static void test_gap_of_several_windows_emits_each_empty_one(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 101, 1u));
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 135, 2u)); /* window 3 */
    drv_finish(&drv);
    TEST_ASSERT_EQUAL_UINT32(4u, l.n_windows);
    TEST_ASSERT_EQUAL_UINT32(1u, l.win[0].R);
    TEST_ASSERT_EQUAL_UINT32(0u, l.win[1].R);
    TEST_ASSERT_EQUAL_UINT32(0u, l.win[2].R);
    TEST_ASSERT_EQUAL_UINT32(1u, l.win[3].R);
    TEST_ASSERT_EQUAL_UINT32(2u, l.n_sources);
    TEST_ASSERT_EQUAL_UINT32(0u, l.src_win[0]);
    TEST_ASSERT_EQUAL_UINT32(3u, l.src_win[1]);
    det_free(&d);
}

static void test_events_outside_interval_are_skipped_and_counted(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 99, 1u));    /* before start */
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 105, 2u));
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 140, 3u));   /* == end: excluded */
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 500, 4u));
    drv_finish(&drv);
    TEST_ASSERT_EQUAL_UINT32(4u, l.n_windows);
    TEST_ASSERT_EQUAL_UINT32(1u, l.win[0].R);
    TEST_ASSERT_EQUAL_UINT64(3u, drv_skipped(&drv));
    TEST_ASSERT_EQUAL_UINT64(1u, drv_accepted(&drv));
    det_free(&d);
}

static void test_events_going_back_in_time_are_rejected(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    TEST_ASSERT_EQUAL_INT(0, drv_push(&drv, 125, 1u));
    TEST_ASSERT_NOT_EQUAL(0, drv_push(&drv, 105, 1u));
    det_free(&d);
}

static void test_sources_are_reported_per_window_with_true_counts(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    setup(&d, &drv, &l);
    drv_push(&drv, 100, 5u);
    drv_push(&drv, 101, 5u);
    drv_push(&drv, 102, 5u);
    drv_push(&drv, 103, 6u);
    drv_push(&drv, 110, 5u);
    drv_finish(&drv);
    TEST_ASSERT_EQUAL_UINT32(3u, l.n_sources);
    TEST_ASSERT_EQUAL_UINT32(0u, l.src_win[0]);
    TEST_ASSERT_EQUAL_UINT32(5u, l.src[0]);
    TEST_ASSERT_EQUAL_UINT32(3u, l.true_count[0]);
    TEST_ASSERT_TRUE(l.flagged[0]);
    TEST_ASSERT_EQUAL_UINT32(6u, l.src[1]);
    TEST_ASSERT_EQUAL_UINT32(1u, l.true_count[1]);
    TEST_ASSERT_FALSE(l.flagged[1]);
    TEST_ASSERT_EQUAL_UINT32(1u, l.src_win[2]);
    TEST_ASSERT_EQUAL_UINT32(1u, l.true_count[2]); /* count restarted in window 1 */
    /* window 0: R = 4 >= 3 and a flagged source -> alarm; window 1: R = 1 -> none */
    TEST_ASSERT_TRUE(l.win[0].alarm);
    TEST_ASSERT_FALSE(l.win[1].alarm);
    det_free(&d);
}

static void test_init_rejects_bad_arguments(void)
{
    detector_t d;
    driver_t drv;
    log_t l;
    det_config_t c = exact_cfg();
    drv_sinks_t s = {on_window, on_source, &l};
    TEST_ASSERT_EQUAL_INT(0, det_init(&d, &c));
    TEST_ASSERT_NOT_EQUAL(0, drv_init(&drv, &d, 10, 10, 5, &s)); /* empty interval */
    TEST_ASSERT_NOT_EQUAL(0, drv_init(&drv, &d, 0, 10, 0, &s));  /* T == 0 */
    det_free(&d);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_window_count_is_ceil_of_interval_over_T);
    RUN_TEST(test_non_multiple_interval_gets_a_partial_last_window);
    RUN_TEST(test_empty_windows_are_emitted_in_order);
    RUN_TEST(test_event_at_boundary_goes_to_next_window);
    RUN_TEST(test_gap_of_several_windows_emits_each_empty_one);
    RUN_TEST(test_events_outside_interval_are_skipped_and_counted);
    RUN_TEST(test_events_going_back_in_time_are_rejected);
    RUN_TEST(test_sources_are_reported_per_window_with_true_counts);
    RUN_TEST(test_init_rejects_bad_arguments);
    return UNITY_END();
}
