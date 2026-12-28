#include <stdio.h>
#include <string.h>
#include <time.h>
int main(int argc, char **argv) {
    char line[32];
    if (argc > 1 && strcmp(argv[1], "--fail") == 0) return 7;
    if (argc > 1 && strcmp(argv[1], "--wait") == 0) {
        time_t start = time(NULL);
        while (difftime(time(NULL), start) < 3) {}
        return 0;
    }
    if (argc > 1 && strcmp(argv[1], "--self-test") == 0) {
        puts("PASS");
        return 0;
    }
    if (argc > 1 && (strstr(argv[1], "payload.bin") != NULL)) {
        if (argc > 2 && strcmp(argv[2], "offline") == 0) return 125;
        puts("PASS");
        return 0;
    }
    if (!fgets(line, sizeof line, stdin)) return feof(stdin) ? 0 : 2;
    if (strncmp(line,"LEFT",4)==0) {
        puts("LEFT 5");
        return 0;
    }
    return 2;
}
