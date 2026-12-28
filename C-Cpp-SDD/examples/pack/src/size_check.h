#ifndef EXAMPLE_SIZE_CHECK_H
#define EXAMPLE_SIZE_CHECK_H
#include "pack.h"

static inline pack_status check_size(size_t len, size_t cap)
{
    if (len > UINT8_MAX) {
        return PACK_LENGTH;
    }
    /* The first output byte holds the length. No len + 1 arithmetic needed. */
    return cap <= len ? PACK_SPACE : PACK_OK;
}
#endif
