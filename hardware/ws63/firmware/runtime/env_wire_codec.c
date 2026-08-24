#include "env_wire_codec.h"

#define ENV_WIRE_MAGIC_0 0x45U
#define ENV_WIRE_MAGIC_1 0x4EU
#define ENV_WIRE_VERSION 0x01U
#define ENV_WIRE_PAYLOAD_SIZE 32U

static void write_u32_le(uint8_t *output, uint32_t value)
{
    output[0] = (uint8_t)value;
    output[1] = (uint8_t)(value >> 8U);
    output[2] = (uint8_t)(value >> 16U);
    output[3] = (uint8_t)(value >> 24U);
}

static void write_u64_le(uint8_t *output, uint64_t value)
{
    for (uint32_t i = 0; i < 8U; i++) {
        output[i] = (uint8_t)(value >> (i * 8U));
    }
}

static uint32_t read_u32_le(const uint8_t *input)
{
    return (uint32_t)input[0] | ((uint32_t)input[1] << 8U) |
        ((uint32_t)input[2] << 16U) | ((uint32_t)input[3] << 24U);
}

static uint64_t read_u64_le(const uint8_t *input)
{
    uint64_t value = 0;
    for (uint32_t i = 0; i < 8U; i++) {
        value |= (uint64_t)input[i] << (i * 8U);
    }
    return value;
}

static int values_are_valid(const env_wire_sample_t *sample)
{
    return sample->temperature_milli_c >= -40000 && sample->temperature_milli_c <= 125000 &&
        sample->humidity_milli_pct <= 100000U;
}

uint32_t env_wire_crc32(const uint8_t *data, size_t length)
{
    uint32_t crc = 0xFFFFFFFFU;
    if (data == NULL) {
        return 0U;
    }
    for (size_t i = 0; i < length; i++) {
        crc ^= data[i];
        for (uint32_t bit = 0; bit < 8U; bit++) {
            uint32_t mask = (uint32_t)(-(int32_t)(crc & 1U));
            crc = (crc >> 1U) ^ (0xEDB88320U & mask);
        }
    }
    return ~crc;
}

size_t env_wire_encode(const env_wire_sample_t *sample, uint8_t output[ENV_WIRE_FRAME_SIZE])
{
    if (sample == NULL || output == NULL || !values_are_valid(sample)) {
        return 0U;
    }
    output[0] = ENV_WIRE_MAGIC_0;
    output[1] = ENV_WIRE_MAGIC_1;
    output[2] = ENV_WIRE_VERSION;
    output[3] = 0U;
    write_u32_le(&output[4], sample->boot_nonce);
    write_u64_le(&output[8], sample->seq);
    write_u64_le(&output[16], sample->uptime_ms);
    write_u32_le(&output[24], (uint32_t)sample->temperature_milli_c);
    write_u32_le(&output[28], sample->humidity_milli_pct);
    write_u32_le(&output[32], env_wire_crc32(output, ENV_WIRE_PAYLOAD_SIZE));
    return ENV_WIRE_FRAME_SIZE;
}

env_wire_status_t env_wire_decode(const uint8_t *frame, size_t length, env_wire_sample_t *sample)
{
    if (frame == NULL || sample == NULL) {
        return ENV_WIRE_INVALID_ARGUMENT;
    }
    if (length != ENV_WIRE_FRAME_SIZE) {
        return ENV_WIRE_INVALID_LENGTH;
    }
    if (frame[0] != ENV_WIRE_MAGIC_0 || frame[1] != ENV_WIRE_MAGIC_1) {
        return ENV_WIRE_INVALID_MAGIC;
    }
    if (frame[2] != ENV_WIRE_VERSION || frame[3] != 0U) {
        return ENV_WIRE_UNSUPPORTED_VERSION;
    }
    if (read_u32_le(&frame[32]) != env_wire_crc32(frame, ENV_WIRE_PAYLOAD_SIZE)) {
        return ENV_WIRE_CRC_MISMATCH;
    }
    sample->boot_nonce = read_u32_le(&frame[4]);
    sample->seq = read_u64_le(&frame[8]);
    sample->uptime_ms = read_u64_le(&frame[16]);
    sample->temperature_milli_c = (int32_t)read_u32_le(&frame[24]);
    sample->humidity_milli_pct = read_u32_le(&frame[28]);
    return values_are_valid(sample) ? ENV_WIRE_OK : ENV_WIRE_VALUE_OUT_OF_RANGE;
}
