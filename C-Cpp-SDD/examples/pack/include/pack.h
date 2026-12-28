#ifndef EXAMPLE_PACK_H
#define EXAMPLE_PACK_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    PACK_OK = 0,
    PACK_POINTER = 1,
    PACK_LENGTH = 2,
    PACK_SPACE = 3
} pack_status;

/*
 * Write one length byte followed by len bytes. Success leaves the tail intact.
 * dst is required. src may be null only for len == 0.
 * Non-null spans must be valid and disjoint. No pointer is retained.
 * On failure nothing is written. Error priority is POINTER, LENGTH, SPACE.
 * Maximum payload is 255 bytes. cap counts the length byte, too.
 */
pack_status pack_bytes(const uint8_t *src, size_t len, uint8_t *dst, size_t cap);

#ifdef __cplusplus
}
#endif
#endif
