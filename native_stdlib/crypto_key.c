// Generated keys never cross the Plum boundary as Bytes. Keep the handle
// lifecycle independent of the optional Mbed TLS archive.
#include "crypto_key.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifndef _WIN32
#include <unistd.h>
#endif

long long plum_random_bytes(unsigned char *out, long long length);
void plum_crypto_wipe(unsigned char *out, long long length);

typedef struct {
    unsigned char bytes[32];
    _Atomic uint64_t next;
#ifndef _WIN32
    pid_t creator;
#endif
} PlumSecretKey;

void plum_crypto_key_drop(long long token) {
    PlumSecretKey *key = (PlumSecretKey *)(intptr_t)token;
    if (!key) return;
    plum_crypto_wipe((unsigned char *)key, sizeof(*key));
    free(key);
}

long long plum_crypto_key_create(void) {
    PlumSecretKey *key = malloc(sizeof(*key));
    if (!key) return 0;
    long long token = (long long)(intptr_t)key;
    if (plum_random_bytes(key->bytes, sizeof(key->bytes)) != 0) {
        plum_crypto_key_drop(token);
        return 0;
    }
    atomic_init(&key->next, 0);
#ifndef _WIN32
    key->creator = getpid();
#endif
    return token;
}

const unsigned char *plum_crypto_key_borrow(long long token, unsigned char *nonce) {
    PlumSecretKey *key = (PlumSecretKey *)(intptr_t)token;
    if (!key) return NULL;
    if (nonce) {
#ifndef _WIN32
        // A fork copies the counter. Only the creating process may seal.
        if (key->creator != getpid()) return NULL;
#endif
        // Reserve before encryption, including on error. All aliases share
        // this counter. Never wrap it, even with concurrent callers.
        uint64_t n = atomic_load_explicit(&key->next, memory_order_relaxed);
        do {
            if (n == UINT64_MAX) return NULL;
        } while (!atomic_compare_exchange_weak_explicit(
            &key->next, &n, n + 1, memory_order_relaxed, memory_order_relaxed));
        memset(nonce, 0, 4);
        for (int i = 0; i < 8; ++i) nonce[11 - i] = (unsigned char)(n >> (8 * i));
    }
    return key->bytes;
}
