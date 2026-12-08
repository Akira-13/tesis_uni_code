/* Statistical checks of the Day-2 data structures against their theory.
 *
 * Everything is deterministic (fixed seeds), so a failure is a real
 * regression, never flakiness; tolerances are stated next to each check and
 * were chosen as a few standard deviations of the sampling error plus the
 * model error of the independence approximation. Measured numbers are
 * printed so they can be quoted in the thesis. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "unity.h"
#include "pds/cbf.h"
#include "pds/cbf_params.h"
#include "pds/cms.h"
#include "prng.h"
#include "keys.h"

void setUp(void) {}
void tearDown(void) {}

/* ---- CBF: false-positive rate against p_fp ------------------------------------------ */

#define FP_SEEDS 12u
#define FP_QUERIES 20000u

static uint8_t cbf_buf[16384];

/* Insert n distinct keys once each, then query theta on FP_QUERIES keys that
 * are NOT in the set; returns the false-positive rate averaged over seeds. */
static double cbf_empirical_fp(size_t B, uint32_t c, uint32_t k, uint32_t n, uint32_t theta)
{
    uint64_t fp = 0u, total = 0u;
    uint32_t seed;

    for (seed = 1u; seed <= FP_SEEDS; seed++) {
        pds_cbf_t f;
        uint32_t i;
        bool over;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, cbf_buf, B, c, k, 1000u + seed));
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, test_key(seed, i)));
        }
        for (i = 0u; i < FP_QUERIES; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&f, test_key(seed, n + i), theta, &over));
            if (over) {
                fp++;
            }
            total++;
        }
    }
    return (double)fp / (double)total;
}

static void check_fp(const char *label, size_t B, uint32_t k, uint32_t n, double rel_tol)
{
    const uint32_t theta = 3u;
    pds_cbf_params_t p;
    double theory, measured;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(B, theta, 20u, 1000u, 8u, &p));
    theory = pds_cbf_pfp(theta, k, p.m, n);
    measured = cbf_empirical_fp(B, p.c, k, n, theta);
    printf("[theory] CBF FP %-22s B=%5zu m=%5u k=%u n=%4u: measured=%.5f p_fp=%.5f ratio=%.3f\n",
           label, B, p.m, k, n, measured, theory, measured / theory);
    TEST_ASSERT_TRUE(theory > 5e-3 && theory < 5e-2); /* measurable regime */
    TEST_ASSERT_DOUBLE_WITHIN(rel_tol * theory, theory, measured);
}

static void test_cbf_fp_matches_theory_small_budget(void)
{
    /* B = 1024, k = 2 at the design load n_d = 1000. Sampling noise on the
     * mean of 240k queries at p ~ 1.6e-2 is ~1.3 % (1 sd); tolerance 10 %. */
    check_fp("1KB design point", 1024u, 2u, 1000u, 0.10);
}

static void test_cbf_fp_matches_theory_4kb_overloaded(void)
{
    /* At B = 4096, k = 8 the design-point p_fp is 6e-8, unmeasurable. Raise
     * the load to n = 2300 insertions so that p_fp ~ 6e-3 and test the same
     * formula there. Tolerance 10 % (k = 8 counters per key are not fully
     * independent, which the formula ignores); measured agreement is ~3 %,
     * sampling noise (1 sd) ~2.5 % at ~1500 events. */
    check_fp("4KB overloaded", 4096u, 8u, 2300u, 0.10);
}

static void test_cbf_fp_matches_theory_2kb(void)
{
    /* Same, B = 2048, k = 4, n = 1500 (p_fp ~ 6e-3); tolerance 10 %. */
    check_fp("2KB overloaded", 2048u, 4u, 1500u, 0.10);
}

static void test_cbf_no_false_negatives(void)
{
    /* Every key inserted >= theta times is reported: both by a final query
     * and by the fused insert_then_query at its theta-th insertion. */
    const uint32_t theta = 3u, n = 1500u;
    pds_cbf_t f;
    uint32_t i, rep;
    bool over;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, cbf_buf, 4096u, 5u, 8u, 5u));
    for (rep = 1u; rep <= theta + 2u; rep++) {
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert_then_query(&f, test_key(9u, i), theta, &over));
            if (rep >= theta) {
                TEST_ASSERT_TRUE(over);
            }
        }
    }
    for (i = 0u; i < n; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&f, test_key(9u, i), theta, &over));
        TEST_ASSERT_TRUE(over);
    }
}

/* ---- CMS: error bound ------------------------------------------------------------------------ */

#define CMS_U 5000u
#define CMS_N 20000u
#define CMS_SEEDS 10u

static uint32_t cms_buf[1024];
static uint32_t cms_truth[CMS_U];

static void check_cms_bound(size_t B, uint32_t d)
{
    uint64_t violations = 0u, total = 0u;
    double err_sum = 0.0;
    uint32_t seed;
    uint32_t w = pds_cms_width_for(B, d);
    const double eps_n = pds_cms_epsilon(w) * (double)CMS_N;
    const double delta = pds_cms_delta(d);
    double frac;

    for (seed = 1u; seed <= CMS_SEEDS; seed++) {
        pds_cms_t s;
        uint64_t st = 0xABCDu * seed;
        uint32_t i;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, cms_buf, B, d, 500u + seed));
        memset(cms_truth, 0, sizeof(cms_truth));
        for (i = 0u; i < CMS_N; i++) {
            /* Heavy-tailed (Zipf-like) ids: id = U * u^3, u uniform in [0,1). */
            double u = (double)(splitmix64_next(&st) >> 11) / 9007199254740992.0;
            uint32_t id = (uint32_t)((double)CMS_U * u * u * u);
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, test_key(seed, id)));
            cms_truth[id]++;
        }
        for (i = 0u; i < CMS_U; i++) {
            uint32_t est;
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&s, test_key(seed, i), &est));
            TEST_ASSERT_TRUE(est >= cms_truth[i]); /* error is never negative */
            err_sum += (double)(est - cms_truth[i]);
            if ((double)(est - cms_truth[i]) > eps_n) {
                violations++;
            }
            total++;
        }
    }
    frac = (double)violations / (double)total;
    printf("[theory] CMS B=%4zu d=%u w=%3u: eps*N=%.1f delta=%.4f violation fraction=%.5f mean error=%.2f\n",
           B, d, w, eps_n, delta, frac, err_sum / (double)total);
    TEST_ASSERT_TRUE(frac <= delta);
    TEST_ASSERT_TRUE(err_sum > 0.0); /* non-vacuous: collisions do occur */
}

static void test_cms_error_bound_4kb(void) { check_cms_bound(4096u, 4u); }
static void test_cms_error_bound_1kb(void) { check_cms_bound(1024u, 4u); }
static void test_cms_error_bound_small_d2(void) { check_cms_bound(512u, 2u); }

/* ---- Linear counting ---------------------------------------------------------------------------- */

#define LC_SEEDS 20u

static void check_lc_cbf(uint32_t n, double mean_tol, double worst_tol)
{
    double sum_rel = 0.0, worst = 0.0;
    uint32_t seed;

    for (seed = 1u; seed <= LC_SEEDS; seed++) {
        pds_cbf_t f;
        double est, rel;
        uint32_t i;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, cbf_buf, 4096u, 5u, 8u, 70u + seed));
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, test_key(seed, i)));
        }
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_cardinality(&f, &est));
        rel = (est - (double)n) / (double)n;
        sum_rel += rel;
        if (fabs(rel) > worst) {
            worst = fabs(rel);
        }
    }
    printf("[theory] CBF 4KB LC n=%4u: mean rel error=%+.4f worst |rel error|=%.4f\n",
           n, sum_rel / (double)LC_SEEDS, worst);
    TEST_ASSERT_TRUE(fabs(sum_rel / (double)LC_SEEDS) <= mean_tol);
    TEST_ASSERT_TRUE(worst <= worst_tol);
}

static void check_lc_cms(uint32_t n, double mean_tol, double worst_tol)
{
    double sum_rel = 0.0, worst = 0.0;
    uint32_t seed;

    for (seed = 1u; seed <= LC_SEEDS; seed++) {
        pds_cms_t s;
        double est, rel;
        uint32_t i;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, cms_buf, 4096u, 4u, 90u + seed));
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, test_key(seed, i)));
        }
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_cardinality(&s, &est));
        rel = (est - (double)n) / (double)n;
        sum_rel += rel;
        if (fabs(rel) > worst) {
            worst = fabs(rel);
        }
    }
    printf("[theory] CMS 4KB LC n=%4u: mean rel error=%+.4f worst |rel error|=%.4f\n",
           n, sum_rel / (double)LC_SEEDS, worst);
    TEST_ASSERT_TRUE(fabs(sum_rel / (double)LC_SEEDS) <= mean_tol);
    TEST_ASSERT_TRUE(worst <= worst_tol);
}

static void test_lc_cbf_below_saturation(void)
{
    /* Tolerances: mean relative error over 20 seeds within 3 %, every single
     * run within 10 %. Measured: |mean| < 0.2 %, worst run ~2 %. */
    check_lc_cbf(50u, 0.03, 0.10);
    check_lc_cbf(200u, 0.03, 0.10);
    check_lc_cbf(1000u, 0.03, 0.10);
}

static void test_lc_cms_below_saturation(void)
{
    /* Same tolerances (n = 800 gets a looser worst-case bound of 15 %: with
     * w = 256 a row has only ~11 zero counters left, so single runs are
     * noisy, and linear counting has a small positive bias, ~+2 %, from
     * Jensen's inequality on ln). */
    check_lc_cms(50u, 0.03, 0.10);
    check_lc_cms(200u, 0.03, 0.10);
    check_lc_cms(800u, 0.03, 0.15);
}

static void test_lc_reports_saturation_far_above_the_saturation_point(void)
{
    pds_cbf_t f;
    pds_cms_t s;
    double est = 0.0;
    uint32_t i;

    /* CBF 4KB: saturation point ~7 200; 20 000 distinct keys leave V = 0. */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, cbf_buf, 4096u, 5u, 8u, 1u));
    for (i = 0u; i < 20000u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, test_key(3u, i)));
    }
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_zero_counters(&f));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_SATURATED, pds_cbf_cardinality(&f, &est));

    /* CMS 4KB: saturation point ~1 420; 20 000 distinct keys saturate a row. */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, cms_buf, 4096u, 4u, 1u));
    for (i = 0u; i < 20000u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, test_key(3u, i)));
    }
    TEST_ASSERT_EQUAL_INT(PDS_ERR_SATURATED, pds_cms_cardinality(&s, &est));
}

/* ---- incremental V == full scan (property test) ------------------------------------------------------- */

static void test_cbf_incremental_v_property(void)
{
    uint64_t st = 0xFEEDu;
    uint32_t trial;

    for (trial = 0u; trial < 60u; trial++) {
        pds_cbf_t f;
        uint32_t c = 1u + (uint32_t)(splitmix64_next(&st) % 8u);
        uint32_t k = 1u + (uint32_t)(splitmix64_next(&st) % 16u);
        size_t B = 1u + (size_t)(splitmix64_next(&st) % 700u);
        uint32_t n = (uint32_t)(splitmix64_next(&st) % 3000u);
        uint32_t i, j, scan = 0u;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, cbf_buf, B, c, k, splitmix64_next(&st)));
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, (uint32_t)splitmix64_next(&st)));
        }
        for (j = 0u; j < f.m; j++) {
            if (pds_cbf_counter(&f, j) == 0u) {
                scan++;
            }
        }
        TEST_ASSERT_EQUAL_UINT32(scan, pds_cbf_zero_counters(&f));
    }
}

static void test_cms_incremental_v_property(void)
{
    uint64_t st = 0xFACEu;
    uint32_t trial;

    for (trial = 0u; trial < 60u; trial++) {
        pds_cms_t s;
        uint32_t d = 1u + (uint32_t)(splitmix64_next(&st) % PDS_CMS_MAX_D);
        size_t B = 16u * 8u + 4u * (size_t)(splitmix64_next(&st) % 900u);
        uint32_t n = (uint32_t)(splitmix64_next(&st) % 3000u);
        uint32_t i, r, c;

        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, cms_buf, B, d, splitmix64_next(&st)));
        for (i = 0u; i < n; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, (uint32_t)splitmix64_next(&st)));
        }
        for (r = 0u; r < d; r++) {
            uint32_t scan = 0u;
            for (c = 0u; c < s.w; c++) {
                if (pds_cms_counter(&s, r, c) == 0u) {
                    scan++;
                }
            }
            TEST_ASSERT_EQUAL_UINT32(scan, pds_cms_row_zeros(&s, r));
        }
    }
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_cbf_fp_matches_theory_small_budget);
    RUN_TEST(test_cbf_fp_matches_theory_4kb_overloaded);
    RUN_TEST(test_cbf_fp_matches_theory_2kb);
    RUN_TEST(test_cbf_no_false_negatives);
    RUN_TEST(test_cms_error_bound_4kb);
    RUN_TEST(test_cms_error_bound_1kb);
    RUN_TEST(test_cms_error_bound_small_d2);
    RUN_TEST(test_lc_cbf_below_saturation);
    RUN_TEST(test_lc_cms_below_saturation);
    RUN_TEST(test_lc_reports_saturation_far_above_the_saturation_point);
    RUN_TEST(test_cbf_incremental_v_property);
    RUN_TEST(test_cms_incremental_v_property);
    return UNITY_END();
}
