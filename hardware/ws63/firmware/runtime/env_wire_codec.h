#ifndef JBG_ENV_WIRE_CODEC_H
#define JBG_ENV_WIRE_CODEC_H

#include <stddef.h>
#include <stdint.h>

#define ENV_WIRE_FRAME_SIZE 36U

typedef struct {
    uint32_t boot_nonce;
    uint64_t seq;
    uint64_t uptime_ms;
    int32_t temperature_milli_c;
    uint32_t humidity_milli_pct;
} env_wire_sample_t;

typedef enum {
    ENV_WIRE_OK = 0,
    ENV_WIRE_INVALID_ARGUMENT = -1,
    ENV_WIRE_INVALID_LENGTH = -2,
    ENV_WIRE_INVALID_MAGIC = -3,
    ENV_WIRE_UNSUPPORTED_VERSION = -4,
    ENV_WIRE_CRC_MISMATCH = -5,
    ENV_WIRE_VALUE_OUT_OF_RANGE = -6,
} env_wire_status_t;

size_t env_wire_encode(const env_wire_sample_t *sample, uint8_t output[ENV_WIRE_FRAME_SIZE]);
env_wire_status_t env_wire_decode(const uint8_t *frame, size_t length, env_wire_sample_t *sample);
uint32_t env_wire_crc32(const uint8_t *data, size_t length);

#endif
