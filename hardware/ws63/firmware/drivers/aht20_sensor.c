#include "aht20_sensor.h"

#include "i2c.h"
#include "pinctrl.h"
#include "soc_osal.h"

#define AHT20_I2C_ADDR 0x38U
#define AHT20_STATUS_CMD 0x71U
#define AHT20_RESET_CMD 0xBAU
#define AHT20_INIT_CMD 0xBEU
#define AHT20_INIT_ARG0 0x08U
#define AHT20_INIT_ARG1 0x00U
#define AHT20_TRIGGER_CMD 0xACU
#define AHT20_TRIGGER_ARG0 0x33U
#define AHT20_TRIGGER_ARG1 0x00U
#define AHT20_POWER_ON_DELAY_MS 40U
#define AHT20_RESET_DELAY_MS 20U
#define AHT20_INIT_DELAY_MS 40U
#define AHT20_MEASURE_DELAY_MS 80U
#define AHT20_STATUS_BUSY_MASK 0x80U
#define AHT20_STATUS_CALIBRATED_MASK 0x08U
#define AHT20_RAW_DATA_LENGTH 7U
#define AHT20_CRC_DATA_LENGTH 6U
#define AHT20_SCALE_FACTOR 1048576U

static errcode_t aht20_write(const uint8_t *data, size_t length)
{
    uint8_t dummy_rx[1] = {0};
    i2c_data_t i2c_data = {0};
    i2c_data.send_buf = (uint8_t *)data;
    i2c_data.send_len = (uint32_t)length;
    i2c_data.receive_buf = dummy_rx;
    i2c_data.receive_len = 0U;
    return uapi_i2c_master_write(I2C_BUS_1, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &i2c_data);
}

static errcode_t aht20_read(uint8_t *data, size_t length)
{
    uint8_t dummy_tx[1] = {0};
    i2c_data_t i2c_data = {0};
    i2c_data.send_buf = dummy_tx;
    i2c_data.send_len = 0U;
    i2c_data.receive_buf = data;
    i2c_data.receive_len = (uint32_t)length;
    return uapi_i2c_master_read(I2C_BUS_1, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &i2c_data);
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

static errcode_t aht20_read_status(uint8_t *status)
{
    uint8_t command = AHT20_STATUS_CMD;
    i2c_data_t i2c_data = {0};
    i2c_data.send_buf = &command;
    i2c_data.send_len = 1U;
    i2c_data.receive_buf = status;
    i2c_data.receive_len = 1U;
    return uapi_i2c_master_writeread(I2C_BUS_1, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &i2c_data);
}

aht20_status_t aht20_sensor_init(void)
{
    errcode_t ret = uapi_pin_set_mode(CONFIG_ENV_NODE_AHT20_SCL_PIN,
        (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE);
    if (ret != ERRCODE_SUCC) {
        osal_printk("AHT20_I2C_ERROR,stage=scl_pin,code=0x%x\\r\\n", (unsigned int)ret);
        return AHT20_ERROR_I2C_INIT;
    }
    ret = uapi_pin_set_mode(CONFIG_ENV_NODE_AHT20_SDA_PIN, (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE);
    if (ret != ERRCODE_SUCC) {
        osal_printk("AHT20_I2C_ERROR,stage=sda_pin,code=0x%x\\r\\n", (unsigned int)ret);
        return AHT20_ERROR_I2C_INIT;
    }
    ret = uapi_i2c_master_init(I2C_BUS_1, CONFIG_ENV_NODE_AHT20_I2C_BAUDRATE, 0U);
    /* A sensor probe can fail after the controller is initialized. Retrying
       must reuse I2C1 instead of treating the SDK's ALREADY_INIT as fatal. */
    if (ret != ERRCODE_SUCC && ret != ERRCODE_I2C_ALREADY_INIT) {
        osal_printk("AHT20_I2C_ERROR,stage=master_init,code=0x%x\\r\\n", (unsigned int)ret);
        return AHT20_ERROR_I2C_INIT;
    }
    osal_mdelay(AHT20_POWER_ON_DELAY_MS);

    uint8_t status = 0U;
    ret = aht20_read_status(&status);
    if (ret != ERRCODE_SUCC) {
        osal_printk("AHT20_I2C_ERROR,stage=probe,code=0x%x\\r\\n", (unsigned int)ret);
        return AHT20_ERROR_I2C_READ;
    }
    if ((status & AHT20_STATUS_BUSY_MASK) != 0U ||
        (status & AHT20_STATUS_CALIBRATED_MASK) == 0U) {
        const uint8_t reset_cmd = AHT20_RESET_CMD;
        ret = aht20_write(&reset_cmd, 1U);
        if (ret != ERRCODE_SUCC) {
            osal_printk("AHT20_I2C_ERROR,stage=reset,code=0x%x\\r\\n", (unsigned int)ret);
            return AHT20_ERROR_I2C_WRITE;
        }
        osal_mdelay(AHT20_RESET_DELAY_MS);

        const uint8_t init_cmd[3] = {AHT20_INIT_CMD, AHT20_INIT_ARG0, AHT20_INIT_ARG1};
        ret = aht20_write(init_cmd, sizeof(init_cmd));
        if (ret != ERRCODE_SUCC) {
            osal_printk("AHT20_I2C_ERROR,stage=init,code=0x%x\\r\\n", (unsigned int)ret);
            return AHT20_ERROR_I2C_WRITE;
        }
        osal_mdelay(AHT20_INIT_DELAY_MS);

        ret = aht20_read_status(&status);
        if (ret != ERRCODE_SUCC) {
            osal_printk("AHT20_I2C_ERROR,stage=verify,code=0x%x\\r\\n", (unsigned int)ret);
            return AHT20_ERROR_I2C_READ;
        }
    }
    if ((status & AHT20_STATUS_CALIBRATED_MASK) == 0U) {
        osal_printk("AHT20_I2C_ERROR,stage=calibration,status=0x%x\\r\\n", (unsigned int)status);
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
    if (aht20_write(trigger_cmd, sizeof(trigger_cmd)) != ERRCODE_SUCC) {
        sample->status = AHT20_ERROR_I2C_WRITE;
        return AHT20_ERROR_I2C_WRITE;
    }
    osal_msleep(AHT20_MEASURE_DELAY_MS);

    uint8_t raw[AHT20_RAW_DATA_LENGTH] = {0};
    if (aht20_read(raw, AHT20_RAW_DATA_LENGTH) != ERRCODE_SUCC) {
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

    uint32_t humidity_raw = ((uint32_t)raw[1] << 12U) | ((uint32_t)raw[2] << 4U) |
        ((uint32_t)raw[3] >> 4U);
    uint32_t temperature_raw = (((uint32_t)raw[3] & 0x0FU) << 16U) |
        ((uint32_t)raw[4] << 8U) | raw[5];
    sample->humidity_milli_pct = (uint32_t)(((uint64_t)humidity_raw * 100000ULL) / 1048576ULL);
    sample->temperature_milli_c = (int32_t)(((uint64_t)temperature_raw * 200000ULL) / 1048576ULL) -
        50000;

    if (sample->temperature_milli_c < -40000 || sample->temperature_milli_c > 125000 ||
        sample->humidity_milli_pct > 100000U) {
        sample->status = AHT20_ERROR_VALUE_OUT_OF_RANGE;
        return AHT20_ERROR_VALUE_OUT_OF_RANGE;
    }

    sample->status = AHT20_OK;
    return AHT20_OK;
}
