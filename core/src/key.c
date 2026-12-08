#include "pds/key.h"

void pds_key_ipv4(uint32_t ip, uint8_t out[4])
{
    out[0] = (uint8_t)((ip >> 24) & 0xFFu);
    out[1] = (uint8_t)((ip >> 16) & 0xFFu);
    out[2] = (uint8_t)((ip >> 8) & 0xFFu);
    out[3] = (uint8_t)(ip & 0xFFu);
}
