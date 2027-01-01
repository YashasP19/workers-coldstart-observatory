#include <stddef.h>
#include <stdint.h>
#include <openssl/rand.h>

/* Returns 0 on success. RAND_bytes is what forces AWS-LC to seed its DRBG. */
int32_t cs_random(uint8_t *out, size_t n) {
    return RAND_bytes(out, n) == 1 ? 0 : -1;
}
