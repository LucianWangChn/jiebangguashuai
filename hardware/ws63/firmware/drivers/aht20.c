#include "aht20.h"

#include <string.h>

#include "i2c.h"
#include "pinctrl.h"
#include "soc_osal.h"

#define AHT20_BUS I2C_BUS_1
#define AHT20_STATUS_CMD 0x71U
#define AHT20_RESET_CMD 0xBAU
#define AHT20_INIT_CMD 0xBEU
#define AHT20_MEASURE_CMD 0xACU
#define AHT20_STATUS_BUSY_BIT 0x80U
#define AHT20_STATUS_CALIBRATED_BIT 0x08U
#define AHT20_DATA_LEN 7U
#define AHT20_POWER_ON_DELAY_MS 40U
#define AHT20_RESET_DELAY_MS 20U
#define AHT20_INIT_DELAY_MS 40U
#define AHT20_MEASURE_DELAY_MS 80U

int32_t aht20_temperature_milli_c(uint32_t raw_temperature)
{
    int64_t value = ((int64_t)raw_temperature * 200000) >> 20;
    return (int32_t)(value - 50000);
}

int32_t aht20_humidity_milli_pct(uint32_t raw_humidity)
{
    int64_t value = ((int64_t)raw_humidity * 100000) >> 20;
    return (int32_t)value;
}

static errcode_t aht20_write(const uint8_t *buffer, uint32_t length)
{
    uint8_t dummy_receive[1] = {0};
    i2c_data_t data = {0};
    data.send_buf = (uint8_t *)buffer;
    data.send_len = length;
    data.receive_buf = dummy_receive;
    data.receive_len = 0U;
    return uapi_i2c_master_write(AHT20_BUS, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &data);
}

static errcode_t aht20_read_bytes(uint8_t *buffer, uint32_t length)
{
    uint8_t dummy_send[1] = {0};
    i2c_data_t data = {0};
    data.send_buf = dummy_send;
    data.send_len = 0U;
    data.receive_buf = buffer;
    data.receive_len = length;
    return uapi_i2c_master_read(AHT20_BUS, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &data);
}

static errcode_t aht20_read_status(uint8_t *status)
{
    uint8_t command = AHT20_STATUS_CMD;
    i2c_data_t data = {0};
    data.send_buf = &command;
    data.send_len = 1U;
    data.receive_buf = status;
    data.receive_len = 1U;
    return uapi_i2c_master_writeread(AHT20_BUS, (uint16_t)CONFIG_ENV_NODE_AHT20_I2C_ADDR, &data);
}

int aht20_init(void)
{
    (void)uapi_pin_set_mode((pin_t)CONFIG_ENV_NODE_AHT20_SCL_PIN, (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE);
    (void)uapi_pin_set_mode((pin_t)CONFIG_ENV_NODE_AHT20_SDA_PIN, (pin_mode_t)CONFIG_ENV_NODE_AHT20_PIN_MODE);
    errcode_t result = uapi_i2c_master_init(AHT20_BUS, CONFIG_ENV_NODE_AHT20_I2C_BAUDRATE, 0U);
    if (result != ERRCODE_SUCC) {
        return -1;
    }
    osal_mdelay(AHT20_POWER_ON_DELAY_MS);
    uint8_t status = 0U;
    result = aht20_read_status(&status);
    if (result != ERRCODE_SUCC) {
        return -1;
    }
    if ((status & AHT20_STATUS_BUSY_BIT) != 0U || (status & AHT20_STATUS_CALIBRATED_BIT) == 0U) {
        const uint8_t reset_command = AHT20_RESET_CMD;
        const uint8_t init_command[3] = {AHT20_INIT_CMD, 0x08U, 0x00U};
        if (aht20_write(&reset_command, 1U) != ERRCODE_SUCC) {
            return -1;
        }
        osal_mdelay(AHT20_RESET_DELAY_MS);
        if (aht20_write(init_command, sizeof(init_command)) != ERRCODE_SUCC) {
            return -1;
        }
        osal_mdelay(AHT20_INIT_DELAY_MS);
    }
    result = aht20_read_status(&status);
    return result == ERRCODE_SUCC && (status & AHT20_STATUS_CALIBRATED_BIT) != 0U ? 0 : -1;
}

int aht20_read(aht20_reading_t *out)
{
    if (out == NULL) {
        return -1;
    }
    const uint8_t command[3] = {AHT20_MEASURE_CMD, 0x33U, 0x00U};
    if (aht20_write(command, sizeof(command)) != ERRCODE_SUCC) {
        return -1;
    }
    osal_mdelay(AHT20_MEASURE_DELAY_MS);
    uint8_t data[AHT20_DATA_LEN];
    (void)memset(data, 0, sizeof(data));
    if (aht20_read_bytes(data, sizeof(data)) != ERRCODE_SUCC) {
        return -1;
    }
    if ((data[0] & AHT20_STATUS_BUSY_BIT) != 0U) {
        return -1;
    }
    uint32_t raw_humidity = ((uint32_t)data[1] << 12U) | ((uint32_t)data[2] << 4U) | (data[3] >> 4U);
    uint32_t raw_temperature = ((uint32_t)(data[3] & 0x0FU) << 16U) |
        ((uint32_t)data[4] << 8U) | data[5];
    int32_t humidity = aht20_humidity_milli_pct(raw_humidity);
    out->temperature_milli_c = aht20_temperature_milli_c(raw_temperature);
    out->humidity_milli_pct = humidity < 0 ? 0U : (uint32_t)humidity;
    return 0;
}
