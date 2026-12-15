// Linux-only linker wrappers for native-deps-check. Never linked into Plum.
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/syscall.h>

enum { SUCCESS, PARTIAL_ERROR, NO_PROGRESS, COPY_OOM };
static int mode, interrupted, wiped, failed_alloc;
static size_t written;
static unsigned char *start;

void crypto_test_begin(long long scenario) {
    mode = (int)scenario;
    interrupted = wiped = failed_alloc = 0;
    written = 0;
    start = NULL;
}

long __wrap_syscall(long number, ...) {
    assert(number == SYS_getrandom);
    va_list args;
    va_start(args, number);
    unsigned char *out = va_arg(args, unsigned char *);
    size_t n = va_arg(args, size_t);
    unsigned flags = va_arg(args, unsigned);
    va_end(args);
    assert(flags == 0 && n > 0);
    if (!interrupted) {
        interrupted = 1;
        start = out;
        errno = EINTR;
        return -1;
    }
    assert(out == start + written);
    if (written && mode == PARTIAL_ERROR) {
        errno = EIO;
        return -1;
    }
    if (written && mode == NO_PROGRESS) return 0;
    if (n > 37) n = 37;
    for (size_t i = 0; i < n; ++i) out[i] = (unsigned char)(written + i);
    written += n;
    return (long)n;
}

void *__real_malloc(size_t);
void *__wrap_malloc(size_t size) {
    // Fail only the result cell (payload, header and trailing NUL).
    if (mode == COPY_OOM && written == 513 && size == 513 + 17 && !failed_alloc) {
        failed_alloc = 1;
        return NULL;
    }
    return __real_malloc(size);
}

void __real_plum_crypto_wipe(unsigned char *, long long);
void __wrap_plum_crypto_wipe(unsigned char *out, long long n) {
    assert(out == start && n == 513);
    __real_plum_crypto_wipe(out, n);
    for (long long i = 0; i < n; ++i) assert(out[i] == 0);
    ++wiped;
}

void crypto_test_end(void) {
    assert(wiped == 1 && interrupted);
    assert(written == (mode == PARTIAL_ERROR || mode == NO_PROGRESS ? 37 : 513));
    assert(failed_alloc == (mode == COPY_OOM));
}
