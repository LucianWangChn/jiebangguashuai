#include "th_sensor.h"

#include "i2c.h"
#include "soc_osal.h"

#define AHT20_ADDRESS 0x38U
#define AHT20_BUS I2C_BUS_1
#define AHT20_BAUDRATE 400000U
#define AHT20_INIT_CMD 0xBEU
#define AHT20_TRIGGER_CMD 0xACU
#define AHT20_TRIGGER_ARG0 0x33U
#define AHT20_TRIGGER_ARG1 0x00U
#define AHT20_MEASURE_DELAY_MS 80U
#define AHT20_INIT_DELAY_MS 10U
#define AHT20_PAYLOAD_LEN 7U
#define AHT20_STATUS_BUSY 0x80U
#define AHT20_SCALE 1048576ULL

static int aht20_write(const uint8_t *bytes, uint32_t size)
{
    i2c_data_t data = {0};
    data.send_buf = (uint8_t *)bytes;
    data.send_len = size;
    return uapi_i2c_master_write(AHT20_BUS, AHT20_ADDRESS, &data) == ERRCODE_SUCC ? 0 : -1;
}

static int aht20_read(uint8_t *bytes, uint32_t size)
{
    i2c_data_t data = {0};
    data.receive_buf = bytes;
    data.receive_len = size;
    return uapi_i2c_master_read(AHT20_BUS, AHT20_ADDRESS, &data) == ERRCODE_SUCC ? 0 : -1;
}

static uint8_t aht20_crc8(const uint8_t *bytes, uint32_t size)
{
    uint8_t crc = 0xFFU;
    for (uint32_t i = 0; i < size; i++) {
        crc ^= bytes[i];
        for (uint8_t bit = 0; bit < 8U; bit++) {
            crc = (crc & 0x80U) ? (uint8_t)((crc << 1) ^ 0x31U) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

int th_sensor_init(void)
{
    if (uapi_i2c_master_init(AHT20_BUS, AHT20_BAUDRATE, 0) != ERRCODE_SUCC) {
        return -1;
    }
    osal_mdelay(AHT20_INIT_DELAY_MS);
    uint8_t init_cmd = AHT20_INIT_CMD;
    return aht20_write(&init_cmd, sizeof(init_cmd));
}

int th_sensor_read(int16_t *temperature_centi, int16_t *humidity_centi)
{
    uint8_t trigger[3] = {AHT20_TRIGGER_CMD, AHT20_TRIGGER_ARG0, AHT20_TRIGGER_ARG1};
    if (aht20_write(trigger, sizeof(trigger)) != 0) {
        return -1;
    }
    osal_mdelay(AHT20_MEASURE_DELAY_MS);

    uint8_t payload[AHT20_PAYLOAD_LEN] = {0};
    if (aht20_read(payload, sizeof(payload)) != 0) {
        return -1;
    }
    if ((payload[0] & AHT20_STATUS_BUSY) != 0U) {
        return -1;
    }
    if (aht20_crc8(payload, AHT20_PAYLOAD_LEN - 1U) != payload[AHT20_PAYLOAD_LEN - 1U]) {
        return -1;
    }

    uint32_t raw_humidity = ((uint32_t)payload[1] << 12) | ((uint32_t)payload[2] << 4) |
        ((uint32_t)payload[3] >> 4);
    uint32_t raw_temperature = (((uint32_t)payload[3] & 0x0FU) << 16) | ((uint32_t)payload[4] << 8) |
        (uint32_t)payload[5];

    int32_t humidity = (int32_t)((uint64_t)raw_humidity * 10000ULL / AHT20_SCALE);
    int32_t temperature = (int32_t)((uint64_t)raw_temperature * 20000ULL / AHT20_SCALE) - 5000;

    if (humidity < 0 || humidity > 10000 || temperature < -5000 || temperature > 15000) {
        return -1;
    }

    *humidity_centi = (int16_t)humidity;
    *temperature_centi = (int16_t)temperature;
    return 0;
}
