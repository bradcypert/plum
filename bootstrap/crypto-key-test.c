// Exercise the production key lifecycle. Include the implementation so the
// exhaustion test can position a counter without exposing a public setter.
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <sys/wait.h>
#include "../native_stdlib/crypto_key.c"

enum { WORKERS = 8, PER_WORKER = 4096 };
static long long token;
static uint64_t counters[WORKERS][PER_WORKER];

static uint64_t reserve_nonce(void) {
    unsigned char nonce[12];
    assert(plum_crypto_key_borrow(token, nonce));
    for (int i = 0; i < 4; ++i) assert(nonce[i] == 0);
    uint64_t value = 0;
    for (int i = 4; i < 12; ++i) value = (value << 8) | nonce[i];
    return value;
}

static void *reserve_many(void *out) {
    uint64_t *row = out;
    for (int i = 0; i < PER_WORKER; ++i) row[i] = reserve_nonce();
    return NULL;
}

int main(void) {
    token = plum_crypto_key_create();
    assert(token);
    unsigned char nonce[12];
    pid_t pid = fork();
    assert(pid >= 0);
    if (!pid) _exit(plum_crypto_key_borrow(token, nonce) ? 1 : 0);
    int status;
    assert(waitpid(pid, &status, 0) == pid);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);

    pthread_t threads[WORKERS];
    for (int i = 0; i < WORKERS; ++i)
        assert(!pthread_create(&threads[i], NULL, reserve_many, counters[i]));
    unsigned char seen[WORKERS * PER_WORKER] = {0};
    for (int i = 0; i < WORKERS; ++i) {
        assert(!pthread_join(threads[i], NULL));
        for (int j = 0; j < PER_WORKER; ++j) {
            uint64_t n = counters[i][j];
            assert(n < sizeof(seen) && !seen[n]);
            seen[n] = 1;
        }
    }

    PlumSecretKey *key = (PlumSecretKey *)(intptr_t)token;
    atomic_store(&key->next, UINT64_MAX - 1);
    assert(reserve_nonce() == UINT64_MAX - 1);
    assert(!plum_crypto_key_borrow(token, nonce));
    assert(!plum_crypto_key_borrow(token, nonce));
    assert(plum_crypto_key_borrow(token, NULL));
    plum_crypto_key_drop(token);
    puts("key nonce lifecycle: ok");
}
