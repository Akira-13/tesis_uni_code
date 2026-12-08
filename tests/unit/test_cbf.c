#include <math.h>
#include <string.h>

#include "unity.h"
#include "pds/cbf.h"
#include "pds/uhash.h"
#include "prng.h"

void setUp(void) {}
void tearDown(void) {}

/* A buffer surrounded by guard bytes, to detect out-of-bounds writes
 * (ASan does not see overruns that stay inside the same array). */
#define GUARD 16u
#define GUARD_BYTE 0xA5u
#define ARENA_MAX 4096u

static uint8_t arena[GUARD + ARENA_MAX + GUARD];

static uint8_t *arena_prepare(size_t len, uint8_t fill)
{
    memset(arena, GUARD_BYTE, sizeof(arena));
    memset(arena + GUARD, fill, len);
    return arena + GUARD;
}

static void assert_guards_intact(size_t len)
{
    size_t i;
    for (i = 0; i < GUARD; i++) {
        TEST_ASSERT_EQUAL_UINT8(GUARD_BYTE, arena[i]);
        TEST_ASSERT_EQUAL_UINT8(GUARD_BYTE, arena[GUARD + len + i]);
    }
}

static void indices_of(const pds_cbf_t *f, uint32_t key, uint32_t idx[PDS_CBF_MAX_K])
{
    uint32_t i;
    for (i = 0; i < f->k; i++) {
        idx[i] = pds_uhash_eval(&f->h[i], key, f->m);
    }
}

static bool indices_distinct(const pds_cbf_t *f, uint32_t key)
{
    uint32_t idx[PDS_CBF_MAX_K];
    uint32_t i, j;
    indices_of(f, key, idx);
    for (i = 0; i < f->k; i++) {
        for (j = i + 1u; j < f->k; j++) {
            if (idx[i] == idx[j]) {
                return false;
            }
        }
    }
    return true;
}

/* Initialize with the first seed (>= 1) for which `key` hits k distinct
 * counters, so counter arithmetic in tests is not perturbed by self-collisions. */
static void init_with_distinct_indices(pds_cbf_t *f, size_t B, uint32_t c, uint32_t k,
                                       uint32_t key)
{
    uint64_t seed;
    for (seed = 1u; seed < 1000u; seed++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(f, arena_prepare(B, 0xFF), B, c, k, seed));
        if (indices_distinct(f, key)) {
            return;
        }
    }
    TEST_FAIL_MESSAGE("no seed with distinct indices");
}

static uint32_t scan_zeros(const pds_cbf_t *f)
{
    uint32_t i, z = 0u;
    for (i = 0; i < f->m; i++) {
        if (pds_cbf_counter(f, i) == 0u) {
            z++;
        }
    }
    return z;
}

/* ---- counters_for ------------------------------------------------------- */

static void test_counters_for(void)
{
    TEST_ASSERT_EQUAL_UINT32(1638u, pds_cbf_counters_for(1024u, 5u));
    TEST_ASSERT_EQUAL_UINT32(3276u, pds_cbf_counters_for(2048u, 5u));
    TEST_ASSERT_EQUAL_UINT32(6553u, pds_cbf_counters_for(4096u, 5u));
    TEST_ASSERT_EQUAL_UINT32(13107u, pds_cbf_counters_for(8192u, 5u));
    TEST_ASSERT_EQUAL_UINT32(26214u, pds_cbf_counters_for(16384u, 5u));
    TEST_ASSERT_EQUAL_UINT32(32u, pds_cbf_counters_for(4u, 1u));
    TEST_ASSERT_EQUAL_UINT32(4u, pds_cbf_counters_for(4u, 8u));
    TEST_ASSERT_EQUAL_UINT32(1u, pds_cbf_counters_for(1u, 8u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counters_for(0u, 5u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counters_for(1u, 9u)); /* c > 8 */
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counters_for(100u, 0u)); /* c == 0 */
}

/* ---- init ------------------------------------------------------------------ */

static void test_init_rejects_bad_arguments(void)
{
    pds_cbf_t f;
    uint8_t *b = arena_prepare(64u, 0u);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(NULL, b, 64u, 5u, 2u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(&f, NULL, 64u, 5u, 2u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(&f, b, 64u, 0u, 2u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(&f, b, 64u, 9u, 2u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(&f, b, 64u, 5u, 0u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_init(&f, b, 64u, 5u, PDS_CBF_MAX_K + 1u, 1u));
}

static void test_init_rejects_buffer_without_a_counter(void)
{
    pds_cbf_t f;
    uint8_t *b = arena_prepare(4u, 0u);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_BUF, pds_cbf_init(&f, b, 0u, 5u, 2u, 1u));
    /* One byte is enough for a single 8-bit counter. */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, b, 1u, 8u, 2u, 1u));
}

static void test_max_k_is_16(void)
{
    TEST_ASSERT_EQUAL_UINT32(16u, PDS_CBF_MAX_K);
}

static void test_init_sets_geometry_and_zeroes_exactly_buf_len(void)
{
    pds_cbf_t f;
    uint8_t *b = arena_prepare(1024u, 0xFFu);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, b, 1024u, 5u, 2u, 7u));
    TEST_ASSERT_EQUAL_UINT32(1638u, f.m);
    TEST_ASSERT_EQUAL_UINT32(31u, f.max_count);
    TEST_ASSERT_EQUAL_UINT32(2u, f.k);
    TEST_ASSERT_EQUAL_UINT32(1638u, pds_cbf_zero_counters(&f));
    TEST_ASSERT_EQUAL_size_t(1024u, pds_cbf_array_bytes(&f));
    TEST_ASSERT_EACH_EQUAL_UINT8(0u, b, 1024u);
    assert_guards_intact(1024u);
}

/* ---- packing, against a shadow model ------------------------------------------ */

static uint32_t shadow[ARENA_MAX];

static void shadow_run(size_t B, uint32_t c, uint32_t k, uint32_t n_inserts, uint32_t n_keys)
{
    pds_cbf_t f;
    uint64_t st = 0x5EEDu + c * 131u + k;
    uint32_t keys[64];
    uint32_t max;
    uint32_t i, j;
    uint32_t zeros;
    uint8_t *b = arena_prepare(B, 0xFF);

    TEST_ASSERT_TRUE(n_keys <= 64u);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, b, B, c, k, 11u + c));
    max = (1u << c) - 1u;
    memset(shadow, 0, sizeof(shadow));
    for (i = 0; i < n_keys; i++) {
        keys[i] = (uint32_t)splitmix64_next(&st);
    }

    for (i = 0; i < n_inserts; i++) {
        uint32_t key = keys[splitmix64_next(&st) % n_keys];
        uint32_t idx[PDS_CBF_MAX_K];
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, key));
        indices_of(&f, key, idx);
        for (j = 0; j < k; j++) {
            if (shadow[idx[j]] < max) {
                shadow[idx[j]]++;
            }
        }
    }

    zeros = 0u;
    for (i = 0; i < f.m; i++) {
        if (shadow[i] == 0u) {
            zeros++;
        }
        if (pds_cbf_counter(&f, i) != shadow[i]) {
            TEST_FAIL_MESSAGE("counter differs from shadow model");
        }
    }
    TEST_ASSERT_EQUAL_UINT32(zeros, pds_cbf_zero_counters(&f));

    /* Bits beyond m*c (when 8B is not a multiple of c) must stay zero. */
    for (i = f.m * c; i < (uint32_t)(8u * B); i++) {
        if (((b[i / 8u] >> (i % 8u)) & 1u) != 0u) {
            TEST_FAIL_MESSAGE("padding bit modified");
        }
    }
    assert_guards_intact(B);
}

static void test_packing_matches_shadow_for_every_counter_width(void)
{
    uint32_t c, k;
    /* B = 13 bytes: 8B = 104 bits, which is not a multiple of c for most c,
     * so the last counter ends mid-byte and padding bits exist. Few keys
     * and many inserts drive the small counters into saturation. */
    for (c = 1u; c <= 8u; c++) {
        for (k = 1u; k <= 4u; k++) {
            shadow_run(13u, c, k, 400u, 20u);
        }
    }
}

static void test_packing_matches_shadow_c5_large(void)
{
    shadow_run(1024u, 5u, 2u, 3000u, 60u);
    shadow_run(1024u, 5u, 8u, 3000u, 60u);
    shadow_run(1u, 5u, 1u, 50u, 5u); /* single byte: one 5-bit counter */
}

/* ---- saturation and duplicate hits ------------------------------------------------ */

static void test_counter_saturates_without_wrapping(void)
{
    pds_cbf_t f;
    uint32_t idx[PDS_CBF_MAX_K];
    uint32_t i;

    init_with_distinct_indices(&f, 64u, 2u, 1u, 0xABCDu); /* max_count == 3 */
    indices_of(&f, 0xABCDu, idx);
    for (i = 0; i < 10u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 0xABCDu));
    }
    TEST_ASSERT_EQUAL_UINT32(3u, pds_cbf_counter(&f, idx[0]));
    TEST_ASSERT_EQUAL_UINT32(f.m - 1u, pds_cbf_zero_counters(&f));
}

static void test_saturation_does_not_corrupt_neighbours(void)
{
    pds_cbf_t f;
    uint32_t idx[PDS_CBF_MAX_K];
    uint32_t i;

    init_with_distinct_indices(&f, 64u, 5u, 1u, 0x1234u);
    indices_of(&f, 0x1234u, idx);
    for (i = 0; i < 100u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 0x1234u));
    }
    TEST_ASSERT_EQUAL_UINT32(31u, pds_cbf_counter(&f, idx[0]));
    for (i = 0; i < f.m; i++) {
        if (i != idx[0]) {
            TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counter(&f, i));
        }
    }
}

static void test_duplicate_index_in_one_insert_increments_twice(void)
{
    pds_cbf_t f;
    uint32_t idx[PDS_CBF_MAX_K];

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(64u, 0u), 64u, 5u, 2u, 3u));
    f.h[1] = f.h[0]; /* force both functions to the same counter */
    indices_of(&f, 77u, idx);
    TEST_ASSERT_EQUAL_UINT32(idx[0], idx[1]);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 77u));
    TEST_ASSERT_EQUAL_UINT32(2u, pds_cbf_counter(&f, idx[0]));
    TEST_ASSERT_EQUAL_UINT32(f.m - 1u, pds_cbf_zero_counters(&f)); /* 0 -> 1 -> 2 counts once */
}

/* ---- query / threshold ---------------------------------------------------------------- */

static void test_query_argument_validation(void)
{
    pds_cbf_t f;
    bool over = true;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(64u, 0u), 64u, 5u, 2u, 3u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_query(NULL, 1u, 3u, &over));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_query(&f, 1u, 3u, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_query(&f, 1u, 0u, &over));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_query(&f, 1u, 32u, &over));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&f, 1u, 31u, &over));
    TEST_ASSERT_FALSE(over);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_insert(NULL, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_insert_then_query(NULL, 1u, 3u, &over));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_insert_then_query(&f, 1u, 3u, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_insert_then_query(&f, 1u, 0u, &over));
}

static void test_query_flips_exactly_at_theta(void)
{
    pds_cbf_t f;
    bool over;
    uint32_t i;

    init_with_distinct_indices(&f, 256u, 5u, 4u, 0xC0A80001u);
    for (i = 1u; i <= 6u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 0xC0A80001u));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&f, 0xC0A80001u, 3u, &over));
        TEST_ASSERT_EQUAL_INT(i >= 3u, over);
    }
}

static void test_insert_then_query_matches_insert_plus_query(void)
{
    pds_cbf_t a, b;
    uint64_t st = 4242u;
    uint32_t i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&a, arena_prepare(256u, 0u), 256u, 5u, 4u, 9u));
    {
        static uint8_t other[256];
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&b, other, sizeof(other), 5u, 4u, 9u));
    }
    for (i = 0; i < 5000u; i++) {
        uint32_t key = (uint32_t)(splitmix64_next(&st) % 40u);
        bool fused = false, sep = false;
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert_then_query(&a, key, 3u, &fused));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&b, key));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&b, key, 3u, &sep));
        TEST_ASSERT_EQUAL_INT(sep, fused);
    }
    TEST_ASSERT_EQUAL_UINT32(pds_cbf_zero_counters(&b), pds_cbf_zero_counters(&a));
}

static void test_insert_then_query_sees_duplicate_hits_of_same_insert(void)
{
    /* With both functions on one counter a single insert adds 2, so
     * theta == 2 is already reached by the first insertion. */
    pds_cbf_t f;
    bool over = false;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(64u, 0u), 64u, 5u, 2u, 3u));
    f.h[1] = f.h[0];
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert_then_query(&f, 5u, 2u, &over));
    TEST_ASSERT_TRUE(over);
}

static void test_no_false_negatives(void)
{
    pds_cbf_t f;
    uint64_t st = 99u;
    uint32_t keys[300];
    uint32_t i, rep;
    bool over;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(1024u, 0u), 1024u, 5u, 2u, 5u));
    for (i = 0; i < 300u; i++) {
        keys[i] = (uint32_t)splitmix64_next(&st);
    }
    for (rep = 0; rep < 3u; rep++) {
        for (i = 0; i < 300u; i++) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, keys[i]));
        }
    }
    for (i = 0; i < 300u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_query(&f, keys[i], 3u, &over));
        TEST_ASSERT_TRUE(over);
    }
}

/* ---- reset ---------------------------------------------------------------------------------- */

static void test_reset_zeroes_and_restores_v(void)
{
    pds_cbf_t f;
    uint32_t i;
    uint64_t st = 1u;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(128u, 0u), 128u, 5u, 3u, 5u));
    for (i = 0; i < 100u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, (uint32_t)splitmix64_next(&st)));
    }
    TEST_ASSERT_TRUE(pds_cbf_zero_counters(&f) < f.m);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_reset(&f));
    TEST_ASSERT_EQUAL_UINT32(f.m, pds_cbf_zero_counters(&f));
    TEST_ASSERT_EACH_EQUAL_UINT8(0u, arena + GUARD, 128u);
    assert_guards_intact(128u);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_reset(NULL));
}

/* ---- V maintained incrementally --------------------------------------------------------------- */

static void test_incremental_v_equals_full_scan(void)
{
    pds_cbf_t f;
    uint64_t st = 31337u;
    uint32_t i;
    bool over;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(512u, 0u), 512u, 5u, 4u, 21u));
    for (i = 1u; i <= 3000u; i++) {
        uint32_t key = (uint32_t)splitmix64_next(&st);
        if ((i & 1u) != 0u) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, key));
        } else {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert_then_query(&f, key, 2u, &over));
        }
        if (i % 97u == 0u) {
            TEST_ASSERT_EQUAL_UINT32(scan_zeros(&f), pds_cbf_zero_counters(&f));
        }
    }
    TEST_ASSERT_EQUAL_UINT32(scan_zeros(&f), pds_cbf_zero_counters(&f));
}

/* ---- cardinality ------------------------------------------------------------------------------------ */

static void test_cardinality_empty_is_zero(void)
{
    pds_cbf_t f;
    double n = -1.0;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(4096u, 0u), 4096u, 5u, 8u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_cardinality(&f, &n));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, n);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_cardinality(&f, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cbf_cardinality(NULL, &n));
}

static void test_cardinality_matches_formula(void)
{
    pds_cbf_t f;
    uint64_t st = 8u;
    uint32_t i;
    double n = 0.0, expected;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(4096u, 0u), 4096u, 5u, 8u, 1u));
    for (i = 0; i < 300u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, (uint32_t)splitmix64_next(&st)));
    }
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_cardinality(&f, &n));
    expected = ((double)f.m / (double)f.k) * log((double)f.m / (double)f.zeros);
    TEST_ASSERT_DOUBLE_WITHIN(1e-9, expected, n);
    TEST_ASSERT_DOUBLE_WITHIN(15.0, 300.0, n); /* ~5 % of 300 */
}

static void test_cardinality_ignores_repeated_keys(void)
{
    pds_cbf_t f;
    uint32_t i;
    uint32_t v_after_first;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(1024u, 0u), 1024u, 5u, 2u, 2u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 12345u));
    v_after_first = pds_cbf_zero_counters(&f);
    for (i = 0; i < 50u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, 12345u));
    }
    TEST_ASSERT_EQUAL_UINT32(v_after_first, pds_cbf_zero_counters(&f));
}

static void test_cardinality_reports_saturation(void)
{
    pds_cbf_t f;
    uint64_t st = 3u;
    uint32_t i;
    double n = 123.0;

    /* 4 bytes at c = 8: m = 4 counters; they all fill up quickly. */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(4u, 0u), 4u, 8u, 2u, 1u));
    for (i = 0; i < 200u && pds_cbf_zero_counters(&f) > 0u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_insert(&f, (uint32_t)splitmix64_next(&st)));
    }
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_zero_counters(&f));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_SATURATED, pds_cbf_cardinality(&f, &n));
    TEST_ASSERT_EQUAL_DOUBLE(123.0, n);
}

static void test_array_bytes_is_the_budget(void)
{
    pds_cbf_t f;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(4096u, 0u), 4096u, 5u, 8u, 1u));
    TEST_ASSERT_EQUAL_size_t(4096u, pds_cbf_array_bytes(&f));
    TEST_ASSERT_EQUAL_size_t(0u, pds_cbf_array_bytes(NULL));
}

static void test_counter_out_of_range_reads_zero(void)
{
    pds_cbf_t f;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cbf_init(&f, arena_prepare(64u, 0u), 64u, 5u, 2u, 1u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counter(&f, f.m));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cbf_counter(NULL, 0u));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_counters_for);
    RUN_TEST(test_init_rejects_bad_arguments);
    RUN_TEST(test_init_rejects_buffer_without_a_counter);
    RUN_TEST(test_max_k_is_16);
    RUN_TEST(test_init_sets_geometry_and_zeroes_exactly_buf_len);
    RUN_TEST(test_packing_matches_shadow_for_every_counter_width);
    RUN_TEST(test_packing_matches_shadow_c5_large);
    RUN_TEST(test_counter_saturates_without_wrapping);
    RUN_TEST(test_saturation_does_not_corrupt_neighbours);
    RUN_TEST(test_duplicate_index_in_one_insert_increments_twice);
    RUN_TEST(test_query_argument_validation);
    RUN_TEST(test_query_flips_exactly_at_theta);
    RUN_TEST(test_insert_then_query_matches_insert_plus_query);
    RUN_TEST(test_insert_then_query_sees_duplicate_hits_of_same_insert);
    RUN_TEST(test_no_false_negatives);
    RUN_TEST(test_reset_zeroes_and_restores_v);
    RUN_TEST(test_incremental_v_equals_full_scan);
    RUN_TEST(test_cardinality_empty_is_zero);
    RUN_TEST(test_cardinality_matches_formula);
    RUN_TEST(test_cardinality_ignores_repeated_keys);
    RUN_TEST(test_cardinality_reports_saturation);
    RUN_TEST(test_array_bytes_is_the_budget);
    RUN_TEST(test_counter_out_of_range_reads_zero);
    return UNITY_END();
}
