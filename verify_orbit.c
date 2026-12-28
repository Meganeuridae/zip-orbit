/* Independent verifier for zip_orbit.py or compact_orbit.py.
 * Build with cc -O3 -std=c99 verify_orbit.c -lz -o verify-orbit
 * Example invocation    ./verify-orbit start.zip 1000003
 * Checks the period, every CRC, and the first exact return using three
 * fixed-size buffers. Uses zlib directly. Does not generate expected ZIPs.
 * The original layout gets an extra check of the counter and reset bits.
 */
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

static uint64_t position = 0;
static void require(int condition, const char *message) {
    if (!condition) {
        fprintf(stderr, "State %" PRIu64 " failed (%s)\n", position, message);
        exit(EXIT_FAILURE);
    }
}
static uint32_t le32(const unsigned char *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int bit(unsigned char v) {
    require(v == 0x21 || v == 0x47, "unrecognized bit");
    return v == 0x47;
}
int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "Usage  %s STATE_ZERO.zip PERIOD\n", argv[0]);
        return EXIT_FAILURE;
    }
    char *end;
    errno = 0;
    uint64_t n = strtoull(argv[2], &end, 10);
    require(!errno && *end == 0 && argv[2][0] >= '0' && argv[2][0] <= '9' &&
            n > 0 && n <= (UINT64_C(1) << 63),
            "choose a positive decimal period through 2^63");
    unsigned int k = 1;
    while ((UINT64_C(1) << k) < n) ++k;
    FILE *in = fopen(argv[1], "rb");
    require(in != NULL, "cannot open input");
    unsigned char header[40];
    require(fread(header, 1, sizeof header, in) == sizeof header, "short input");
    unsigned int start = 36u + (le32(header+26) >> 16);
    unsigned int size = le32(header+22);
    int original = start == 4096;
    /* All supported classic examples and all compact examples through 2^63
     * fit in this bound. Do not allocate an arbitrary size from an input. */
    require(start >= 40 && size > start+74 && size <= 5120+63*3072, "lengths");
    if (original) require(size == 5120+k*3072, "original layout size");
    unsigned int payload = size - start - 74;
    rewind(in);
    unsigned char *base = malloc(size), *a = malloc(size+1), *b = malloc(size+1);
    require(base && a && b, "memory allocation");
    require(fread(base, 1, size, in) == size && fgetc(in) == EOF && !ferror(in),
            "input length");
    fclose(in);
    memcpy(a, base, size);
    z_stream s = {0};
    require(inflateInit2(&s, -15) == Z_OK, "zlib initialization");
    for (position = 0; position < n; ++position) {
        require((memcmp(a, base, size) == 0) == (position == 0), "early return");
        require(!memcmp(a, base, 40) && !memcmp(a+size-74, base+size-74, 74),
                "fixed metadata has changed");
        require(le32(a) == 0x04034b50 && le32(a+6) == 0x80000 &&
                le32(a+18) == payload && le32(a+22) == size &&
                le32(a+26) == (6u | ((start-36u) << 16)) &&
                !memcmp(a+30, "go.zip", 6), "local header");
        require(le32(a+size-74) == 0x02014b50 && le32(a+size-22) == 0x06054b50 &&
                le32(a+size-6) == start+payload &&
                le32(a+size-74+20) == payload && le32(a+size-74+24) == size &&
                !memcmp(a+size-74+46, "go.zip", 6), "directory");
        if (original) {
            uint64_t value = 0, threshold = 0;
            for (unsigned int i = 0; i < k; ++i) {
                const unsigned char *p = a + 4096 + i*3072;
                value |= (uint64_t)bit(p[2983]) << i;
                threshold |= (uint64_t)bit(p[2778]) << i;
                require(bit(p[2639]) == (position != n-1-i), "reset signal");
            }
            require(value == position, "unexpected counter");
            require(threshold == (n == 1 ? 0 : n-k-1), "comparison value");
        }
        require(inflateReset(&s) == Z_OK, "resetting zlib");
        s.next_in = a+start;
        s.avail_in = payload;
        s.next_out = b;
        s.avail_out = size+1;
        require(inflate(&s, Z_FINISH) == Z_STREAM_END, "raw DEFLATE");
        require(s.total_out == size && s.total_in == payload, "stream length");
        uint32_t crc = crc32(0, b, size);
        require(crc == le32(a+14) && crc == le32(a+size-74+16), "ZIP CRC-32");
        unsigned char *temp = a;
        a = b;
        b = temp;
        if ((position+1) % 100000 == 0) {
            printf("%" PRIu64 " extractions checked\n", position+1);
            fflush(stdout);
        }
    }
    require(!memcmp(a, base, size), "final file differs from initial file");
    require(inflateEnd(&s) == Z_OK, "zlib cleanup");
    printf("PASS   %" PRIu64 " distinct states, %u bytes each. "
           "All CRCs and exact return verified.\n", n, size);
    free(a);
    free(b);
    free(base);
    return 0;
}
