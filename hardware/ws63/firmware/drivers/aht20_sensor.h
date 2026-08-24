#ifndef JBG_AHT20_SENSOR_H
#define JBG_AHT20_SENSOR_H

#include <stddef.h>
#include <stdint.h>

typedef enum {
    AHT20_OK = 0,
    AHT20_ERROR_I2C_INIT = -1,
    AHT20_ERROR_I2C_WRITE = -2,
    AHT20_ERROR_I2C_READ = -3,
    AHT20_ERROR_BUSY = -4,
    AHT20_ERROR_NOT_CALIBRATED = -5,
    AHT20_ERROR_CRC = -6,
    AHT20_ERROR_VALUE_OUT_OF_RANGE = -7,
    AHT20_ERROR_NULL_ARGUMENT = -8,
} aht20_status_t;

typedef struct {
    aht20_status_t status;
    int32_t temperature_milli_c;
    uint32_t humidity_milli_pct;
} aht20_sample_t;

aht20_status_t aht20_sensor_init(void);
aht20_status_t aht20_sensor_sample(aht20_sample_t *sample);
uint8_t aht20_crc8(const uint8_t *data, size_t length);

#endif
