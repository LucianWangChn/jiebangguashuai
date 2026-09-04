#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "app_init.h"
#include "board_io.h"
#include "device_codec.h"
#include "device_runtime.h"
#include "env_wire_codec.h"
#include "generated_runtime_config.h"
#include "iotda_mqtt.h"
#include "oled_display.h"
#include "sle_gateway_server.h"
#include "soc_osal.h"
#include "tcxo.h"
#include "trng.h"
#include "watchdog.h"

#define SMART_ROOM_VERSION "0.2.2"
#define LOCAL_TASK_STACK_SIZE 0x4000
#define LOCAL_TASK_PRIORITY 24
#define POLL_INTERVAL_MS 50U
#define STATE_REPORT_INTERVAL_MS 5000ULL
#define OLED_REFRESH_INTERVAL_MS 500ULL
#define CONTRACT_JSON_SIZE 768U
#define ENV_CONTRACT_JSON_SIZE 512U

typedef struct {
    bool accepted;
    bool candidate;
    uint8_t candidate_count;
} debounced_bool_t;

static bool update_debounced(debounced_bool_t *input, bool sample)
{
    if (sample != input->candidate) {
        input->candidate = sample;
        input->candidate_count = 1;
        return false;
    }
    if (input->candidate_count < CONFIG_SMART_ROOM_DEBOUNCE_SAMPLES) {
        input->candidate_count++;
    }
    if (input->candidate_count >= CONFIG_SMART_ROOM_DEBOUNCE_SAMPLES && input->accepted != sample) {
        input->accepted = sample;
        return true;
    }
    return false;
}

static void make_boot_id(char output[DEVICE_BOOT_ID_MAX])
{
    uint8_t random[8] = {0};
    if (uapi_drv_cipher_trng_get_random_bytes(random, sizeof(random)) == ERRCODE_SUCC) {
        (void)snprintf(output, DEVICE_BOOT_ID_MAX,
            "boot-%02x%02x%02x%02x%02x%02x%02x%02x",
            random[0], random[1], random[2], random[3], random[4], random[5], random[6], random[7]);
        return;
    }
    uint64_t fallback = ((uint64_t)(uint32_t)time(NULL) << 32U) ^ uapi_tcxo_get_ms() ^
        (uint64_t)JBG_BUILD_UTC_EPOCH;
    (void)snprintf(output, DEVICE_BOOT_ID_MAX, "boot-%016llx", (unsigned long long)fallback);
    osal_printk("SMART_ROOM_WARNING,boot_id_source=fallback\r\n");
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

static void queue_env_state(const env_wire_sample_t *sample)
{
    char json[ENV_CONTRACT_JSON_SIZE] = {0};
    char boot_id[24] = {0};
    char temperature[24] = {0};
    char humidity[24] = {0};
    (void)snprintf(boot_id, sizeof(boot_id), "boot-%08x", sample->boot_nonce);
    format_milli_signed(sample->temperature_milli_c, temperature, sizeof(temperature));
    format_milli_unsigned(sample->humidity_milli_pct, humidity, sizeof(humidity));
    int length = snprintf(json, sizeof(json),
        "{\"schema_version\":\"0.2-env-draft1\",\"type\":\"state\","
        "\"device_id\":\"%s\",\"boot_id\":\"%s\",\"seq\":%llu,\"uptime_ms\":%llu,"
        "\"sensors\":{\"temperature\":%s,\"humidity\":%s}}",
        CONFIG_ROOM_NODE_ENV_LOGICAL_ID, boot_id, (unsigned long long)sample->seq,
        (unsigned long long)sample->uptime_ms, temperature, humidity);
    if (length <= 0 || (size_t)length >= sizeof(json)) {
        osal_printk("ROOM_ENV_CODEC_ERROR,stage=json\r\n");
        return;
    }
    osal_printk("ENV_DEVICE_JSON,%s\r\n", json);
    if (iotda_mqtt_enqueue_bridged_state(json, boot_id, sample->seq) != 0) {
        osal_printk("ROOM_ENV_QUEUE_DROPPED,seq=%llu\r\n", (unsigned long long)sample->seq);
    }
}

static void queue_state(device_runtime_t *runtime, uint64_t now_ms)
{
    char json[CONTRACT_JSON_SIZE] = {0};
    device_message_header_t header = {0};
    if (device_codec_encode_state(runtime, now_ms, json, sizeof(json), &header) != 0) {
        osal_printk("SMART_ROOM_CODEC_ERROR,type=state\r\n");
        return;
    }
    osal_printk("DEVICE_JSON,%s\r\n", json);
    osal_printk("SMART_ROOM_STATE,motion=%u,bright=%u,light=%s,mode=%s,seq=%llu\r\n",
        runtime->state.motion_detected ? 1U : 0U, runtime->state.is_bright ? 1U : 0U,
        device_power_text(runtime->state.light_power), device_mode_text(runtime->state.control_mode),
        (unsigned long long)header.seq);
    (void)iotda_mqtt_enqueue_state(json, runtime->boot_id, header.seq, runtime->state.motion_detected,
        runtime->state.light_power);
}

static void queue_event(device_runtime_t *runtime, const device_transition_t *transition,
    device_event_kind_t event_kind, uint64_t now_ms)
{
    char json[CONTRACT_JSON_SIZE] = {0};
    device_message_header_t header = {0};
    if (device_codec_encode_event(runtime, transition, event_kind, now_ms, json, sizeof(json), &header) != 0) {
        osal_printk("SMART_ROOM_CODEC_ERROR,type=event\r\n");
        return;
    }
    osal_printk("DEVICE_JSON,%s\r\n", json);
    (void)iotda_mqtt_enqueue_event(json, runtime->boot_id, header.seq);
}

static void queue_transition(device_runtime_t *runtime, const device_transition_t *transition, uint64_t now_ms)
{
    if (transition->motion_changed) {
        queue_event(runtime, transition, DEVICE_EVENT_MOTION_CHANGED, now_ms);
    }
    if (transition->brightness_changed) {
        queue_event(runtime, transition, DEVICE_EVENT_BRIGHTNESS_CHANGED, now_ms);
    }
    if (transition->light_changed) {
        queue_event(runtime, transition, DEVICE_EVENT_LIGHT_REPORTED_CHANGED, now_ms);
    }
    if (transition->mode_changed) {
        queue_event(runtime, transition, DEVICE_EVENT_CONTROL_MODE_CHANGED, now_ms);
    }
}

static void handle_command(device_runtime_t *runtime, const iotda_incoming_command_t *incoming, uint64_t now_ms)
{
    device_transition_t transition;
    device_command_result_t result;
    char json[CONTRACT_JSON_SIZE] = {0};
    device_runtime_execute_command(runtime, &incoming->device_command, now_ms, board_io_apply_light, NULL,
        &transition, &result);
    if (device_codec_encode_command_result(runtime, &result, json, sizeof(json)) == 0) {
        osal_printk("DEVICE_JSON,%s\r\n", json);
        (void)iotda_mqtt_enqueue_result(json, runtime->boot_id, incoming, &result);
    } else {
        osal_printk("SMART_ROOM_CODEC_ERROR,type=command_result\r\n");
    }
    if (!result.replayed && (transition.motion_changed || transition.brightness_changed ||
        transition.light_changed || transition.mode_changed)) {
        queue_transition(runtime, &transition, now_ms);
        queue_state(runtime, now_ms);
    }
}

/* JBG-20260903: env SLE ingest isolated into its own task so a SLE-side fault can never stall
 * the room lighting/state main task. smart_room_task no longer touches SLE APIs. */
#define ENV_BRIDGE_TASK_STACK_SIZE 0x4000U
#define ENV_BRIDGE_TASK_PRIORITY 24U

static int env_bridge_task(const char *argument)
{
    (void)argument;
    if (sle_gateway_server_start() != 0) {
        osal_printk("SMART_ROOM_WARNING,stage=sle_gateway_start\r\n");
        return -1;
    }
    bool previous_env_link = false;
    uint64_t last_beat_ms = uapi_tcxo_get_ms();
    while (1) {
        env_wire_sample_t env_sample;
        while (sle_gateway_server_poll_nb(&env_sample)) {
            osal_printk("ROOM_ENV_FRAME,seq=%llu\r\n", (unsigned long long)env_sample.seq);
            queue_env_state(&env_sample);
        }
        bool env_link = sle_gateway_server_is_linked();
        if (env_link != previous_env_link) {
            osal_printk("ROOM_ENV_LINK,device_id=%s,state=%s,dropped=%u\r\n",
                CONFIG_ROOM_NODE_ENV_LOGICAL_ID, env_link ? "ONLINE" : "OFFLINE",
                sle_gateway_server_dropped_frames());
            previous_env_link = env_link;
        }
        if (uapi_tcxo_get_ms() - last_beat_ms >= 1000ULL) {
            osal_printk("ENV_BRIDGE_HEARTBEAT,env_link=%d,queued=%u\r\n", env_link ? 1 : 0,
                sle_gateway_server_queued());
            last_beat_ms = uapi_tcxo_get_ms();
        }
        osal_msleep(POLL_INTERVAL_MS);
    }
    return 0;
}

static void start_env_bridge(void)
{
    osal_task *task = NULL;
    osal_kthread_lock();
    task = osal_kthread_create((osal_kthread_handler)env_bridge_task, 0, "EnvBridge",
        ENV_BRIDGE_TASK_STACK_SIZE);
    if (task != NULL) {
        osal_kthread_set_priority(task, ENV_BRIDGE_TASK_PRIORITY);
        osal_kfree(task);
    }
    osal_kthread_unlock();
}

static int smart_room_task(const char *argument)
{
    (void)argument;
    uapi_watchdog_disable();
    if (board_io_init() != 0) {
        osal_printk("SMART_ROOM_FATAL,stage=board_io_init\r\n");
        return -1;
    }
    board_io_self_test();

    bool motion = false;
    bool bright = false;
    board_io_read_inputs(&motion, &bright);
    char boot_id[DEVICE_BOOT_ID_MAX] = {0};
    make_boot_id(boot_id);
    device_runtime_t runtime;
    device_runtime_init(&runtime, JBG_DEVICE_LOGICAL_ID, boot_id, motion, bright);
    if (board_io_apply_light(runtime.state.light_power, NULL) != 0) {
        runtime.state.light_power = DEVICE_POWER_OFF;
        osal_printk("SMART_ROOM_WARNING,stage=initial_light\r\n");
    }

    int oled_status = oled_display_init();
    osal_printk("SMART_ROOM_BOOT,v%s,schema=%s,device_id=%s,boot_id=%s,pir_pin=%u,light_pin=%u,"
        "rgb=%u/%u/%u,oled=%s\r\n",
        SMART_ROOM_VERSION, DEVICE_SCHEMA_VERSION, runtime.device_id, runtime.boot_id,
        CONFIG_SMART_ROOM_PIR_PIN, CONFIG_SMART_ROOM_LIGHT_SENSOR_PIN,
        CONFIG_SMART_ROOM_RED_PIN, CONFIG_SMART_ROOM_GREEN_PIN, CONFIG_SMART_ROOM_BLUE_PIN,
        oled_status == 0 ? "ready" : "unavailable");

    if (iotda_mqtt_start() != 0) {
        osal_printk("SMART_ROOM_WARNING,stage=network_task_start\r\n");
    }
    start_env_bridge();

    debounced_bool_t pir_input = {motion, motion, CONFIG_SMART_ROOM_DEBOUNCE_SAMPLES};
    debounced_bool_t light_input = {bright, bright, CONFIG_SMART_ROOM_DEBOUNCE_SAMPLES};
    uint64_t now_ms = uapi_tcxo_get_ms();
    uint64_t last_state_ms = now_ms;
    uint64_t last_oled_ms = 0;
    uint64_t last_beat_ms = now_ms;
    bool previous_wifi = false;
    bool previous_mqtt = false;
    queue_state(&runtime, now_ms);

    while (1) {
        board_io_read_inputs(&motion, &bright);
        bool motion_changed = update_debounced(&pir_input, motion);
        bool bright_changed = update_debounced(&light_input, bright);
        now_ms = uapi_tcxo_get_ms();
        if (motion_changed || bright_changed) {
            device_transition_t transition;
            if (device_runtime_update_inputs(&runtime, pir_input.accepted, light_input.accepted,
                board_io_apply_light, NULL, &transition)) {
                queue_transition(&runtime, &transition, now_ms);
                queue_state(&runtime, now_ms);
                last_state_ms = now_ms;
            }
        }

        iotda_incoming_command_t incoming;
        while (iotda_mqtt_poll_command(&incoming)) {
            handle_command(&runtime, &incoming, now_ms);
            last_state_ms = now_ms;
        }

        bool wifi_online = iotda_wifi_is_online();
        bool mqtt_online = iotda_mqtt_is_online();
        if (mqtt_online && !previous_mqtt) {
            queue_state(&runtime, now_ms);
            last_state_ms = now_ms;
        }
        if (now_ms - last_state_ms >= STATE_REPORT_INTERVAL_MS) {
            queue_state(&runtime, now_ms);
            last_state_ms = now_ms;
        }
        if (now_ms - last_beat_ms >= 1000ULL) {
            osal_printk("APP_HEARTBEAT,uptime=%llu\r\n", (unsigned long long)now_ms);
            last_beat_ms = now_ms;
        }
        if (now_ms - last_oled_ms >= OLED_REFRESH_INTERVAL_MS || wifi_online != previous_wifi ||
            mqtt_online != previous_mqtt) {
            oled_display_render(&runtime.state, wifi_online, mqtt_online,
                runtime.next_seq > 0U ? runtime.next_seq - 1U : 0U);
            last_oled_ms = now_ms;
        }
        previous_wifi = wifi_online;
        previous_mqtt = mqtt_online;
        osal_msleep(POLL_INTERVAL_MS);
    }
    return 0;
}

static void smart_room_entry(void)
{
    osal_task *task = NULL;
    osal_kthread_lock();
    task = osal_kthread_create((osal_kthread_handler)smart_room_task, 0, "SmartRoomLocal", LOCAL_TASK_STACK_SIZE);
    if (task != NULL) {
        osal_kthread_set_priority(task, LOCAL_TASK_PRIORITY);
        osal_kfree(task);
    }
    osal_kthread_unlock();
}

app_run(smart_room_entry);
