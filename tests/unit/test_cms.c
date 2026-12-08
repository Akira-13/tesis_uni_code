#include <math.h>
#include <string.h>

#include "unity.h"
#include "pds/cms.h"
#include "pds/uhash.h"
#include "prng.h"

void setUp(void) {}
void tearDown(void) {}

/* Word arena with guard words around the counter array (see test_cbf.c). */
#define GUARD_WORDS 8u
#define GUARD_WORD 0xA5A5A5A5u
#define ARENA_WORDS 4096u

static uint32_t arena[GUARD_WORDS + ARENA_WORDS + GUARD_WORDS];

static uint32_t *arena_prepare(size_t bytes, uint8_t fill)
{
    size_t i;
    for (i = 0; i < sizeof(arena) / sizeof(arena[0]); i++) {
        arena[i] = GUARD_WORD;
    }
    memset(arena + GUARD_WORDS, fill, bytes);
    return arena + GUARD_WORDS;
}

/* Guards sit right before the buffer and right after its last byte
 * (rounded up to whole words, the buffer size in tests is a multiple of 4). */
static void assert_guards_intact(size_t bytes)
{
    size_t words = bytes / 4u;
    size_t i;
    for (i = 0; i < GUARD_WORDS; i++) {
        TEST_ASSERT_EQUAL_HEX32(GUARD_WORD, arena[i]);
        TEST_ASSERT_EQUAL_HEX32(GUARD_WORD, arena[GUARD_WORDS + words + i]);
    }
}

static uint32_t index_of(const pds_cms_t *s, uint32_t row, uint32_t key)
{
    return pds_uhash_eval(&s->h[row], key, s->w);
}

static uint32_t scan_row_zeros(const pds_cms_t *s, uint32_t row)
{
    uint32_t c, z = 0u;
    for (c = 0; c < s->w; c++) {
        if (pds_cms_counter(s, row, c) == 0u) {
            z++;
        }
    }
    return z;
}

/* ---- geometry ------------------------------------------------------------------ */

static void test_width_for(void)
{
    TEST_ASSERT_EQUAL_UINT32(256u, pds_cms_width_for(4096u, 4u));
    TEST_ASSERT_EQUAL_UINT32(64u, pds_cms_width_for(1024u, 4u));
    TEST_ASSERT_EQUAL_UINT32(512u, pds_cms_width_for(4096u, 2u));
    TEST_ASSERT_EQUAL_UINT32(255u, pds_cms_width_for(4095u, 4u)); /* floor(4095/16) */
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_width_for(4096u, 0u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_width_for(4096u, PDS_CMS_MAX_D + 1u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_width_for(15u, 4u));
}

static void test_defaults(void)
{
    TEST_ASSERT_EQUAL_UINT32(4u, PDS_CMS_DEFAULT_D);
    TEST_ASSERT_TRUE(PDS_CMS_MAX_D >= PDS_CMS_DEFAULT_D);
}

static void test_init_rejects_bad_arguments(void)
{
    pds_cms_t s;
    uint32_t *b = arena_prepare(256u, 0u);

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_init(NULL, b, 256u, 4u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_init(&s, NULL, 256u, 4u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_init(&s, b, 256u, 0u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_init(&s, b, 256u, PDS_CMS_MAX_D + 1u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_BUF, pds_cms_init(&s, b, 12u, 4u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_BUF, pds_cms_init(&s, b, 0u, 4u, 1u));
}

static void test_init_geometry_and_exact_zeroing(void)
{
    pds_cms_t s;
    uint32_t *b = arena_prepare(4096u, 0xFFu);
    uint32_t r;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, b, 4096u, 4u, 7u));
    TEST_ASSERT_EQUAL_UINT32(256u, s.w);
    TEST_ASSERT_EQUAL_UINT32(4u, s.d);
    TEST_ASSERT_EQUAL_size_t(4096u, pds_cms_array_bytes(&s));
    for (r = 0; r < 4u; r++) {
        TEST_ASSERT_EQUAL_UINT32(256u, pds_cms_row_zeros(&s, r));
    }
    TEST_ASSERT_EACH_EQUAL_UINT32(0u, b, 1024u);
    assert_guards_intact(4096u);
}

static void test_init_uses_only_whole_rows_when_budget_is_not_a_multiple(void)
{
    /* 4095 bytes -> w = 255 -> 4 * 255 * 4 = 4080 bytes used; the remaining
     * words of the caller's buffer are left alone. */
    pds_cms_t s;
    uint32_t *b = arena_prepare(4096u, 0xFFu);

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, b, 4095u, 4u, 7u));
    TEST_ASSERT_EQUAL_UINT32(255u, s.w);
    TEST_ASSERT_EQUAL_size_t(4080u, pds_cms_array_bytes(&s));
    TEST_ASSERT_EACH_EQUAL_UINT32(0u, b, 1020u);
    TEST_ASSERT_EQUAL_HEX32(0xFFFFFFFFu, b[1020]);
}

/* ---- insert / estimate ----------------------------------------------------------- */

static void test_estimate_of_single_key_counts_inserts(void)
{
    pds_cms_t s;
    uint32_t est = 99u, i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(4096u, 0u), 4096u, 4u, 3u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&s, 0xC0A80001u, &est));
    TEST_ASSERT_EQUAL_UINT32(0u, est);
    for (i = 1u; i <= 20u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, 0xC0A80001u));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&s, 0xC0A80001u, &est));
        TEST_ASSERT_EQUAL_UINT32(i, est);
    }
}

static void test_insert_increments_exactly_one_counter_per_row(void)
{
    pds_cms_t s;
    uint32_t r, c;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(4096u, 0u), 4096u, 4u, 3u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, 4242u));
    for (r = 0; r < 4u; r++) {
        uint32_t total = 0u;
        for (c = 0; c < s.w; c++) {
            total += pds_cms_counter(&s, r, c);
        }
        TEST_ASSERT_EQUAL_UINT32(1u, total);
        TEST_ASSERT_EQUAL_UINT32(1u, pds_cms_counter(&s, r, index_of(&s, r, 4242u)));
        TEST_ASSERT_EQUAL_UINT32(s.w - 1u, pds_cms_row_zeros(&s, r));
    }
    assert_guards_intact(4096u);
}

static void test_estimate_is_min_over_rows(void)
{
    pds_cms_t s;
    uint32_t est = 0u;
    uint32_t r;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(4096u, 0u), 4096u, 4u, 3u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, 10u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, 10u));
    /* inflate three of the four rows for key 10, leave row 2 at 2 */
    for (r = 0; r < 4u; r++) {
        if (r != 2u) {
            s.cnt[r * s.w + index_of(&s, r, 10u)] += 100u;
        }
    }
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&s, 10u, &est));
    TEST_ASSERT_EQUAL_UINT32(2u, est);
}

static void test_never_underestimates_and_validates_arguments(void)
{
    pds_cms_t s;
    uint32_t truth[200];
    uint64_t st = 5u;
    uint32_t i, est;

    memset(truth, 0, sizeof(truth));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(1024u, 0u), 1024u, 4u, 3u));
    for (i = 0; i < 5000u; i++) {
        uint32_t key = (uint32_t)(splitmix64_next(&st) % 200u);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, key));
        truth[key]++;
    }
    for (i = 0; i < 200u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&s, i, &est));
        TEST_ASSERT_TRUE(est >= truth[i]);
    }

    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_insert(NULL, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_estimate(NULL, 1u, &est));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_estimate(&s, 1u, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_insert_then_estimate(NULL, 1u, &est));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_insert_then_estimate(&s, 1u, NULL));
}

static void test_insert_then_estimate_matches_insert_plus_estimate(void)
{
    pds_cms_t a, b;
    static uint32_t other[256];
    uint64_t st = 77u;
    uint32_t i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&a, arena_prepare(1024u, 0u), 1024u, 4u, 9u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&b, other, sizeof(other), 4u, 9u));
    for (i = 0; i < 4000u; i++) {
        uint32_t key = (uint32_t)(splitmix64_next(&st) % 300u);
        uint32_t e1 = 0u, e2 = 0u;
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert_then_estimate(&a, key, &e1));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&b, key));
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_estimate(&b, key, &e2));
        TEST_ASSERT_EQUAL_UINT32(e2, e1);
    }
}

static void test_counters_saturate_at_uint32_max(void)
{
    pds_cms_t s;
    uint32_t est = 0u, r;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(256u, 0u), 256u, 4u, 3u));
    for (r = 0; r < 4u; r++) {
        s.cnt[r * s.w + index_of(&s, r, 55u)] = UINT32_MAX - 1u;
    }
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert_then_estimate(&s, 55u, &est));
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, est);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert_then_estimate(&s, 55u, &est));
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, est); /* no wrap to 0 */
    for (r = 0; r < 4u; r++) {
        TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, pds_cms_counter(&s, r, index_of(&s, r, 55u)));
    }
}

/* ---- V_j ------------------------------------------------------------------------------ */

static void test_incremental_v_equals_full_scan(void)
{
    pds_cms_t s;
    uint64_t st = 2024u;
    uint32_t i, r;
    uint32_t est;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(1024u, 0u), 1024u, 4u, 17u));
    for (i = 1u; i <= 3000u; i++) {
        uint32_t key = (uint32_t)splitmix64_next(&st);
        if ((i & 1u) != 0u) {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, key));
        } else {
            TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert_then_estimate(&s, key, &est));
        }
        if (i % 101u == 0u) {
            for (r = 0; r < 4u; r++) {
                TEST_ASSERT_EQUAL_UINT32(scan_row_zeros(&s, r), pds_cms_row_zeros(&s, r));
            }
        }
    }
}

static void test_reset_restores_everything(void)
{
    pds_cms_t s;
    uint32_t i, r;
    uint64_t st = 6u;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(1024u, 0u), 1024u, 4u, 5u));
    for (i = 0; i < 500u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, (uint32_t)splitmix64_next(&st)));
    }
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_reset(&s));
    for (r = 0; r < 4u; r++) {
        TEST_ASSERT_EQUAL_UINT32(s.w, pds_cms_row_zeros(&s, r));
    }
    TEST_ASSERT_EACH_EQUAL_UINT32(0u, arena + GUARD_WORDS, 256u);
    assert_guards_intact(1024u);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_reset(NULL));
}

/* ---- cardinality --------------------------------------------------------------------------- */

static void test_cardinality_empty_and_args(void)
{
    pds_cms_t s;
    double n = -1.0;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(4096u, 0u), 4096u, 4u, 5u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_cardinality(&s, &n));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, n);
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_cardinality(&s, NULL));
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_cms_cardinality(NULL, &n));
}

static void test_cardinality_matches_formula(void)
{
    pds_cms_t s;
    uint64_t st = 12u;
    uint32_t i, r;
    double n = 0.0, expected = 0.0;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(4096u, 0u), 4096u, 4u, 5u));
    for (i = 0; i < 200u; i++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, (uint32_t)splitmix64_next(&st)));
    }
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_cardinality(&s, &n));
    for (r = 0; r < 4u; r++) {
        expected += (double)s.w * log((double)s.w / (double)pds_cms_row_zeros(&s, r));
    }
    expected /= 4.0;
    TEST_ASSERT_DOUBLE_WITHIN(1e-9, expected, n);
    TEST_ASSERT_DOUBLE_WITHIN(20.0, 200.0, n); /* ~10 % of 200 */
}

static void test_cardinality_reports_saturation_when_any_row_is_full(void)
{
    pds_cms_t s;
    uint64_t st = 1u;
    double n = 321.0;

    /* 16 bytes, d = 4 -> w = 1: every key hits the single counter of each row */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(16u, 0u), 16u, 4u, 1u));
    TEST_ASSERT_EQUAL_UINT32(1u, s.w);
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_cardinality(&s, &n));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_insert(&s, (uint32_t)splitmix64_next(&st)));
    n = 321.0;
    TEST_ASSERT_EQUAL_INT(PDS_ERR_SATURATED, pds_cms_cardinality(&s, &n));
    TEST_ASSERT_EQUAL_DOUBLE(321.0, n); /* untouched */

    /* A single saturated row is enough. */
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_reset(&s));
    s.zeros[2] = 0u;
    TEST_ASSERT_EQUAL_INT(PDS_ERR_SATURATED, pds_cms_cardinality(&s, &n));
}

/* ---- helpers --------------------------------------------------------------------------------- */

static void test_accuracy_and_saturation_helpers(void)
{
    TEST_ASSERT_DOUBLE_WITHIN(1e-12, 2.718281828459045 / 256.0, pds_cms_epsilon(256u));
    TEST_ASSERT_DOUBLE_WITHIN(1e-12, exp(-4.0), pds_cms_delta(4u));
    TEST_ASSERT_DOUBLE_WITHIN(0.5, 1419.6, pds_cms_saturation_point(256u));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, pds_cms_epsilon(0u));
    TEST_ASSERT_EQUAL_DOUBLE(0.0, pds_cms_saturation_point(0u));
}

static void test_out_of_range_accessors_return_zero(void)
{
    pds_cms_t s;
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_cms_init(&s, arena_prepare(256u, 0u), 256u, 4u, 5u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_counter(&s, 4u, 0u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_counter(&s, 0u, s.w));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_row_zeros(&s, 4u));
    TEST_ASSERT_EQUAL_UINT32(0u, pds_cms_counter(NULL, 0u, 0u));
    TEST_ASSERT_EQUAL_size_t(0u, pds_cms_array_bytes(NULL));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_width_for);
    RUN_TEST(test_defaults);
    RUN_TEST(test_init_rejects_bad_arguments);
    RUN_TEST(test_init_geometry_and_exact_zeroing);
    RUN_TEST(test_init_uses_only_whole_rows_when_budget_is_not_a_multiple);
    RUN_TEST(test_estimate_of_single_key_counts_inserts);
    RUN_TEST(test_insert_increments_exactly_one_counter_per_row);
    RUN_TEST(test_estimate_is_min_over_rows);
    RUN_TEST(test_never_underestimates_and_validates_arguments);
    RUN_TEST(test_insert_then_estimate_matches_insert_plus_estimate);
    RUN_TEST(test_counters_saturate_at_uint32_max);
    RUN_TEST(test_incremental_v_equals_full_scan);
    RUN_TEST(test_reset_restores_everything);
    RUN_TEST(test_cardinality_empty_and_args);
    RUN_TEST(test_cardinality_matches_formula);
    RUN_TEST(test_cardinality_reports_saturation_when_any_row_is_full);
    RUN_TEST(test_accuracy_and_saturation_helpers);
    RUN_TEST(test_out_of_range_accessors_return_zero);
    return UNITY_END();
}
