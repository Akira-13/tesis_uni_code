#include <string.h>

#include "unity.h"
#include "pds/hash.h"

void setUp(void) {}
void tearDown(void) {}

static void check(const void *key, size_t len, uint32_t seed,
                   uint64_t expected_h1, uint64_t expected_h2)
{
    uint64_t h1 = 0;
    uint64_t h2 = 0;

    pds_murmur3_x64_128(key, len, seed, &h1, &h2);

    TEST_ASSERT_EQUAL_UINT64(expected_h1, h1);
    TEST_ASSERT_EQUAL_UINT64(expected_h2, h2);
}

/* Fixed vectors computed independently with Python's `mmh3` package
 * (x64arch=True, hash_bytes -> first 8 bytes little-endian = h1, next 8 =
 * h2), NOT with this implementation, so a bug shared between the two would
 * be unlikely to produce identical results by chance. */

static void test_empty_seed0(void)
{
    check("", 0, 0u, 0x0000000000000000ULL, 0x0000000000000000ULL);
}

static void test_empty_seed1(void)
{
    /* Seed sensitivity: same (empty) input, different seed -> different hash. */
    check("", 0, 1u, 0x4610abe56eff5cb5ULL, 0x51622daa78f83583ULL);
}

static void test_single_byte(void)
{
    check("a", 1, 0u, 0x85555565f6597889ULL, 0xe6b53a48510e895aULL);
}

static void test_three_bytes(void)
{
    check("abc", 3, 0u, 0xb4963f3f3fad7867ULL, 0x3ba2744126ca2d52ULL);
}

static void test_three_bytes_seed_sensitivity(void)
{
    /* Same "abc" input, different seed -> different hash than seed 0. */
    check("abc", 3, 42u, 0x0d85089fb3cff7d6ULL, 0x7510712b42353d30ULL);
}

static void test_ipv4_key_seed0(void)
{
    static const uint8_t key[4] = {0xC0, 0xA8, 0x01, 0x0A};
    check(key, sizeof(key), 0u, 0x0943ca1f082dc8a1ULL, 0xfbd2cc68640552edULL);
}

static void test_ipv4_key_seed1(void)
{
    static const uint8_t key[4] = {0xC0, 0xA8, 0x01, 0x0A};
    check(key, sizeof(key), 1u, 0xe40fb8b0068c11b3ULL, 0x0cbac5d5cf2b9846ULL);
}

static void test_exact_one_block_16_bytes(void)
{
    check("0123456789012345", 16, 0u, 0xa3293ad698ecb99aULL, 0xc2b5c377f578d37dULL);
}

static void test_one_block_plus_one_tail_byte_17_bytes(void)
{
    check("01234567890123456", 17, 0u, 0xbc740023dbd50048ULL, 0x04d24269d316f8aaULL);
}

static void test_block_plus_nine_tail_bytes_25(void)
{
    /* 25 bytes = one 16-byte block + 9 tail bytes, exercising the k2 tail
     * mixing branch (tail_len > 8). */
    uint8_t key[25];
    size_t i;
    for (i = 0; i < sizeof(key); i++) {
        key[i] = (uint8_t)i;
    }
    check(key, sizeof(key), 0u, 0x3bbe7cb52ee982cbULL, 0xa2d35433beef9ffcULL);
}

static void test_two_full_blocks_32_bytes(void)
{
    uint8_t key[32];
    size_t i;
    for (i = 0; i < sizeof(key); i++) {
        key[i] = (uint8_t)i;
    }
    check(key, sizeof(key), 0u, 0xc66d9022b62f500fULL, 0x1c050a6e34c31151ULL);
}

/* SMHasher's standard self-verification procedure, implemented here (not
 * just asserted against a trusted constant) so a mistake in transcribing
 * 0x6384BA69 from documentation would be caught: hash 256 keys of length
 * i (0..255) with byte values {0,1,...,i-1} and seed (256-i), concatenate
 * all 256*16-byte outputs, hash that with seed 0, and take the first 4
 * bytes of the result (little-endian) as the verification value. */
static void test_smhasher_self_verification(void)
{
    const int hashbytes = 16;
    uint8_t key[256];
    uint8_t hashes[256 * 16];
    uint8_t final_hash[16];
    int i;
    uint32_t verification;
    uint64_t h1;
    uint64_t h2;

    memset(key, 0, sizeof(key));
    memset(hashes, 0, sizeof(hashes));

    for (i = 0; i < 256; i++) {
        key[i] = (uint8_t)i;

        pds_murmur3_x64_128(key, (size_t)i, (uint32_t)(256 - i), &h1, &h2);
        memcpy(&hashes[i * hashbytes + 0], &h1, 8);
        memcpy(&hashes[i * hashbytes + 8], &h2, 8);
    }

    pds_murmur3_x64_128(hashes, sizeof(hashes), 0u, &h1, &h2);
    memcpy(&final_hash[0], &h1, 8);
    memcpy(&final_hash[8], &h2, 8);

    verification = ((uint32_t)final_hash[0] << 0) |
                    ((uint32_t)final_hash[1] << 8) |
                    ((uint32_t)final_hash[2] << 16) |
                    ((uint32_t)final_hash[3] << 24);

    TEST_ASSERT_EQUAL_HEX32(0x6384BA69u, verification);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_empty_seed0);
    RUN_TEST(test_empty_seed1);
    RUN_TEST(test_single_byte);
    RUN_TEST(test_three_bytes);
    RUN_TEST(test_three_bytes_seed_sensitivity);
    RUN_TEST(test_ipv4_key_seed0);
    RUN_TEST(test_ipv4_key_seed1);
    RUN_TEST(test_exact_one_block_16_bytes);
    RUN_TEST(test_one_block_plus_one_tail_byte_17_bytes);
    RUN_TEST(test_block_plus_nine_tail_bytes_25);
    RUN_TEST(test_two_full_blocks_32_bytes);
    RUN_TEST(test_smhasher_self_verification);
    return UNITY_END();
}
