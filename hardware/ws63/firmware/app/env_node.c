#include <stdint.h>
#include <stdio.h>

#include "app_init.h"
#include "sle_env_client.h"
#include "soc_osal.h"
#include "tcxo.h"
#include "trng.h"
#include "watchdog.h"

#define ENV_NODE_VERSION "0.2.0-placeholder"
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

static int env_node_task(const char *argument)
{
    (void)argument;
    uapi_watchdog_disable();
    uint32_t boot_nonce = make_boot_nonce();
    uint64_t next_sequence = 1U;

    osal_printk("ENV_NODE_BOOT,v%s,wire=v1,boot=%08x,sensor=UNIMPLEMENTED\r\n",
        ENV_NODE_VERSION, boot_nonce);

    if (sle_env_client_start() != 0) {
        osal_printk("ENV_NODE_WARNING,stage=sle_start\r\n");
    }

    uint64_t next_sample_ms = 0U;
    while (1) {
        uint64_t now_ms = uapi_tcxo_get_ms();
        sle_env_client_poll();

        if (now_ms >= next_sample_ms) {
            osal_printk("ENV_NODE_SAMPLE,seq=%llu,status=UNIMPLEMENTED,reason=SENSOR_FACTS_REQUIRED\r\n",
                (unsigned long long)next_sequence);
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
