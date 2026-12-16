// Linker wrappers for the Linux AEAD integration test only. Production
// callers cannot inject keys or choose a nonce.
#include <assert.h>
#include <stddef.h>

static unsigned char *live;
static int attempts;
static int wipes;

long long __wrap_plum_random_bytes(unsigned char *out, long long length) {
    assert(!live && length == 32);
    live = out;
    ++attempts;
    // Partial entropy failure, then the key from RFC 8439 section 2.8.2.
    int n = attempts == 1 ? 17 : 32;
    for (int i = 0; i < n; ++i) out[i] = (unsigned char)(0x80 + i);
    return attempts == 1 ? -1 : 0;
}

void __real_plum_crypto_wipe(unsigned char *, long long);
void __wrap_plum_crypto_wipe(unsigned char *out, long long length) {
    __real_plum_crypto_wipe(out, length);
    for (long long i = 0; i < length; ++i) assert(out[i] == 0);
    if (out == live) {
        assert(length >= 32);
        live = NULL;
        ++wipes;
    }
}

void crypto_test_key_released(void) {
    assert(attempts == 2 && wipes == 2 && !live);
}
