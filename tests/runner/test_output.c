#include <math.h>
#include <string.h>

#include "unity.h"
#include "output.h"

void setUp(void) {}
void tearDown(void) {}

static void test_window_row_normal(void)
{
    char buf[128];
    det_window_t w;
    memset(&w, 0, sizeof(w));
    w.R = 12u;
    w.alarm_f = true;
    w.D_hat = 3.5;
    w.alarm_d = false;
    w.alarm = true;
    TEST_ASSERT_TRUE(out_format_window_row(buf, sizeof(buf), 7u, &w) > 0u);
    TEST_ASSERT_EQUAL_STRING("7,12,1,3.500000,0,0,1\n", buf);
}

static void test_window_row_saturated_leaves_d_hat_empty(void)
{
    char buf[128];
    det_window_t w;
    memset(&w, 0, sizeof(w));
    w.R = 5u;
    w.D_hat = INFINITY;
    w.saturated = true;
    w.alarm_d = true;
    w.alarm = true;
    out_format_window_row(buf, sizeof(buf), 0u, &w);
    TEST_ASSERT_EQUAL_STRING("0,5,0,,1,1,1\n", buf);
}

static void test_window_row_reports_truncation_as_zero(void)
{
    char buf[4];
    det_window_t w;
    memset(&w, 0, sizeof(w));
    TEST_ASSERT_EQUAL_UINT32(0u, (uint32_t)out_format_window_row(buf, sizeof(buf), 1u, &w));
}

static void test_header_matches_row_columns(void)
{
    TEST_ASSERT_EQUAL_STRING("idx,R,alarm_f,D_hat,saturated,alarm_d,alarm\n",
                             OUT_WINDOWS_HEADER);
}

static void test_source_record_layout_is_little_endian_20_bytes(void)
{
    uint8_t r[OUT_SOURCE_RECORD_BYTES];
    TEST_ASSERT_EQUAL_UINT32(20u, OUT_SOURCE_RECORD_BYTES);
    memset(r, 0xEE, sizeof(r));
    out_pack_source(r, 0x01020304u, 0x0A0B0C0Du, 0x11u, true, 0x22334455u);
    /* win @0 */
    TEST_ASSERT_EQUAL_HEX8(0x04, r[0]);
    TEST_ASSERT_EQUAL_HEX8(0x03, r[1]);
    TEST_ASSERT_EQUAL_HEX8(0x02, r[2]);
    TEST_ASSERT_EQUAL_HEX8(0x01, r[3]);
    /* src @4 */
    TEST_ASSERT_EQUAL_HEX8(0x0D, r[4]);
    TEST_ASSERT_EQUAL_HEX8(0x0A, r[7]);
    /* true_count @8 */
    TEST_ASSERT_EQUAL_HEX8(0x11, r[8]);
    TEST_ASSERT_EQUAL_HEX8(0x00, r[11]);
    /* flagged @12, pad @13..15 zeroed */
    TEST_ASSERT_EQUAL_HEX8(0x01, r[12]);
    TEST_ASSERT_EQUAL_HEX8(0x00, r[13]);
    TEST_ASSERT_EQUAL_HEX8(0x00, r[15]);
    /* est @16 */
    TEST_ASSERT_EQUAL_HEX8(0x55, r[16]);
    TEST_ASSERT_EQUAL_HEX8(0x22, r[19]);
    out_pack_source(r, 0u, 0u, 0u, false, 0u);
    TEST_ASSERT_EQUAL_HEX8(0x00, r[12]);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_window_row_normal);
    RUN_TEST(test_window_row_saturated_leaves_d_hat_empty);
    RUN_TEST(test_window_row_reports_truncation_as_zero);
    RUN_TEST(test_header_matches_row_columns);
    RUN_TEST(test_source_record_layout_is_little_endian_20_bytes);
    return UNITY_END();
}
