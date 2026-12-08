#include "unity.h"
#include "countmap.h"

void setUp(void) {}
void tearDown(void) {}

static void test_new_map_is_empty(void)
{
    countmap_t m;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    TEST_ASSERT_EQUAL_UINT32(0u, countmap_size(&m));
    countmap_free(&m);
}

static void test_inc_returns_new_count_and_counts_distinct_keys(void)
{
    countmap_t m;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_inc(&m, 42u));
    TEST_ASSERT_EQUAL_UINT32(2u, countmap_inc(&m, 42u));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_inc(&m, 7u));
    TEST_ASSERT_EQUAL_UINT32(3u, countmap_inc(&m, 42u));
    TEST_ASSERT_EQUAL_UINT32(2u, countmap_size(&m));
    TEST_ASSERT_EQUAL_UINT32(3u, countmap_get(&m, 42u));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_get(&m, 7u));
    TEST_ASSERT_EQUAL_UINT32(0u, countmap_get(&m, 99u));
    countmap_free(&m);
}

static void test_key_zero_is_a_valid_key(void)
{
    countmap_t m;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_inc(&m, 0u));
    TEST_ASSERT_EQUAL_UINT32(2u, countmap_inc(&m, 0u));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_size(&m));
    countmap_free(&m);
}

static void test_entries_come_back_in_first_seen_order(void)
{
    countmap_t m;
    uint32_t key = 0u, cnt = 0u;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    countmap_inc(&m, 30u);
    countmap_inc(&m, 10u);
    countmap_inc(&m, 30u);
    countmap_inc(&m, 20u);
    countmap_entry(&m, 0u, &key, &cnt);
    TEST_ASSERT_EQUAL_UINT32(30u, key);
    TEST_ASSERT_EQUAL_UINT32(2u, cnt);
    countmap_entry(&m, 1u, &key, &cnt);
    TEST_ASSERT_EQUAL_UINT32(10u, key);
    TEST_ASSERT_EQUAL_UINT32(1u, cnt);
    countmap_entry(&m, 2u, &key, &cnt);
    TEST_ASSERT_EQUAL_UINT32(20u, key);
    TEST_ASSERT_EQUAL_UINT32(1u, cnt);
    countmap_free(&m);
}

static void test_grows_past_initial_capacity_without_losing_counts(void)
{
    countmap_t m;
    uint32_t i;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    for (i = 0; i < 50000u; i++) {
        countmap_inc(&m, i * 2654435761u);
    }
    for (i = 0; i < 50000u; i += 2u) {
        countmap_inc(&m, i * 2654435761u);
    }
    TEST_ASSERT_EQUAL_UINT32(50000u, countmap_size(&m));
    for (i = 0; i < 50000u; i++) {
        TEST_ASSERT_EQUAL_UINT32((i % 2u == 0u) ? 2u : 1u,
                                 countmap_get(&m, i * 2654435761u));
    }
    countmap_free(&m);
}

static void test_clear_forgets_everything_and_map_is_reusable(void)
{
    countmap_t m;
    uint32_t i;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    for (i = 0; i < 10u; i++) {
        countmap_inc(&m, i);
    }
    countmap_clear(&m);
    TEST_ASSERT_EQUAL_UINT32(0u, countmap_size(&m));
    TEST_ASSERT_EQUAL_UINT32(0u, countmap_get(&m, 3u));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_inc(&m, 3u));
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_size(&m));
    countmap_free(&m);
}

static void test_clear_after_growth_resets_large_maps_too(void)
{
    countmap_t m;
    uint32_t i;
    TEST_ASSERT_EQUAL_INT(0, countmap_init(&m));
    for (i = 0; i < 20000u; i++) {
        countmap_inc(&m, i);
    }
    countmap_clear(&m);
    TEST_ASSERT_EQUAL_UINT32(0u, countmap_size(&m));
    for (i = 0; i < 20000u; i++) {
        TEST_ASSERT_EQUAL_UINT32(0u, countmap_get(&m, i));
    }
    TEST_ASSERT_EQUAL_UINT32(1u, countmap_inc(&m, 5u));
    countmap_free(&m);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_new_map_is_empty);
    RUN_TEST(test_inc_returns_new_count_and_counts_distinct_keys);
    RUN_TEST(test_key_zero_is_a_valid_key);
    RUN_TEST(test_entries_come_back_in_first_seen_order);
    RUN_TEST(test_grows_past_initial_capacity_without_losing_counts);
    RUN_TEST(test_clear_forgets_everything_and_map_is_reusable);
    RUN_TEST(test_clear_after_growth_resets_large_maps_too);
    return UNITY_END();
}
