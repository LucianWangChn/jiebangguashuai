#include <stdbool.h>
#include <stdint.h>

#include "aht20.h"
#include "app_init.h"
#include "env_wire_codec.h"
#include "sle_env_client.h"
#include "soc_osal.h"
#include "tcxo.h"
#include "trng.h"
#include "watchdog.h"

#define ENV_NODE_VERSION "0.1.0-draft"
#define ENV_TASK_STACK_SIZE 0x2800
#define ENV_TASK_PRIORITY 24
#define ENV_POLL_INTERVAL_MS 100U
#define ENV_SAMPLE_INTERVAL_MS 5000ULL
#define ENV_INIT_BACKOFF_MIN_MS 1000U
#define ENV_INIT_BACKOFF_MAX_MS 60000U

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

static int env_node_task(const char *argument)
{
    (void)argument;
    uapi_watchdog_disable();
    uint32_t boot_nonce = make_boot_nonce();
    uint64_t next_sequence = 1U;
    osal_printk("ENV_NODE_BOOT,v%s,wire=v1,boot=%08x,frame_bytes=%u\r\n",
        ENV_NODE_VERSION, boot_nonce, ENV_WIRE_FRAME_SIZE);
    if (sle_env_client_start() != 0) {
        osal_printk("ENV_NODE_WARNING,stage=sle_start\r\n");
    }

    bool sensor_ready = false;
    uint32_t init_backoff_ms = ENV_INIT_BACKOFF_MIN_MS;
    uint64_t next_init_ms = 0U;
    uint64_t next_sample_ms = 0U;
    while (1) {
        uint64_t now_ms = uapi_tcxo_get_ms();
        sle_env_client_poll();
        if (!sensor_ready && now_ms >= next_init_ms) {
            if (aht20_init() == 0) {
                sensor_ready = true;
                init_backoff_ms = ENV_INIT_BACKOFF_MIN_MS;
                next_sample_ms = now_ms;
                osal_printk("ENV_NODE_SENSOR_READY,type=AHT20\r\n");
            } else {
                osal_printk("ENV_NODE_SENSOR_RETRY,backoff_ms=%u\r\n", init_backoff_ms);
                next_init_ms = now_ms + init_backoff_ms;
                init_backoff_ms = init_backoff_ms >= ENV_INIT_BACKOFF_MAX_MS / 2U ?
                    ENV_INIT_BACKOFF_MAX_MS : init_backoff_ms * 2U;
            }
        }
        if (sensor_ready && now_ms >= next_sample_ms) {
            aht20_reading_t reading = {0};
            if (aht20_read(&reading) != 0) {
                sensor_ready = false;
                next_init_ms = now_ms + ENV_INIT_BACKOFF_MIN_MS;
                osal_printk("ENV_NODE_SENSOR_LOST\r\n");
            } else if (sle_env_client_is_ready()) {
                env_wire_sample_t sample = {
                    .boot_nonce = boot_nonce,
                    .seq = next_sequence++,
                    .uptime_ms = now_ms,
                    .temperature_milli_c = reading.temperature_milli_c,
                    .humidity_milli_pct = reading.humidity_milli_pct,
                };
                uint8_t frame[ENV_WIRE_FRAME_SIZE] = {0};
                if (env_wire_encode(&sample, frame) == ENV_WIRE_FRAME_SIZE) {
                    int result = sle_env_client_send(frame, sizeof(frame));
                    osal_printk("ENV_NODE_SAMPLE,temp_mc=%d,humidity_mpc=%u,seq=%llu,send=%d\r\n",
                        sample.temperature_milli_c, sample.humidity_milli_pct,
                        (unsigned long long)sample.seq, result);
                }
            } else {
                osal_printk("ENV_NODE_SAMPLE_WAITING_FOR_SLE,temp_mc=%d,humidity_mpc=%u\r\n",
                    reading.temperature_milli_c, reading.humidity_milli_pct);
            }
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
