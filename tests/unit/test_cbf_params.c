#include <math.h>

#include "unity.h"
#include "pds/cbf_params.h"

void setUp(void) {}
void tearDown(void) {}

/* Relative-tolerance helper: |a - b| <= rel * |b|. */
static void assert_rel(double expected, double actual, double rel)
{
    TEST_ASSERT_DOUBLE_WITHIN(rel * fabs(expected), expected, actual);
}

/* ---- p_fp ------------------------------------------------------------------ */

static void test_pfp_hand_computed(void)
{
    /* theta=1, k=1, m=2, n=1: N=1 ball, P(X >= 1) = 1/2. */
    assert_rel(0.5, pds_cbf_pfp(1u, 1u, 2u, 1u), 1e-12);
    /* theta=2, k=1, m=2, n=2: N=2, X ~ Bin(2, 1/2), P(X >= 2) = 1/4. */
    assert_rel(0.25, pds_cbf_pfp(2u, 1u, 2u, 2u), 1e-12);
    /* theta=1, k=2, m=4, n=1: N=2, p=1/4: (1 - (3/4)^2)^2 = (7/16)^2. */
    assert_rel(0.19140625, pds_cbf_pfp(1u, 2u, 4u, 1u), 1e-12);
}

static void test_pfp_edge_cases(void)
{
    TEST_ASSERT_EQUAL_DOUBLE(0.0, pds_cbf_pfp(3u, 2u, 100u, 0u));
    TEST_ASSERT_EQUAL_DOUBLE(1.0, pds_cbf_pfp(0u, 2u, 100u, 10u));
    TEST_ASSERT_TRUE(isnan(pds_cbf_pfp(3u, 0u, 100u, 10u)));
    TEST_ASSERT_TRUE(isnan(pds_cbf_pfp(3u, 2u, 0u, 10u)));
    /* m == 1: every increment hits the single counter. */
    TEST_ASSERT_EQUAL_DOUBLE(1.0, pds_cbf_pfp(3u, 1u, 1u, 5u));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, pds_cbf_pfp(6u, 1u, 1u, 5u));
}

static void test_pfp_reference_values(void)
{
    /* Reference values computed with 60-digit decimal arithmetic (Python
     * decimal), theta = 3, n = 1000, m = floor(8B/5). */
    assert_rel(0.015636621414697512, pds_cbf_pfp(3u, 2u, 1638u, 1000u), 1e-12);
    assert_rel(0.00024470862609647225, pds_cbf_pfp(3u, 4u, 3276u, 1000u), 1e-12);
    assert_rel(5.977558648458182e-08, pds_cbf_pfp(3u, 8u, 6553u, 1000u), 1e-12);
    assert_rel(1.1554027217957656e-13, pds_cbf_pfp(3u, 8u, 13107u, 1000u), 1e-12);
    assert_rel(3.4870462352587898e-15, pds_cbf_pfp(3u, 15u, 13107u, 1000u), 1e-12);
    assert_rel(4.11216396310069e-20, pds_cbf_pfp(3u, 8u, 26214u, 1000u), 1e-12);
    assert_rel(1.2169670686019143e-29, pds_cbf_pfp(3u, 31u, 26214u, 1000u), 1e-12);
}

static void test_pfp_grows_with_load_and_shrinks_with_theta(void)
{
    TEST_ASSERT_TRUE(pds_cbf_pfp(3u, 4u, 3276u, 500u) < pds_cbf_pfp(3u, 4u, 3276u, 1000u));
    TEST_ASSERT_TRUE(pds_cbf_pfp(3u, 4u, 3276u, 1000u) < pds_cbf_pfp(3u, 4u, 3276u, 2000u));
    TEST_ASSERT_TRUE(pds_cbf_pfp(5u, 4u, 3276u, 1000u) < pds_cbf_pfp(3u, 4u, 3276u, 1000u));
}

static void test_pfp_heavy_load_is_close_to_one(void)
{
    /* Mean count per counter k*n/m = 40 >> theta: p_fp ~ 1. */
    assert_rel(1.0, pds_cbf_pfp(3u, 2u, 100u, 2000u), 1e-9);
}

/* ---- params -------------------------------------------------------------------- */

static void check_row(size_t B, uint32_t m, uint32_t k_opt, uint32_t k)
{
    pds_cbf_params_t p;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(B, 3u, 20u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(5u, p.c);
    TEST_ASSERT_EQUAL_UINT32(m, p.m);
    TEST_ASSERT_EQUAL_UINT32(k_opt, p.k_opt);
    TEST_ASSERT_EQUAL_UINT32(k, p.k);
    assert_rel(pds_cbf_pfp(3u, k, m, 1000u), p.p_fp, 1e-12);
}

static void test_params_acceptance_table(void)
{
    check_row(1024u, 1638u, 2u, 2u);
    check_row(2048u, 3276u, 4u, 4u);
    check_row(4096u, 6553u, 8u, 8u);
    check_row(8192u, 13107u, 15u, 8u);
    check_row(16384u, 26214u, 31u, 8u);
}

static void test_params_counter_width(void)
{
    pds_cbf_params_t p;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 1u, 1u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(1u, p.c);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 3u, 31u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(5u, p.c);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 3u, 32u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(6u, p.c);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 40u, 20u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(6u, p.c); /* theta_f dominates */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 3u, 255u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_UINT32(8u, p.c);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 3u, 256u, 1000u, 8u, &p));
}

static void test_params_k_max_caps_k(void)
{
    pds_cbf_params_t p;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 3u, 20u, 1000u, 3u, &p));
    TEST_ASSERT_EQUAL_UINT32(8u, p.k_opt);
    TEST_ASSERT_EQUAL_UINT32(3u, p.k);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_params(4096u, 3u, 20u, 1000u, 16u, &p));
    TEST_ASSERT_EQUAL_UINT32(8u, p.k); /* k_opt below the cap */
}

static void test_params_argument_validation(void)
{
    pds_cbf_params_t p;
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 3u, 20u, 1000u, 8u, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 0u, 20u, 1000u, 8u, &p));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 3u, 20u, 0u, 8u, &p));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 3u, 20u, 1000u, 0u, &p));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_params(4096u, 3u, 20u, 1000u, 17u, &p));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_BUF, pds_cbf_params(0u, 3u, 20u, 1000u, 8u, &p));
}

/* ---- saturation point -------------------------------------------------------------- */

static void test_saturation_point(void)
{
    /* (m / k) ln m at 4 KB: 6553 / 8 * ln 6553 = ~7198 */
    TEST_ASSERT_DOUBLE_WITHIN(0.5, 7198.2, pds_cbf_saturation_point(6553u, 8u));
    TEST_ASSERT_DOUBLE_WITHIN(0.5, 6061.6, pds_cbf_saturation_point(1638u, 2u));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, pds_cbf_saturation_point(6553u, 0u));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_pfp_hand_computed);
    RUN_TEST(test_pfp_edge_cases);
    RUN_TEST(test_pfp_reference_values);
    RUN_TEST(test_pfp_grows_with_load_and_shrinks_with_theta);
    RUN_TEST(test_pfp_heavy_load_is_close_to_one);
    RUN_TEST(test_params_acceptance_table);
    RUN_TEST(test_params_counter_width);
    RUN_TEST(test_params_k_max_caps_k);
    RUN_TEST(test_params_argument_validation);
    RUN_TEST(test_saturation_point);
    return UNITY_END();
}
