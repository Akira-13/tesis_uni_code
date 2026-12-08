#include "unity.h"
#include "pds/bloom_params.h"
#include "pds/status.h"

void setUp(void) {}
void tearDown(void) {}

static void test_reference_sizing_n1000_p001(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(1000u, 0.01, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_OK, st);
    TEST_ASSERT_EQUAL_UINT64(9586u, m_bits);
    TEST_ASSERT_EQUAL_UINT32(7u, k);

    /* bytes_for(m_bits) = ceil(m_bits / 8) = 1199 */
    uint64_t bytes_for = (m_bits + 7u) / 8u;
    TEST_ASSERT_EQUAL_UINT64(1199u, bytes_for);
}

static void test_expected_fpr_matches_reference(void)
{
    /* Independently computed with Python's math module for m=9586, k=7,
     * n=1000: (1 - e^(-k*n/m))^k ~= 0.010034531962677978 */
    double fpr = pds_bloom_expected_fpr(9586u, 7u, 1000u);

    TEST_ASSERT_DOUBLE_WITHIN(1e-9, 0.010034531962677978, fpr);
}

static void test_rejects_zero_n(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(0u, 0.01, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, st);
}

static void test_rejects_p_zero(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(1000u, 0.0, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, st);
}

static void test_rejects_p_one(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(1000u, 1.0, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, st);
}

static void test_rejects_p_negative(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(1000u, -0.01, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, st);
}

static void test_rejects_p_above_one(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    pds_status_t st = pds_bloom_params_for(1000u, 1.5, &m_bits, &k);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, st);
}

static void test_rejects_null_outputs(void)
{
    uint64_t m_bits = 0;
    uint32_t k = 0;

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_params_for(1000u, 0.01, NULL, &k));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_params_for(1000u, 0.01, &m_bits, NULL));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_reference_sizing_n1000_p001);
    RUN_TEST(test_expected_fpr_matches_reference);
    RUN_TEST(test_rejects_zero_n);
    RUN_TEST(test_rejects_p_zero);
    RUN_TEST(test_rejects_p_one);
    RUN_TEST(test_rejects_p_negative);
    RUN_TEST(test_rejects_p_above_one);
    RUN_TEST(test_rejects_null_outputs);
    return UNITY_END();
}
