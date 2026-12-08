#ifndef PDS_HASH_H
#define PDS_HASH_H

#include <stddef.h>
#include <stdint.h>

/* MurmurHash3_x64_128 (public domain, Austin Appleby). One pass over `key`
 * (byte-based, so it works identically for IPv4/IPv6 keys and needs no
 * change for wider keys) produces two 64-bit outputs h1/h2, used by the
 * Bloom filter's Kirsch-Mitzenmacher index derivation. Block reads use
 * memcpy so unaligned buffers are safe on architectures that trap on
 * misaligned access (ARM, Xtensa). */
void pds_murmur3_x64_128(const void *key, size_t len, uint32_t seed,
                          uint64_t *h1, uint64_t *h2);

#endif /* PDS_HASH_H */
