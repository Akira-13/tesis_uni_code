#ifndef PDS_KEY_H
#define PDS_KEY_H

#include <stdint.h>

/* Encode an IPv4 address as 4 bytes in network byte order (big-endian),
 * independent of host endianness, so keys are identical across
 * architectures (x86, ARM, Xtensa). `ip` is the address in host order,
 * e.g. 192.168.1.10 == 0xC0A8010A. */
void pds_key_ipv4(uint32_t ip, uint8_t out[4]);

#endif /* PDS_KEY_H */
