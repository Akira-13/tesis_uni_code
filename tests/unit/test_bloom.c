#include <stdlib.h>
#include <string.h>

#include "unity.h"
#include "pds/bloom.h"
#include "pds/bloom_params.h"
#include "pds/key.h"
#include "pds/status.h"
#include "prng.h"

void setUp(void) {}
void tearDown(void) {}

/* ---- bytes_for ------------------------------------------------------- */

static void test_bytes_for_basic(void)
{
    TEST_ASSERT_EQUAL_size_t(1u, pds_bloom_bytes_for(1u));
    TEST_ASSERT_EQUAL_size_t(1u, pds_bloom_bytes_for(8u));
    TEST_ASSERT_EQUAL_size_t(2u, pds_bloom_bytes_for(9u));
    TEST_ASSERT_EQUAL_size_t(1199u, pds_bloom_bytes_for(9586u));
}

/* ---- init: bad arguments ---------------------------------------------- */

static void test_init_rejects_null_bf(void)
{
    uint8_t buf[8] = {0};
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_init(NULL, buf, sizeof(buf), 64u, 3u, 1u));
}

static void test_init_rejects_null_buf(void)
{
    pds_bloom_t bf;
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_init(&bf, NULL, 8u, 64u, 3u, 1u));
}

static void test_init_rejects_zero_m_bits(void)
{
    pds_bloom_t bf;
    uint8_t buf[8] = {0};
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_init(&bf, buf, sizeof(buf), 0u, 3u, 1u));
}

static void test_init_rejects_zero_k(void)
{
    pds_bloom_t bf;
    uint8_t buf[8] = {0};
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_bloom_init(&bf, buf, sizeof(buf), 64u, 0u, 1u));
}

static void test_init_rejects_k_above_max(void)
{
    pds_bloom_t bf;
    uint8_t buf[8] = {0};
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG,
                           pds_bloom_init(&bf, buf, sizeof(buf), 64u, PDS_BLOOM_MAX_K + 1u, 1u));
}

static void test_init_rejects_buffer_one_byte_short(void)
{
    pds_bloom_t bf;
    /* bytes_for(64) == 8; provide only 7. */
    uint8_t buf[7] = {0};
    TEST_ASSERT_EQUAL_INT(PDS_ERR_BUF, pds_bloom_init(&bf, buf, sizeof(buf), 64u, 3u, 1u));
}

/* ---- canary: operations never touch bytes beyond buf_len -------------- */

static void test_canary_bytes_after_buf_len_untouched(void)
{
    pds_bloom_t bf;
    uint8_t arr[9];
    size_t i;

    memset(arr, 0, sizeof(arr));
    arr[8] = 0xAAu; /* canary, one byte past the 8-byte buffer passed to init */

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, arr, 8u, 64u, 4u, 7u));

    for (i = 0; i < 50u; i++) {
        uint32_t ip = (uint32_t)(0x0A000000u + i);
        uint8_t key[4];
        pds_key_ipv4(ip, key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_add(&bf, key, sizeof(key)));
    }

    TEST_ASSERT_EQUAL_UINT8(0xAAu, arr[8]);
}

/* ---- empty filter ------------------------------------------------------ */

static void test_empty_filter_contains_nothing(void)
{
    pds_bloom_t bf;
    uint8_t buf[128] = {0};
    size_t i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, sizeof(buf), 1024u, 5u, 3u));

    for (i = 0; i < 20u; i++) {
        uint32_t ip = (uint32_t)(0xC0A80000u + i);
        uint8_t key[4];
        bool present = true;
        pds_key_ipv4(ip, key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_contains(&bf, key, sizeof(key), &present));
        TEST_ASSERT_FALSE(present);
    }
}

/* ---- test_and_add ------------------------------------------------------ */

static void test_and_add_false_then_true(void)
{
    pds_bloom_t bf;
    uint8_t buf[128] = {0};
    uint8_t key[4];
    bool was_present = true;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, sizeof(buf), 1024u, 5u, 3u));
    pds_key_ipv4(0xC0A8010Au, key);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_test_and_add(&bf, key, sizeof(key), &was_present));
    TEST_ASSERT_FALSE(was_present);

    was_present = false;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_test_and_add(&bf, key, sizeof(key), &was_present));
    TEST_ASSERT_TRUE(was_present);
}

/* ---- reset -------------------------------------------------------------- */

static void test_reset_zeroes_buffer_and_n_added(void)
{
    pds_bloom_t bf;
    uint8_t buf[128];
    uint8_t key[4];
    bool present = false;
    size_t i;

    memset(buf, 0, sizeof(buf));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, sizeof(buf), 1024u, 5u, 3u));

    pds_key_ipv4(0xC0A8010Au, key);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_add(&bf, key, sizeof(key)));
    TEST_ASSERT_EQUAL_UINT64(1u, bf.n_added);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_reset(&bf));
    TEST_ASSERT_EQUAL_UINT64(0u, bf.n_added);

    for (i = 0; i < sizeof(buf); i++) {
        TEST_ASSERT_EQUAL_UINT8(0u, buf[i]);
    }

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_contains(&bf, key, sizeof(key), &present));
    TEST_ASSERT_FALSE(present);
}

/* ---- memory_bytes -------------------------------------------------------- */

static void test_memory_bytes_equals_bytes_for(void)
{
    pds_bloom_t bf;
    uint8_t buf[1199];
    size_t expected = pds_bloom_bytes_for(9586u);

    TEST_ASSERT_EQUAL_size_t(1199u, expected);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, sizeof(buf), 9586u, 7u, 1u));
    TEST_ASSERT_EQUAL_size_t(expected, pds_bloom_memory_bytes(&bf));
}

/* ---- fill_permille -------------------------------------------------------- */

static void test_fill_permille_zero_then_monotonic(void)
{
    pds_bloom_t bf;
    uint8_t buf[128] = {0};
    uint32_t previous;
    size_t i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, sizeof(buf), 1024u, 4u, 9u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_bloom_fill_permille(&bf));

    previous = 0u;
    for (i = 0; i < 30u; i++) {
        uint32_t ip = (uint32_t)(0x0B000000u + i);
        uint8_t key[4];
        uint32_t current;

        pds_key_ipv4(ip, key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_add(&bf, key, sizeof(key)));

        current = pds_bloom_fill_permille(&bf);
        TEST_ASSERT_TRUE(current >= previous);
        TEST_ASSERT_TRUE(current <= 1000u);
        previous = current;
    }
}

/* ---- no false negatives + empirical FPR --------------------------------- */

static int cmp_uint32(const void *a, const void *b)
{
    uint32_t va = *(const uint32_t *)a;
    uint32_t vb = *(const uint32_t *)b;
    if (va < vb) return -1;
    if (va > vb) return 1;
    return 0;
}

static void test_no_false_negatives_and_empirical_fpr(void)
{
    const uint64_t n = 10000u;
    const double p = 0.01;
    static uint8_t buf[20000];
    static uint32_t inserted[10000];
    pds_bloom_t bf;
    uint64_t m_bits = 0;
    uint32_t k = 0;
    size_t bytes;
    uint64_t state;
    size_t i;
    uint64_t false_negatives = 0;
    uint64_t false_positives = 0;
    const uint64_t n_queries = 100000u;
    double expected_fpr;
    double empirical_fpr;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_params_for(n, p, &m_bits, &k));
    bytes = pds_bloom_bytes_for(m_bits);
    TEST_ASSERT_TRUE(bytes <= sizeof(buf));

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_init(&bf, buf, bytes, m_bits, k, 0x1234u));

    /* Insert n pseudo-random IPv4 keys generated with a fixed-seed
     * splitmix64 stream, for reproducibility. */
    state = 0x1111111111111111ULL;
    for (i = 0; i < n; i++) {
        uint32_t ip = (uint32_t)(splitmix64_next(&state) & 0xFFFFFFFFu);
        uint8_t key[4];
        inserted[i] = ip;
        pds_key_ipv4(ip, key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_add(&bf, key, sizeof(key)));
    }

    /* No false negatives: every inserted key must still test as present. */
    for (i = 0; i < n; i++) {
        uint8_t key[4];
        bool present = false;
        pds_key_ipv4(inserted[i], key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_contains(&bf, key, sizeof(key), &present));
        if (!present) {
            false_negatives++;
        }
    }
    TEST_ASSERT_EQUAL_UINT64(0u, false_negatives);

    /* Empirical FPR over disjoint queries: sort the inserted set and skip
     * any generated candidate that happens to collide with it. */
    qsort(inserted, n, sizeof(inserted[0]), cmp_uint32);

    state = 0x2222222222222222ULL; /* different stream than the insert set */
    for (i = 0; i < n_queries; i++) {
        uint32_t ip;
        uint8_t key[4];
        bool present = false;

        do {
            ip = (uint32_t)(splitmix64_next(&state) & 0xFFFFFFFFu);
        } while (bsearch(&ip, inserted, n, sizeof(inserted[0]), cmp_uint32) != NULL);

        pds_key_ipv4(ip, key);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_bloom_contains(&bf, key, sizeof(key), &present));
        if (present) {
            false_positives++;
        }
    }

    empirical_fpr = (double)false_positives / (double)n_queries;
    expected_fpr = pds_bloom_expected_fpr(m_bits, k, n);

    TEST_ASSERT_DOUBLE_WITHIN(0.20 * expected_fpr, expected_fpr, empirical_fpr);
    TEST_ASSERT_TRUE(empirical_fpr <= 1.3 * p);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_bytes_for_basic);
    RUN_TEST(test_init_rejects_null_bf);
    RUN_TEST(test_init_rejects_null_buf);
    RUN_TEST(test_init_rejects_zero_m_bits);
    RUN_TEST(test_init_rejects_zero_k);
    RUN_TEST(test_init_rejects_k_above_max);
    RUN_TEST(test_init_rejects_buffer_one_byte_short);
    RUN_TEST(test_canary_bytes_after_buf_len_untouched);
    RUN_TEST(test_empty_filter_contains_nothing);
    RUN_TEST(test_and_add_false_then_true);
    RUN_TEST(test_reset_zeroes_buffer_and_n_added);
    RUN_TEST(test_memory_bytes_equals_bytes_for);
    RUN_TEST(test_fill_permille_zero_then_monotonic);
    RUN_TEST(test_no_false_negatives_and_empirical_fpr);
    return UNITY_END();
}
