#ifndef PDS_STATUS_H
#define PDS_STATUS_H

/* Common status codes returned by core PDS functions. The core never
 * allocates, performs I/O, or reads the clock; every failure mode is
 * expressed through this enum instead of errno/exceptions. */
typedef enum pds_status {
    PDS_OK = 0,
    PDS_ERR_ARG, /* invalid argument (NULL pointer, out-of-range value) */
    PDS_ERR_BUF, /* caller-provided buffer is too small */
    PDS_ERR_SATURATED /* structure saturated: estimate is undefined */
} pds_status_t;

#endif /* PDS_STATUS_H */
