#ifndef PDS_UHASH_H
#define PDS_UHASH_H

#include <stddef.h>
#include <stdint.h>

#include "pds/status.h"

/* Carter-Wegman universal hash family over the Mersenne prime
 * p = 2^61 - 1:
 *
 *     h_{a,b}(x) = ((a * x + b) mod p) mod m,
 *
 * with a in [1, p-1], b in [0, p-1] and x a 32-bit key (an IPv4 address in
 * host order). Each function is stored as two uint64_t (16 bytes).
 *
 * The modular multiplication does not use __int128: because x < 2^32 and
 * a < 2^61, `a` is split in 32-bit halves, the partial products fit in 64
 * bits, and the reduction mod p is done by Mersenne folding
 * ((v & p) + (v >> 61)). This builds unchanged on 32-bit targets (ESP32). */

#define PDS_UHASH_P ((uint64_t)0x1FFFFFFFFFFFFFFFULL) /* 2^61 - 1 */

typedef struct pds_uhash {
    uint64_t a; /* multiplier, in [1, p-1] */
    uint64_t b; /* offset, in [0, p-1] */
} pds_uhash_t;

/* (a * x + b) mod p, in [0, p-1]. Requires h->a < p and h->b < p. */
uint64_t pds_uhash_mod_p(const pds_uhash_t *h, uint32_t x);

/* h_{a,b}(x) in [0, m). Requires m >= 1; m == 0 yields 0. */
uint32_t pds_uhash_eval(const pds_uhash_t *h, uint32_t x, uint32_t m);

/* Fill `out[0..n)` with functions derived deterministically from `seed`
 * (splitmix64 stream with rejection sampling so that a in [1, p-1] and
 * b in [0, p-1]). The same seed always yields the same functions.
 *
 * Returns PDS_ERR_ARG if out == NULL (and n > 0), PDS_OK otherwise. */
pds_status_t pds_uhash_derive(pds_uhash_t *out, size_t n, uint64_t seed);

#endif /* PDS_UHASH_H */
