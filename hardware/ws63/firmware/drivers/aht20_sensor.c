#include "aht20_sensor.h"

#include "i2c.h"
#include "pinctrl.h"
#include "soc_osal.h"

#define AHT20_I2C_ADDR 0x38U
#define AHT20_INIT_CMD 0xBEU
#define AHT20_INIT_ARG0 0x08U
#define AHT20_INIT_ARG1 0x00U
#define AHT20_TRIGGER_CMD 0xACU
#define AHT20_TRIGGER_ARG0 0x33U
#define AHT20_TRIGGER_ARG1 0x00U
#define AHT20_INIT_DELAY_MS 10U
#define AHT20_MEASURE_DELAY_MS 80U
#define AHT20_STATUS_BUSY_MASK 0x80U
#define AHT20_STATUS_CALIBRATED_MASK 0x08U
#define AHT20_RAW_DATA_LENGTH 7U
#define AHT20_CRC_DATA_LENGTH 6U
#define AHT20_SCALE_FACTOR 1048576U

static int aht20_write(const uint8_t *data, size_t length)
{
    i2c_data_t i2c_data = {0};
    i2c_data.send_buf = (uint8_t *)data;
    i2c_data.send_len = (uint32_t)length;
    return uapi_i2c_master_write(I2C_BUS_1, AHT20_I2C_ADDR, &i2c_data) == ERRCODE_SUCC ? 0 : -1;
}

static int aht20_read(uint8_t *data, size_t length)
{
    i2c_data_t i2c_data = {0};
    i2c_data.receive_buf = data;
    i2c_data.receive_len = (uint32_t)length;
    return uapi_i2c_master_read(I2C_BUS_1, AHT20_I2C_ADDR, &i2c_data) == ERRCODE_SUCC ? 0 : -1;
}

uint8_t aht20_crc8(const uint8_t *data, size_t length)
{
    uint8_t crc = 0xFFU;
    if (data == NULL) {
        return 0U;
    }
    for (size_t i = 0; i < length; i++) {
        crc ^= data[i];
        for (uint8_t bit = 0; bit < 8U; bit++) {
            crc = (crc & 0x80U) ? (uint8_t)((crc << 1U) ^ 0x31U) : (uint8_t)(crc << 1U);
        }
    }
    return crc;
}

aht20_status_t aht20_sensor_init(void)
{
    if (uapi_pin_set_mode(CONFIG_ENV_NODE_AHT20_SCL_PIN, (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE) !=
        ERRCODE_SUCC ||
        uapi_pin_set_mode(CONFIG_ENV_NODE_AHT20_SDA_PIN, (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE) !=
        ERRCODE_SUCC ||
        uapi_i2c_master_init(I2C_BUS_1, CONFIG_ENV_NODE_AHT20_I2C_BAUDRATE, 0) != ERRCODE_SUCC) {
        return AHT20_ERROR_I2C_INIT;
    }
    osal_mdelay(AHT20_INIT_DELAY_MS);

    uint8_t init_cmd[3] = {AHT20_INIT_CMD, AHT20_INIT_ARG0, AHT20_INIT_ARG1};
    if (aht20_write(init_cmd, sizeof(init_cmd)) != 0) {
        return AHT20_ERROR_I2C_WRITE;
    }
    osal_mdelay(AHT20_INIT_DELAY_MS);

    uint8_t status = 0;
    if (aht20_read(&status, 1) != 0) {
        return AHT20_ERROR_I2C_READ;
    }
    if ((status & AHT20_STATUS_CALIBRATED_MASK) == 0U) {
        return AHT20_ERROR_NOT_CALIBRATED;
    }
    return AHT20_OK;
}

aht20_status_t aht20_sensor_sample(aht20_sample_t *sample)
{
    if (sample == NULL) {
        return AHT20_ERROR_NULL_ARGUMENT;
    }

    sample->status = AHT20_ERROR_I2C_WRITE;
    sample->temperature_milli_c = 0;
    sample->humidity_milli_pct = 0;

    uint8_t trigger_cmd[3] = {AHT20_TRIGGER_CMD, AHT20_TRIGGER_ARG0, AHT20_TRIGGER_ARG1};
    if (aht20_write(trigger_cmd, sizeof(trigger_cmd)) != 0) {
        sample->status = AHT20_ERROR_I2C_WRITE;
        return AHT20_ERROR_I2C_WRITE;
    }
    osal_mdelay(AHT20_MEASURE_DELAY_MS);

    uint8_t raw[AHT20_RAW_DATA_LENGTH] = {0};
    if (aht20_read(raw, AHT20_RAW_DATA_LENGTH) != 0) {
        sample->status = AHT20_ERROR_I2C_READ;
        return AHT20_ERROR_I2C_READ;
    }

    if ((raw[0] & AHT20_STATUS_BUSY_MASK) != 0U) {
        sample->status = AHT20_ERROR_BUSY;
        return AHT20_ERROR_BUSY;
    }

    if (aht20_crc8(raw, AHT20_CRC_DATA_LENGTH) != raw[AHT20_CRC_DATA_LENGTH]) {
        sample->status = AHT20_ERROR_CRC;
        return AHT20_ERROR_CRC;
    }

    uint32_t humidity_raw = ((uint32_t)raw[1] << 12U) | ((uint32_t)raw[2] << 4U) | ((uint32_t)raw[3] >> 4U);
    uint32_t temperature_raw = (((uint32_t)raw[3] & 0x0FU) << 16U) | ((uint32_t)raw[4] << 8U) | (uint32_t)raw[5];

    sample->humidity_milli_pct = (uint32_t)(((uint64_t)humidity_raw * 100000ULL) / AHT20_SCALE_FACTOR);
    sample->temperature_milli_c = (int32_t)(((uint64_t)temperature_raw * 200000ULL) / AHT20_SCALE_FACTOR) - 50000;

    if (sample->temperature_milli_c < -40000 || sample->temperature_milli_c > 125000 ||
        sample->humidity_milli_pct > 100000U) {
        sample->status = AHT20_ERROR_VALUE_OUT_OF_RANGE;
        return AHT20_ERROR_VALUE_OUT_OF_RANGE;
    }

    sample->status = AHT20_OK;
    return AHT20_OK;
}
