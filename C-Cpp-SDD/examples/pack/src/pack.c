#include "pack.h"
#include "size_check.h"
#include <string.h>

pack_status pack_bytes(const uint8_t *src, size_t len, uint8_t *dst, size_t cap)
{
    if (dst == NULL || (src == NULL && len != 0)) {
        return PACK_POINTER;
    }
    const pack_status status = check_size(len, cap);
    if (status != PACK_OK) {
        return status;
    }
    dst[0] = (uint8_t)len;
    if (len != 0) {
        memcpy(dst + 1, src, len);
    }
    return PACK_OK;
}
