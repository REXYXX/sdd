#include "pack.h"
#include "size_check.h"
#include <stdio.h>
#include <string.h>

struct test_case {
    const char *name;
    size_t len;
    size_t cap;
    pack_status expected;
};

int main(int argc, char **argv)
{
    const struct test_case cases[] = {
        {"U01", 0, 0, PACK_SPACE},
        {"U02", 0, 1, PACK_OK},
        {"U03", 2, 2, PACK_SPACE},
        {"U04", 255, 256, PACK_OK},
        {"U05", 256, 0, PACK_LENGTH},
        {"U06", SIZE_MAX, SIZE_MAX, PACK_LENGTH}
    };
    if (argc != 2) return 2;
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        const struct test_case *t = &cases[i];
        if (strcmp(argv[1], t->name) == 0) {
            const pack_status actual = check_size(t->len, t->cap);
            if (actual == t->expected) return 0;
            fprintf(stderr, "%s: expected %d, got %d\n", t->name, (int)t->expected, (int)actual);
            return 1;
        }
    }
    return 2;
}
