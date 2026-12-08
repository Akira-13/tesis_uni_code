#include <string.h>

#include "unity.h"
#include "pds/uhash.h"
#include "prng.h"

void setUp(void) {}
void tearDown(void) {}

#define P PDS_UHASH_P

#ifdef __SIZEOF_INT128__
/* Reference implementation, test-only: native 128-bit arithmetic. */
static uint64_t ref_mod_p(uint64_t a, uint64_t b, uint32_t x)
{
    unsigned __int128 v = (unsigned __int128)a * x + b;
    return (uint64_t)(v % P);
}
#endif

static pds_uhash_t make(uint64_t a, uint64_t b)
{
    pds_uhash_t h;
    h.a = a;
    h.b = b;
    return h;
}

/* ---- constants -------------------------------------------------------- */

static void test_p_is_mersenne_61(void)
{
    TEST_ASSERT_EQUAL_UINT64((1ULL << 61) - 1ULL, P);
}

static void test_struct_is_16_bytes(void)
{
    TEST_ASSERT_EQUAL_size_t(16u, sizeof(pds_uhash_t));
}

/* ---- hand-computed values ---------------------------------------------- */

static void test_mod_p_small_values(void)
{
    pds_uhash_t h = make(3u, 5u);
    TEST_ASSERT_EQUAL_UINT64(5u, pds_uhash_mod_p(&h, 0u));
    TEST_ASSERT_EQUAL_UINT64(14u, pds_uhash_mod_p(&h, 3u));
}

static void test_mod_p_wraps_exactly_to_zero(void)
{
    /* a = p-1 ( == -1 mod p ), x = 1, b = 1  ->  (-1 + 1) mod p == 0 */
    pds_uhash_t h = make(P - 1u, 1u);
    TEST_ASSERT_EQUAL_UINT64(0u, pds_uhash_mod_p(&h, 1u));
}

static void test_mod_p_result_is_below_p(void)
{
    pds_uhash_t h = make(P - 1u, P - 1u);
    TEST_ASSERT_TRUE(pds_uhash_mod_p(&h, 0xFFFFFFFFu) < P);
    TEST_ASSERT_TRUE(pds_uhash_mod_p(&h, 0u) < P);
}

static void test_eval_reduces_mod_m(void)
{
    pds_uhash_t h = make(3u, 5u);
    TEST_ASSERT_EQUAL_UINT32(4u, pds_uhash_eval(&h, 3u, 10u)); /* 14 mod 10 */
    TEST_ASSERT_EQUAL_UINT32(0u, pds_uhash_eval(&h, 3u, 1u));
}

static void test_eval_is_always_below_m(void)
{
    uint64_t st = 99u;
    uint32_t i;
    pds_uhash_t h[1];

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h, 1u, 5u));
    for (i = 0; i < 5000u; i++) {
        uint32_t m = (uint32_t)(splitmix64_next(&st) % 100000u) + 1u;
        uint32_t x = (uint32_t)splitmix64_next(&st);
        TEST_ASSERT_TRUE(pds_uhash_eval(&h[0], x, m) < m);
    }
}

#ifdef __SIZEOF_INT128__
/* ---- against the __int128 reference ------------------------------------ */

static void test_mod_p_matches_int128_edge_cases(void)
{
    const uint64_t as[] = {1u, 2u, P - 1u, P - 2u, 1ULL << 32, (1ULL << 32) - 1u,
                           (1ULL << 60), 0x123456789ABCDEFULL};
    const uint64_t bs[] = {0u, 1u, P - 1u, P - 2u, 1ULL << 60};
    const uint32_t xs[] = {0u, 1u, 2u, 0x7FFFFFFFu, 0x80000000u, 0xFFFFFFFEu, 0xFFFFFFFFu};
    size_t i, j, k;

    for (i = 0; i < sizeof(as) / sizeof(as[0]); i++) {
        for (j = 0; j < sizeof(bs) / sizeof(bs[0]); j++) {
            for (k = 0; k < sizeof(xs) / sizeof(xs[0]); k++) {
                pds_uhash_t h = make(as[i], bs[j]);
                TEST_ASSERT_EQUAL_UINT64(ref_mod_p(as[i], bs[j], xs[k]),
                                         pds_uhash_mod_p(&h, xs[k]));
            }
        }
    }
}

static void test_mod_p_matches_int128_random(void)
{
    uint64_t st = 0xC0FFEEu;
    uint32_t i;

    for (i = 0; i < 200000u; i++) {
        uint64_t a = splitmix64_next(&st) % (P - 1u) + 1u;
        uint64_t b = splitmix64_next(&st) % P;
        uint32_t x = (uint32_t)splitmix64_next(&st);
        pds_uhash_t h = make(a, b);
        if (ref_mod_p(a, b, x) != pds_uhash_mod_p(&h, x)) {
            TEST_FAIL_MESSAGE("mod_p differs from __int128 reference");
        }
    }
}

static void test_eval_matches_int128_random(void)
{
    uint64_t st = 0xBEEFu;
    uint32_t i;

    for (i = 0; i < 100000u; i++) {
        uint64_t a = splitmix64_next(&st) % (P - 1u) + 1u;
        uint64_t b = splitmix64_next(&st) % P;
        uint32_t x = (uint32_t)splitmix64_next(&st);
        uint32_t m = (uint32_t)(splitmix64_next(&st) % 100000u) + 1u;
        pds_uhash_t h = make(a, b);
        if ((uint32_t)(ref_mod_p(a, b, x) % m) != pds_uhash_eval(&h, x, m)) {
            TEST_FAIL_MESSAGE("eval differs from __int128 reference");
        }
    }
}
#endif /* __SIZEOF_INT128__ */

/* ---- derive ------------------------------------------------------------ */

static void test_derive_rejects_null(void)
{
    TEST_ASSERT_EQUAL_INT(PDS_ERR_ARG, pds_uhash_derive(NULL, 4u, 1u));
}

static void test_derive_zero_functions_ok(void)
{
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(NULL, 0u, 1u));
}

static void test_derive_respects_parameter_ranges(void)
{
    pds_uhash_t h[256];
    size_t i;
    uint64_t seed;

    for (seed = 0u; seed < 8u; seed++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h, 256u, seed));
        for (i = 0; i < 256u; i++) {
            TEST_ASSERT_TRUE(h[i].a >= 1u && h[i].a <= P - 1u);
            TEST_ASSERT_TRUE(h[i].b <= P - 1u);
        }
    }
}

static void test_derive_is_deterministic_per_seed(void)
{
    pds_uhash_t h1[16], h2[16];

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h1, 16u, 42u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h2, 16u, 42u));
    TEST_ASSERT_EQUAL_MEMORY(h1, h2, sizeof(h1));
}

static void test_derive_prefix_is_stable(void)
{
    /* Asking for fewer functions yields a prefix of the longer list. */
    pds_uhash_t h_long[8], h_short[3];

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h_long, 8u, 7u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h_short, 3u, 7u));
    TEST_ASSERT_EQUAL_MEMORY(h_long, h_short, sizeof(h_short));
}

static void test_derive_different_seeds_differ(void)
{
    pds_uhash_t h1[4], h2[4];
    size_t i;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h1, 4u, 1u));
    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h2, 4u, 2u));
    for (i = 0; i < 4u; i++) {
        TEST_ASSERT_TRUE(h1[i].a != h2[i].a);
        TEST_ASSERT_TRUE(h1[i].b != h2[i].b);
    }
}

static void test_derive_functions_within_one_seed_differ(void)
{
    pds_uhash_t h[8];
    size_t i, j;

    TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h, 8u, 3u));
    for (i = 0; i < 8u; i++) {
        for (j = i + 1u; j < 8u; j++) {
            TEST_ASSERT_TRUE(h[i].a != h[j].a);
        }
    }
}

/* ---- statistical sanity ------------------------------------------------- */

static double chi_square(const pds_uhash_t *h, const uint32_t *keys, size_t n, uint32_t m)
{
    uint32_t counts[256];
    double expected = (double)n / (double)m;
    double chi2 = 0.0;
    size_t i;
    uint32_t b;

    memset(counts, 0, sizeof(counts));
    for (i = 0; i < n; i++) {
        counts[pds_uhash_eval(h, keys[i], m)]++;
    }
    for (b = 0; b < m; b++) {
        double d = (double)counts[b] - expected;
        chi2 += d * d / expected;
    }
    return chi2;
}

static void test_uniformity_chi_square(void)
{
    /* m = 64 buckets, 5000 keys; df = 63, mean 63, sd ~11.2. The bound
     * 63 + 6 sd = 130 makes a false alarm vanishingly unlikely. Both
     * random keys and a structured (consecutive /16) key set are used. */
    enum { N = 5000, M = 64 };
    static uint32_t keys[N];
    pds_uhash_t h[1];
    uint64_t st = 12345u;
    uint64_t seed;
    int i;

    for (seed = 1u; seed <= 6u; seed++) {
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h, 1u, seed));

        for (i = 0; i < N; i++) {
            keys[i] = (uint32_t)splitmix64_next(&st);
        }
        TEST_ASSERT_TRUE(chi_square(h, keys, N, M) < 130.0);

        for (i = 0; i < N; i++) {
            keys[i] = 0x0A000000u + (uint32_t)i; /* 10.0.0.0 + i */
        }
        TEST_ASSERT_TRUE(chi_square(h, keys, N, M) < 130.0);
    }
}

static void test_pairwise_collision_rate_is_about_one_over_m(void)
{
    /* Universality: for x != y, Pr[h(x) == h(y)] <= ~1/m over the random
     * choice of h. Expected collisions: trials/m = 3125 (sd ~56); accept
     * +-10 % (about 5.5 sd). */
    enum { TRIALS = 200000, M = 64 };
    uint64_t st = 777u;
    uint32_t collisions = 0u;
    int t;

    for (t = 0; t < TRIALS; t++) {
        pds_uhash_t h[1];
        uint32_t x = (uint32_t)splitmix64_next(&st);
        uint32_t y = x + 1u + (uint32_t)(splitmix64_next(&st) % 1000u);
        TEST_ASSERT_EQUAL_INT(PDS_OK, pds_uhash_derive(h, 1u, splitmix64_next(&st)));
        if (pds_uhash_eval(&h[0], x, M) == pds_uhash_eval(&h[0], y, M)) {
            collisions++;
        }
    }
    TEST_ASSERT_UINT32_WITHIN(312u, 3125u, collisions);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_p_is_mersenne_61);
    RUN_TEST(test_struct_is_16_bytes);
    RUN_TEST(test_mod_p_small_values);
    RUN_TEST(test_mod_p_wraps_exactly_to_zero);
    RUN_TEST(test_mod_p_result_is_below_p);
    RUN_TEST(test_eval_reduces_mod_m);
    RUN_TEST(test_eval_is_always_below_m);
#ifdef __SIZEOF_INT128__
    RUN_TEST(test_mod_p_matches_int128_edge_cases);
    RUN_TEST(test_mod_p_matches_int128_random);
    RUN_TEST(test_eval_matches_int128_random);
#endif
    RUN_TEST(test_derive_rejects_null);
    RUN_TEST(test_derive_zero_functions_ok);
    RUN_TEST(test_derive_respects_parameter_ranges);
    RUN_TEST(test_derive_is_deterministic_per_seed);
    RUN_TEST(test_derive_prefix_is_stable);
    RUN_TEST(test_derive_different_seeds_differ);
    RUN_TEST(test_derive_functions_within_one_seed_differ);
    RUN_TEST(test_uniformity_chi_square);
    RUN_TEST(test_pairwise_collision_rate_is_about_one_over_m);
    return UNITY_END();
}
