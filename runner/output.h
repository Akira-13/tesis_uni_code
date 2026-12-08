#ifndef PDS_RUNNER_OUTPUT_H
#define PDS_RUNNER_OUTPUT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "detector.h"

/* On-disk formats written by pds_run.
 *
 * Windows CSV: header OUT_WINDOWS_HEADER, then one row per window
 *   idx,R,alarm_f,D_hat,saturated,alarm_d,alarm
 * with booleans as 0/1 and D_hat printed with 6 decimals, left empty when
 * the structure is saturated.
 *
 * Sources file: fixed 20-byte little-endian records, sorted by window then
 * first-seen order within the window:
 *   offset 0  u32 win         window index
 *   offset 4  u32 src         source IPv4 (host-order uint32)
 *   offset 8  u32 true_count  exact events of src in the window
 *   offset 12 u8  flagged     structure reports count >= theta_f at window end
 *   offset 13 u8[3] padding (zero)
 *   offset 16 u32 est         CMS min estimate (0 for CBF, true count for exact) */

#define OUT_WINDOWS_HEADER "idx,R,alarm_f,D_hat,saturated,alarm_d,alarm\n"
#define OUT_SOURCE_RECORD_BYTES 20u

/* Writes one NUL-terminated row into buf. Returns the row length, or 0 if it
 * does not fit. */
size_t out_format_window_row(char *buf, size_t cap, uint32_t idx,
                             const det_window_t *w);

void out_pack_source(uint8_t rec[OUT_SOURCE_RECORD_BYTES], uint32_t win,
                     uint32_t src, uint32_t true_count, bool flagged,
                     uint32_t est);

#endif /* PDS_RUNNER_OUTPUT_H */
