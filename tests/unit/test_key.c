#include "unity.h"
#include "pds/key.h"

void setUp(void) {}
void tearDown(void) {}

static void test_ipv4_key_is_big_endian(void)
{
    /* 192.168.1.10 -> C0 A8 01 0A */
    uint32_t ip = ((uint32_t)192u << 24) | ((uint32_t)168u << 16) |
                  ((uint32_t)1u << 8) | (uint32_t)10u;
    uint8_t out[4] = {0};

    pds_key_ipv4(ip, out);

    TEST_ASSERT_EQUAL_UINT8(0xC0, out[0]);
    TEST_ASSERT_EQUAL_UINT8(0xA8, out[1]);
    TEST_ASSERT_EQUAL_UINT8(0x01, out[2]);
    TEST_ASSERT_EQUAL_UINT8(0x0A, out[3]);
}

static void test_ipv4_key_zero(void)
{
    uint8_t out[4] = {0xFF, 0xFF, 0xFF, 0xFF};

    pds_key_ipv4(0u, out);

    TEST_ASSERT_EQUAL_UINT8(0x00, out[0]);
    TEST_ASSERT_EQUAL_UINT8(0x00, out[1]);
    TEST_ASSERT_EQUAL_UINT8(0x00, out[2]);
    TEST_ASSERT_EQUAL_UINT8(0x00, out[3]);
}

static void test_ipv4_key_max(void)
{
    uint8_t out[4] = {0};

    pds_key_ipv4(0xFFFFFFFFu, out);

    TEST_ASSERT_EQUAL_UINT8(0xFF, out[0]);
    TEST_ASSERT_EQUAL_UINT8(0xFF, out[1]);
    TEST_ASSERT_EQUAL_UINT8(0xFF, out[2]);
    TEST_ASSERT_EQUAL_UINT8(0xFF, out[3]);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_ipv4_key_is_big_endian);
    RUN_TEST(test_ipv4_key_zero);
    RUN_TEST(test_ipv4_key_max);
    return UNITY_END();
}
