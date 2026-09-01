#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "app_init.h"
#include "aht20_sensor.h"
#include "env_wire_codec.h"
#include "sle_env_client.h"
#include "soc_osal.h"
#include "tcxo.h"
#include "trng.h"
#include "watchdog.h"

#define ENV_NODE_VERSION "0.2.2-aht20"
#define ENV_TASK_STACK_SIZE 0x2800
#define ENV_TASK_PRIORITY 24
#define ENV_POLL_INTERVAL_MS 100U
#define ENV_SAMPLE_INTERVAL_MS 2000ULL

static uint32_t make_boot_nonce(void)
{
    uint32_t nonce = 0U;
    if (uapi_drv_cipher_trng_get_random_bytes((uint8_t *)&nonce, sizeof(nonce)) == ERRCODE_SUCC &&
        nonce != 0U) {
        return nonce;
    }
    nonce = (uint32_t)uapi_tcxo_get_ms() ^ 0x454E5631U;
    return nonce == 0U ? 1U : nonce;
}

static void format_milli_signed(int32_t milli, char *output, size_t output_size)
{
    int64_t value = milli;
    bool negative = value < 0;
    uint64_t absolute = (uint64_t)(negative ? -value : value);
    (void)snprintf(output, output_size, "%s%llu.%03llu", negative ? "-" : "",
        (unsigned long long)(absolute / 1000U), (unsigned long long)(absolute % 1000U));
}

static void format_milli_unsigned(uint32_t milli, char *output, size_t output_size)
{
    (void)snprintf(output, output_size, "%u.%03u", milli / 1000U, milli % 1000U);
}

static const char *aht20_status_text(aht20_status_t status)
{
    switch (status) {
        case AHT20_OK: return "OK";
        case AHT20_ERROR_I2C_INIT: return "I2C_INIT";
        case AHT20_ERROR_I2C_WRITE: return "I2C_WRITE";
        case AHT20_ERROR_I2C_READ: return "I2C_READ";
        case AHT20_ERROR_BUSY: return "BUSY";
        case AHT20_ERROR_NOT_CALIBRATED: return "NOT_CALIBRATED";
        case AHT20_ERROR_CRC: return "CRC";
        case AHT20_ERROR_VALUE_OUT_OF_RANGE: return "OUT_OF_RANGE";
        case AHT20_ERROR_NULL_ARGUMENT: return "NULL_ARG";
        default: return "UNKNOWN";
    }
}

static int env_node_task(const char *argument)
{
    (void)argument;
    uapi_watchdog_disable();
    uint32_t boot_nonce = make_boot_nonce();
    uint64_t next_sequence = 1U;
    aht20_status_t init_status = aht20_sensor_init();
    bool sensor_ready = init_status == AHT20_OK;

    osal_printk("ENV_NODE_BOOT,v%s,wire=v1,boot=%08x,frame_bytes=%u,aht20_init=%s\r\n",
        ENV_NODE_VERSION, boot_nonce, ENV_WIRE_FRAME_SIZE, aht20_status_text(init_status));
    if (sensor_ready) {
        osal_printk("ENV_NODE_SENSOR_READY,type=AHT20,bus=I2C1,addr=0x%02x,scl=%u,sda=%u\r\n",
            (unsigned int)CONFIG_ENV_NODE_AHT20_I2C_ADDR,
            (unsigned int)CONFIG_ENV_NODE_AHT20_SCL_PIN, (unsigned int)CONFIG_ENV_NODE_AHT20_SDA_PIN);
    }

    if (sle_env_client_start() != 0) {
        osal_printk("ENV_NODE_WARNING,stage=sle_start\r\n");
    }

    uint64_t next_sample_ms = 0U;
    while (1) {
        uint64_t now_ms = uapi_tcxo_get_ms();
        sle_env_client_poll();

        if (now_ms >= next_sample_ms) {
            aht20_sample_t sensor_sample = {0};
            if (!sensor_ready) {
                init_status = aht20_sensor_init();
                sensor_ready = init_status == AHT20_OK;
                if (sensor_ready) {
                    osal_printk("ENV_NODE_SENSOR_READY,type=AHT20,bus=I2C1,addr=0x%02x,scl=%u,sda=%u\r\n",
                        (unsigned int)CONFIG_ENV_NODE_AHT20_I2C_ADDR,
                        (unsigned int)CONFIG_ENV_NODE_AHT20_SCL_PIN,
                        (unsigned int)CONFIG_ENV_NODE_AHT20_SDA_PIN);
                }
            }
            aht20_status_t sample_status = sensor_ready ?
                aht20_sensor_sample(&sensor_sample) : init_status;
            if (sample_status == AHT20_OK) {
                env_wire_sample_t wire_sample = {
                    .boot_nonce = boot_nonce,
                    .seq = next_sequence,
                    .uptime_ms = now_ms,
                    .temperature_milli_c = sensor_sample.temperature_milli_c,
                    .humidity_milli_pct = sensor_sample.humidity_milli_pct,
                };
                uint8_t frame[ENV_WIRE_FRAME_SIZE] = {0U};
                size_t frame_len = env_wire_encode(&wire_sample, frame);
                int send_result = frame_len == ENV_WIRE_FRAME_SIZE ?
                    sle_env_client_send(frame, frame_len) : -1;
                char temperature[24] = {0};
                char humidity[24] = {0};
                format_milli_signed(sensor_sample.temperature_milli_c, temperature, sizeof(temperature));
                format_milli_unsigned(sensor_sample.humidity_milli_pct, humidity, sizeof(humidity));
                osal_printk("ENV_NODE_SAMPLE,seq=%llu,status=OK,T=%sC,RH=%s%%,sle_ready=%u,send=%d\r\n",
                    (unsigned long long)next_sequence, temperature, humidity,
                    sle_env_client_is_ready() ? 1U : 0U, send_result);
            } else {
                osal_printk("ENV_NODE_SAMPLE,seq=%llu,status=ERROR,reason=%s\r\n",
                    (unsigned long long)next_sequence, aht20_status_text(sample_status));
            }
            next_sequence++;
            next_sample_ms = now_ms + ENV_SAMPLE_INTERVAL_MS;
        }
        osal_msleep(ENV_POLL_INTERVAL_MS);
    }
    return 0;
}

static void env_node_entry(void)
{
    osal_task *task = NULL;
    osal_kthread_lock();
    task = osal_kthread_create((osal_kthread_handler)env_node_task, 0, "EnvNode",
        ENV_TASK_STACK_SIZE);
    if (task != NULL) {
        osal_kthread_set_priority(task, ENV_TASK_PRIORITY);
        osal_kfree(task);
    }
    osal_kthread_unlock();
}

app_run(env_node_entry);
