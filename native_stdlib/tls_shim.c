// TLS transport boundary for Http.  This is intentionally separate from
// net_shim.c: a TLS connection is an opaque session, not a socket fd.
//
// The first implementation uses Mbed TLS' client API.  The Plum ABI sees
// only Int handles, CStrs, and byte counts; certificate loading, hostname
// verification, and the underlying socket remain native details.

#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdint.h>

#include <mbedtls/net_sockets.h>
#include <mbedtls/ssl.h>
#include <mbedtls/error.h>
#include <mbedtls/x509_crt.h>
#include "crypto_key.h"
#include <mbedtls/chachapoly.h>
#include <mbedtls/constant_time.h>
#include <mbedtls/hkdf.h>
#include <mbedtls/sha512.h>

#if defined(_WIN32)
#include <windows.h>
#include <wincrypt.h>
#endif

typedef struct {
    mbedtls_net_context net;
    mbedtls_ssl_context ssl;
    mbedtls_ssl_config config;
    mbedtls_x509_crt ca;
} plum_tls;

static int plum_load_ca(mbedtls_x509_crt *ca) {
#if defined(_WIN32)
    HCERTSTORE store = CertOpenSystemStoreA(0, "ROOT");
    if (store == NULL) return -1;
    int loaded = 0;
    PCCERT_CONTEXT cert = NULL;
    while ((cert = CertEnumCertificatesInStore(store, cert)) != NULL) {
        if (mbedtls_x509_crt_parse_der(ca, cert->pbCertEncoded,
                                       cert->cbCertEncoded) == 0) {
            loaded++;
        }
    }
    CertCloseStore(store, 0);
    return loaded == 0 ? -1 : 0;
#else
    static const char *paths[] = {
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/ssl/cert.pem",
        "/etc/pki/tls/certs/ca-bundle.crt",
        NULL,
    };
    for (int i = 0; paths[i] != NULL; ++i) {
        FILE *f = fopen(paths[i], "rb");
        if (f != NULL) {
            fclose(f);
            return mbedtls_x509_crt_parse_file(ca, paths[i]);
        }
    }
    return -1;
#endif
}

long long tls_connect(const char *host, long long port) {
    plum_tls *t = (plum_tls *)calloc(1, sizeof(*t));
    if (t == NULL) return -1;
    mbedtls_net_init(&t->net);
    mbedtls_ssl_init(&t->ssl);
    mbedtls_ssl_config_init(&t->config);
    mbedtls_x509_crt_init(&t->ca);

    char service[32];
    (void)snprintf(service, sizeof(service), "%lld", port);
    int rc = mbedtls_net_connect(&t->net, host, service, MBEDTLS_NET_PROTO_TCP);
    if (rc != 0 || (rc = plum_load_ca(&t->ca)) != 0 ||
        (rc = mbedtls_ssl_config_defaults(&t->config,
             MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM,
             MBEDTLS_SSL_PRESET_DEFAULT)) != 0) {
        goto fail;
    }
    mbedtls_ssl_conf_authmode(&t->config, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&t->config, &t->ca, NULL);
    if ((rc = mbedtls_ssl_setup(&t->ssl, &t->config)) != 0 ||
        (rc = mbedtls_ssl_set_hostname(&t->ssl, host)) != 0) goto fail;
    mbedtls_ssl_set_bio(&t->ssl, &t->net, mbedtls_net_send,
                        mbedtls_net_recv, NULL);
    do { rc = mbedtls_ssl_handshake(&t->ssl); }
    while (rc == MBEDTLS_ERR_SSL_WANT_READ || rc == MBEDTLS_ERR_SSL_WANT_WRITE);
    if (rc != 0 || mbedtls_ssl_get_verify_result(&t->ssl) != 0) goto fail;
    return (long long)(intptr_t)t;

fail:
    mbedtls_x509_crt_free(&t->ca);
    mbedtls_ssl_config_free(&t->config);
    mbedtls_ssl_free(&t->ssl);
    mbedtls_net_free(&t->net);
    free(t);
    return -1;
}

long long tls_send(long long handle, const char *buf, long long len) {
    plum_tls *t = (plum_tls *)(intptr_t)handle;
    if (t == NULL || len < 0) return -1;
    long long done = 0;
    while (done < len) {
        int n = mbedtls_ssl_write(&t->ssl, (const unsigned char *)buf + done,
                                  (size_t)(len - done));
        if (n <= 0) return -1;
        done += n;
    }
    return done;
}

// Caller-owned storage replaces thread-local scratch. Mbed TLS writes at
// most capacity bytes; the returned count is authoritative, including NULs.
long long tls_recv_into(long long handle, unsigned char *data, long long capacity) {
    plum_tls *t = (plum_tls *)(intptr_t)handle;
    if (!t || !data || capacity <= 0 || (uint64_t)capacity > SIZE_MAX) return -1;
    int n;
    do { n = mbedtls_ssl_read(&t->ssl, data, (size_t)capacity); }
    while (n == MBEDTLS_ERR_SSL_WANT_READ || n == MBEDTLS_ERR_SSL_WANT_WRITE);
    if (n == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY || n == 0) return 0;
    return n < 0 ? -1 : n;
}

void tls_close(long long handle) {
    plum_tls *t = (plum_tls *)(intptr_t)handle;
    if (t == NULL) return;
    (void)mbedtls_ssl_close_notify(&t->ssl);
    mbedtls_x509_crt_free(&t->ca);
    mbedtls_ssl_config_free(&t->config);
    mbedtls_ssl_free(&t->ssl);
    mbedtls_net_free(&t->net);
    free(t);
}

// Crypto uses the same optional Mbed TLS archive as Http. The tls_ prefix
// selects it only when one of these functions survives dead code removal.
// Inputs borrow Bytes cells for the call. Output is a scoped NativeBuffer.
long long tls_secure_equal(const unsigned char *a, const unsigned char *b,
                           long long length) {
    return mbedtls_ct_memcmp(a, b, (size_t)length) == 0;
}

long long tls_sha512(const unsigned char *input, long long length,
                     unsigned char *out, long long capacity) {
    if (capacity != 64) return -1;
    return mbedtls_sha512(input, (size_t)length, out, 0);
}

long long tls_hmac_sha256(const unsigned char *key, long long key_len,
                          const unsigned char *message, long long message_len,
                          unsigned char *out, long long capacity) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!md || capacity != 32) return -1;
    return mbedtls_md_hmac(md, key, (size_t)key_len, message, (size_t)message_len, out);
}

long long tls_hkdf_sha256(const unsigned char *ikm, long long ikm_len,
                          const unsigned char *salt, long long salt_len,
                          const unsigned char *info, long long info_len,
                          unsigned char *out, long long capacity) {
    const mbedtls_md_info_t *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!md || capacity < 0 || capacity > 255 * 32) return -1;
    return mbedtls_hkdf(md, salt, (size_t)salt_len, ikm, (size_t)ikm_len,
                        info, (size_t)info_len, out, (size_t)capacity);
}

// RFC 8439 reserves block zero for Poly1305. At most 2^32 - 1 blocks
// of 64 plaintext bytes remain. The frame is nonce || ciphertext || tag.
#define PLUM_AEAD_MAX (UINT32_MAX * 64LL)
#define PLUM_NONCE 12
#define PLUM_TAG 16

long long tls_crypto_seal(long long token, const unsigned char *input, long long len,
                          const unsigned char *aad, long long aad_len,
                          unsigned char *out, long long capacity) {
    if (len < 0 || len > PLUM_AEAD_MAX || aad_len < 0 ||
        capacity != PLUM_NONCE + len + PLUM_TAG) return -1;
    const unsigned char *key = plum_crypto_key_borrow(token, out);
    if (!key) return -1;

    mbedtls_chachapoly_context ctx;
    mbedtls_chachapoly_init(&ctx);
    int rc = mbedtls_chachapoly_setkey(&ctx, key);
    if (rc == 0) {
        rc = mbedtls_chachapoly_encrypt_and_tag(&ctx, (size_t)len, out, aad,
                (size_t)aad_len, input, out + PLUM_NONCE, out + PLUM_NONCE + len);
    }
    mbedtls_chachapoly_free(&ctx);
    return rc;
}

long long tls_crypto_open(long long token, const unsigned char *frame, long long len,
                          const unsigned char *aad, long long aad_len,
                          unsigned char *out, long long capacity) {
    if (capacity < 0 || capacity > PLUM_AEAD_MAX || aad_len < 0 ||
        len != PLUM_NONCE + capacity + PLUM_TAG) return -1;
    const unsigned char *key = plum_crypto_key_borrow(token, NULL);
    if (!key) return -1;

    mbedtls_chachapoly_context ctx;
    mbedtls_chachapoly_init(&ctx);
    int rc = mbedtls_chachapoly_setkey(&ctx, key);
    if (rc == 0) {
        rc = mbedtls_chachapoly_auth_decrypt(&ctx, (size_t)capacity, frame, aad,
                (size_t)aad_len, frame + len - PLUM_TAG, frame + PLUM_NONCE, out);
    }
    mbedtls_chachapoly_free(&ctx);
    return rc;
}
