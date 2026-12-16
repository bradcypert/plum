#ifndef PLUM_CRYPTO_KEY_H
#define PLUM_CRYPTO_KEY_H

// The owning Plum handle must stay alive for the entire native operation.
// Supplying a nonce buffer reserves a fresh nonce for sealing. Passing NULL
// borrows the same immutable key for opening a message.
const unsigned char *plum_crypto_key_borrow(long long token, unsigned char *nonce);
long long plum_crypto_key_create(void);
void plum_crypto_key_drop(long long token);

#endif
