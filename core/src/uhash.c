#include "pds/uhash.h"

/* Fold a value below 2^64 into [0, 2^61 + 7]: since 2^61 == 1 (mod p),
 * v == (v & p) + (v >> 61) (mod p). */
static uint64_t fold(uint64_t v)
{
    return (v & PDS_UHASH_P) + (v >> 61);
}

uint64_t pds_uhash_mod_p(const pds_uhash_t *h, uint32_t x)
{
    const uint64_t a_lo = h->a & 0xFFFFFFFFu;
    const uint64_t a_hi = h->a >> 32; /* < 2^29 because a < 2^61 */
    uint64_t t_hi_part;
    uint64_t t;
    uint64_t r;

    /* a * x = (a_hi * x) * 2^32 + a_lo * x.
     *
     * u = a_hi * x < 2^61. Writing u = u_hi * 2^29 + u_lo (u_lo < 2^29,
     * u_hi < 2^32) gives u * 2^32 = u_hi * 2^61 + u_lo * 2^32, and
     * 2^61 == 1 (mod p), so u * 2^32 == u_hi + (u_lo << 32), which is
     * below 2^61 + 2^32 and therefore fits in 64 bits. */
    t = a_hi * (uint64_t)x;
    t_hi_part = (t >> 29) + ((t & 0x1FFFFFFFu) << 32);

    /* a_lo * x < 2^64, folded to below 2^61 + 8. Summing both parts and b
     * stays below 2^63. */
    r = t_hi_part + fold(a_lo * (uint64_t)x) + h->b;

    r = fold(r);
    r = fold(r);
    if (r >= PDS_UHASH_P) {
        r -= PDS_UHASH_P;
    }
    return r;
}

uint32_t pds_uhash_eval(const pds_uhash_t *h, uint32_t x, uint32_t m)
{
    if (m == 0u) {
        return 0u;
    }
    return (uint32_t)(pds_uhash_mod_p(h, x) % m);
}

/* splitmix64 (Sebastiano Vigna, public domain). */
static uint64_t splitmix64(uint64_t *state)
{
    uint64_t z = (*state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

pds_status_t pds_uhash_derive(pds_uhash_t *out, size_t n, uint64_t seed)
{
    uint64_t state = seed;
    size_t i;

    if (out == NULL && n > 0u) {
        return PDS_ERR_ARG;
    }

    for (i = 0; i < n; i++) {
        uint64_t a;
        uint64_t b;

        /* Draw 61 bits; reject the values outside the valid range
         * (a == 0 or a == p; b == p). Rejection probability is ~2^-60. */
        do {
            a = splitmix64(&state) & PDS_UHASH_P;
        } while (a == 0u || a == PDS_UHASH_P);
        do {
            b = splitmix64(&state) & PDS_UHASH_P;
        } while (b == PDS_UHASH_P);

        out[i].a = a;
        out[i].b = b;
    }
    return PDS_OK;
}
