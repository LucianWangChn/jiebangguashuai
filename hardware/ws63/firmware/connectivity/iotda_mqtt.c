#include "iotda_mqtt.h"

#include <stdio.h>
#include <string.h>

#include "MQTTClient.h"
#include "MQTTClientPersistence.h"
#include "cJSON.h"
#include "generated_runtime_config.h"
#include "iotda_time.h"
#include "mbedtls/md.h"
#include "soc_osal.h"
#include "tcxo.h"
#include "wifi_station.h"

#define MQTT_QOS 0
#define MQTT_KEEPALIVE_SECONDS 60
#define MQTT_TOPIC_MAX 192
#define MQTT_JSON_MAX 1024
#define OUTBOUND_QUEUE_SIZE 12
#define INCOMING_QUEUE_SIZE 8
#define NETWORK_TASK_STACK_SIZE 0x5000
#define NETWORK_TASK_PRIORITY 25
#define WIFI_CONNECT_TIMEOUT_MS 15000U
#define RECONNECT_MIN_MS 1000U
#define RECONNECT_MAX_MS 60000U
#define NTP_RESYNC_MS (6ULL * 60ULL * 60ULL * 1000ULL)

typedef enum {
    OUTBOUND_STATE = 0,
    OUTBOUND_EVENT = 1,
    OUTBOUND_RESULT = 2,
    OUTBOUND_BRIDGED_STATE = 3,
} outbound_kind_t;

typedef struct {
    outbound_kind_t kind;
    char contract_json[MQTT_JSON_MAX];
    char message_id[64];
    bool report_properties;
    bool motion_detected;
    device_power_t power;
    bool respond_to_command;
    char request_id[DEVICE_REQUEST_ID_MAX];
    char response_name[DEVICE_COMMAND_NAME_MAX];
    device_result_status_t result_status;
    char error_code[DEVICE_COMMAND_NAME_MAX];
} outbound_item_t;

static MQTTClient g_client;
static volatile bool g_wifi_online;
static volatile bool g_mqtt_online;
static bool g_started;
static bool g_paho_initialized;
static osal_mutex g_outbound_mutex;
static osal_mutex g_incoming_mutex;
static outbound_item_t g_outbound[OUTBOUND_QUEUE_SIZE];
static size_t g_outbound_count;
static iotda_incoming_command_t g_incoming[INCOMING_QUEUE_SIZE];
static size_t g_incoming_count;

extern int MQTTClient_init(void);

static void copy_text(char *destination, size_t destination_size, const char *source)
{
    if (destination_size == 0) {
        return;
    }
    (void)snprintf(destination, destination_size, "%s", source == NULL ? "" : source);
}

static bool text_fits(const char *value, size_t destination_size)
{
    return value != NULL && value[0] != '\0' && strlen(value) < destination_size;
}

static void secure_zero(void *memory, size_t size)
{
    volatile unsigned char *bytes = (volatile unsigned char *)memory;
    while (size-- > 0U) {
        *bytes++ = 0;
    }
}

static void mqtt_connection_lost(void *context, char *cause)
{
    (void)context;
    (void)cause;
    g_mqtt_online = false;
    osal_printk("IOTDA_MQTT_DISCONNECTED\r\n");
}

static void mqtt_delivered(void *context, MQTTClient_deliveryToken token)
{
    (void)context;
    (void)token;
}

static int parse_request_id(const char *topic, char *request_id, size_t request_id_size)
{
    const char *start = strstr(topic, "request_id=");
    if (start == NULL) {
        return -1;
    }
    start += strlen("request_id=");
    size_t length = 0;
    while (start[length] != '\0' && start[length] != '/') {
        length++;
    }
    if (length == 0U || length >= request_id_size) {
        return -1;
    }
    (void)memcpy(request_id, start, length);
    request_id[length] = '\0';
    return 0;
}

static void normalize_command(const char *name, const cJSON *args, device_command_t *command)
{
    copy_text(command->command_name, sizeof(command->command_name), name);
    command->kind = DEVICE_COMMAND_UNSUPPORTED;
    command->argument[0] = '\0';
    if (name == NULL) {
        return;
    }
    if (strcmp(name, "set_light") == 0 || strcmp(name, "switch_control") == 0) {
        command->kind = DEVICE_COMMAND_SET_LIGHT;
        copy_text(command->command_name, sizeof(command->command_name), "set_light");
        cJSON *power = cJSON_GetObjectItemCaseSensitive(args, "power");
        if (cJSON_IsString(power)) {
            copy_text(command->argument, sizeof(command->argument), power->valuestring);
        }
    } else if (strcmp(name, "set_control_mode") == 0) {
        command->kind = DEVICE_COMMAND_SET_CONTROL_MODE;
        cJSON *mode = cJSON_GetObjectItemCaseSensitive(args, "mode");
        if (cJSON_IsString(mode)) {
            copy_text(command->argument, sizeof(command->argument), mode->valuestring);
        }
    }
}

static bool queue_incoming(const iotda_incoming_command_t *incoming)
{
    bool queued = false;
    if (osal_mutex_lock(&g_incoming_mutex) != OSAL_SUCCESS) {
        return false;
    }
    if (g_incoming_count < INCOMING_QUEUE_SIZE) {
        g_incoming[g_incoming_count++] = *incoming;
        queued = true;
    }
    osal_mutex_unlock(&g_incoming_mutex);
    if (!queued) {
        osal_printk("IOTDA_COMMAND_DROPPED,reason=queue_full\r\n");
    }
    return queued;
}

static bool parse_system_command(const char *topic, cJSON *root)
{
    iotda_incoming_command_t incoming = {0};
    cJSON *name = cJSON_GetObjectItemCaseSensitive(root, "command_name");
    cJSON *parameters = cJSON_GetObjectItemCaseSensitive(root, "paras");
    if (!cJSON_IsString(name) || !text_fits(name->valuestring, DEVICE_COMMAND_NAME_MAX) ||
        !cJSON_IsObject(parameters) ||
        parse_request_id(topic, incoming.device_command.request_id,
            sizeof(incoming.device_command.request_id)) != 0) {
        return false;
    }
    incoming.device_command.target_matches = true;
    normalize_command(name->valuestring, parameters, &incoming.device_command);
    incoming.needs_iotda_response = true;
    copy_text(incoming.response_name, sizeof(incoming.response_name), name->valuestring);
    return queue_incoming(&incoming);
}

static cJSON *message_content_root(cJSON *root, cJSON **nested_owner)
{
    cJSON *content = cJSON_GetObjectItemCaseSensitive(root, "content");
    if (cJSON_IsObject(content)) {
        return content;
    }
    if (cJSON_IsString(content)) {
        *nested_owner = cJSON_Parse(content->valuestring);
        return *nested_owner;
    }
    return root;
}

static bool parse_contract_command(cJSON *root)
{
    cJSON *nested_owner = NULL;
    cJSON *payload = message_content_root(root, &nested_owner);
    iotda_incoming_command_t incoming = {0};
    cJSON *request_id = cJSON_GetObjectItemCaseSensitive(payload, "request_id");
    cJSON *device_id = cJSON_GetObjectItemCaseSensitive(payload, "device_id");
    cJSON *schema_version = cJSON_GetObjectItemCaseSensitive(payload, "schema_version");
    cJSON *type = cJSON_GetObjectItemCaseSensitive(payload, "type");
    cJSON *name = cJSON_GetObjectItemCaseSensitive(payload, "command");
    cJSON *args = cJSON_GetObjectItemCaseSensitive(payload, "args");
    bool valid = cJSON_IsString(schema_version) &&
        strcmp(schema_version->valuestring, DEVICE_SCHEMA_VERSION) == 0 &&
        cJSON_IsString(type) && strcmp(type->valuestring, "command") == 0 &&
        cJSON_IsString(request_id) && text_fits(request_id->valuestring, DEVICE_REQUEST_ID_MAX) &&
        cJSON_IsString(device_id) && text_fits(device_id->valuestring, DEVICE_ID_MAX) &&
        cJSON_IsString(name) && text_fits(name->valuestring, DEVICE_COMMAND_NAME_MAX) &&
        cJSON_IsObject(args);
    if (valid) {
        copy_text(incoming.device_command.request_id, sizeof(incoming.device_command.request_id),
            request_id->valuestring);
        incoming.device_command.target_matches = strcmp(device_id->valuestring, JBG_DEVICE_LOGICAL_ID) == 0;
        normalize_command(name->valuestring, args, &incoming.device_command);
        valid = queue_incoming(&incoming);
    }
    cJSON_Delete(nested_owner);
    return valid;
}

static int mqtt_message_arrived(void *context, char *topic, int topic_length, MQTTClient_message *message)
{
    (void)context;
    (void)topic_length;
    bool accepted = false;
    if (message->payloadlen > 0 && message->payloadlen < MQTT_JSON_MAX) {
        char payload[MQTT_JSON_MAX] = {0};
        (void)memcpy(payload, message->payload, (size_t)message->payloadlen);
        cJSON *root = cJSON_Parse(payload);
        if (root != NULL) {
            if (strstr(topic, "/sys/commands/") != NULL) {
                accepted = parse_system_command(topic, root);
            } else if (strstr(topic, "/sys/messages/down") != NULL) {
                accepted = parse_contract_command(root);
            }
            cJSON_Delete(root);
        }
    }
    osal_printk("IOTDA_COMMAND_RECEIVED,accepted=%u\r\n", accepted ? 1U : 0U);
    MQTTClient_freeMessage(&message);
    MQTTClient_free(topic);
    return 1;
}

static int build_auth(char *client_id, size_t client_id_size, char password[65])
{
    char timestamp[11] = {0};
    unsigned char digest[32] = {0};
    if (!iotda_time_auth_timestamp(timestamp)) {
        return -1;
    }
    int written = snprintf(client_id, client_id_size, "%s_0_1_%s", JBG_IOTDA_DEVICE_ID, timestamp);
    if (written < 0 || (size_t)written >= client_id_size) {
        return -1;
    }
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    /* Huawei IoTDA password: HMAC-SHA256 with timestamp as key and device secret as message. */
    if (info == NULL || mbedtls_md_hmac(info, (const unsigned char *)timestamp, strlen(timestamp),
        (const unsigned char *)JBG_IOTDA_DEVICE_SECRET, strlen(JBG_IOTDA_DEVICE_SECRET), digest) != 0) {
        return -1;
    }
    for (size_t i = 0; i < sizeof(digest); i++) {
        (void)snprintf(&password[i * 2U], 3U, "%02x", digest[i]);
    }
    secure_zero(digest, sizeof(digest));
    return 0;
}

static void mqtt_disconnect(void)
{
    g_mqtt_online = false;
    if (g_client != NULL) {
        (void)MQTTClient_disconnect(g_client, 1000);
        MQTTClient_destroy(&g_client);
    }
}

static int mqtt_connect(void)
{
    MQTTClient_connectOptions options = MQTTClient_connectOptions_initializer;
    char client_id[160] = {0};
    char password[65] = {0};
    char command_topic[MQTT_TOPIC_MAX] = {0};
    char message_topic[MQTT_TOPIC_MAX] = {0};
    if (build_auth(client_id, sizeof(client_id), password) != 0) {
        osal_printk("IOTDA_MQTT_CONNECT_FAILED,stage=auth\r\n");
        return -1;
    }

    mqtt_disconnect();
    int result = MQTTClient_create(&g_client, JBG_IOTDA_ADDRESS, client_id, MQTTCLIENT_PERSISTENCE_NONE, NULL);
    if (result != MQTTCLIENT_SUCCESS) {
        osal_printk("IOTDA_MQTT_CONNECT_FAILED,stage=create,rc=%d\r\n", result);
        secure_zero(password, sizeof(password));
        return -1;
    }
    (void)MQTTClient_setCallbacks(g_client, NULL, mqtt_connection_lost, mqtt_message_arrived, mqtt_delivered);
    options.keepAliveInterval = MQTT_KEEPALIVE_SECONDS;
    options.connectTimeout = 15;
    options.cleansession = 1;
    options.username = JBG_IOTDA_DEVICE_ID;
    options.password = password;
    result = MQTTClient_connect(g_client, &options);
    secure_zero(password, sizeof(password));
    if (result != MQTTCLIENT_SUCCESS) {
        osal_printk("IOTDA_MQTT_CONNECT_FAILED,stage=connect,rc=%d\r\n", result);
        mqtt_disconnect();
        return -1;
    }

    (void)snprintf(command_topic, sizeof(command_topic), "$oc/devices/%s/sys/commands/#", JBG_IOTDA_DEVICE_ID);
    (void)snprintf(message_topic, sizeof(message_topic), "$oc/devices/%s/sys/messages/down", JBG_IOTDA_DEVICE_ID);
    result = MQTTClient_subscribe(g_client, command_topic, MQTT_QOS);
    if (result != MQTTCLIENT_SUCCESS) {
        osal_printk("IOTDA_MQTT_CONNECT_FAILED,stage=subscribe_commands,rc=%d\r\n", result);
        mqtt_disconnect();
        return -1;
    }
    result = MQTTClient_subscribe(g_client, message_topic, MQTT_QOS);
    if (result != MQTTCLIENT_SUCCESS) {
        osal_printk("IOTDA_MQTT_CONNECT_FAILED,stage=subscribe_messages,rc=%d\r\n", result);
        mqtt_disconnect();
        return -1;
    }
    g_mqtt_online = true;
    osal_printk("IOTDA_MQTT_CONNECTED,transport=mqtt,port=1883\r\n");
    return 0;
}

static int mqtt_publish(const char *topic, const char *payload)
{
    if (!g_mqtt_online) {
        return -1;
    }
    MQTTClient_message message = MQTTClient_message_initializer;
    MQTTClient_deliveryToken token = 0;
    message.payload = (void *)payload;
    message.payloadlen = (int)strlen(payload);
    message.qos = MQTT_QOS;
    message.retained = 0;
    int result = MQTTClient_publishMessage(g_client, topic, &message, &token);
    if (result != MQTTCLIENT_SUCCESS) {
        g_mqtt_online = false;
        return -1;
    }
    return 0;
}

static int publish_contract_message(const outbound_item_t *item)
{
    char topic[MQTT_TOPIC_MAX] = {0};
    cJSON *root = cJSON_CreateObject();
    if (root == NULL) {
        return -1;
    }
    cJSON_AddStringToObject(root, "object_device_id", JBG_IOTDA_DEVICE_ID);
    cJSON_AddStringToObject(root, "name", "device_contract");
    cJSON_AddStringToObject(root, "id", item->message_id);
    cJSON_AddStringToObject(root, "content", item->contract_json);
    char *payload = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (payload == NULL) {
        return -1;
    }
    (void)snprintf(topic, sizeof(topic), "$oc/devices/%s/sys/messages/up", JBG_IOTDA_DEVICE_ID);
    int result = mqtt_publish(topic, payload);
    cJSON_free(payload);
    return result;
}

static int publish_properties(const outbound_item_t *item)
{
    char topic[MQTT_TOPIC_MAX] = {0};
    cJSON *root = cJSON_CreateObject();
    cJSON *services = cJSON_CreateArray();
    cJSON *service = cJSON_CreateObject();
    cJSON *properties = cJSON_CreateObject();
    if (root == NULL || services == NULL || service == NULL || properties == NULL) {
        cJSON_Delete(root);
        cJSON_Delete(services);
        cJSON_Delete(service);
        cJSON_Delete(properties);
        return -1;
    }
    cJSON_AddStringToObject(service, "service_id", JBG_IOTDA_SERVICE_ID);
    cJSON_AddStringToObject(properties, "power", device_power_text(item->power));
    cJSON_AddBoolToObject(properties, "presence", item->motion_detected);
    cJSON_AddItemToObject(service, "properties", properties);
    cJSON_AddItemToArray(services, service);
    cJSON_AddItemToObject(root, "services", services);
    char *payload = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (payload == NULL) {
        return -1;
    }
    (void)snprintf(topic, sizeof(topic), "$oc/devices/%s/sys/properties/report", JBG_IOTDA_DEVICE_ID);
    int result = mqtt_publish(topic, payload);
    cJSON_free(payload);
    return result;
}

static int publish_command_response(const outbound_item_t *item)
{
    char topic[MQTT_TOPIC_MAX] = {0};
    cJSON *root = cJSON_CreateObject();
    cJSON *parameters = cJSON_CreateObject();
    if (root == NULL || parameters == NULL) {
        cJSON_Delete(root);
        cJSON_Delete(parameters);
        return -1;
    }
    cJSON_AddNumberToObject(root, "result_code", item->result_status == DEVICE_RESULT_SUCCESS ? 0 : 1);
    cJSON_AddStringToObject(root, "response_name", item->response_name);
    cJSON_AddStringToObject(parameters, "result",
        item->result_status == DEVICE_RESULT_SUCCESS ? "success" : "failed");
    if (item->result_status == DEVICE_RESULT_FAILED) {
        cJSON_AddStringToObject(parameters, "error_code", item->error_code);
    }
    cJSON_AddItemToObject(root, "paras", parameters);
    char *payload = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (payload == NULL) {
        return -1;
    }
    (void)snprintf(topic, sizeof(topic), "$oc/devices/%s/sys/commands/response/request_id=%s",
        JBG_IOTDA_DEVICE_ID, item->request_id);
    int result = mqtt_publish(topic, payload);
    cJSON_free(payload);
    return result;
}

static bool flush_one(void)
{
    outbound_item_t item = {0};
    if (osal_mutex_lock(&g_outbound_mutex) != OSAL_SUCCESS) {
        return false;
    }
    if (g_outbound_count == 0U) {
        osal_mutex_unlock(&g_outbound_mutex);
        return false;
    }
    item = g_outbound[0];
    osal_mutex_unlock(&g_outbound_mutex);

    if (publish_contract_message(&item) != 0 ||
        (item.report_properties && publish_properties(&item) != 0) ||
        (item.respond_to_command && publish_command_response(&item) != 0)) {
        return false;
    }

    if (osal_mutex_lock(&g_outbound_mutex) == OSAL_SUCCESS) {
        if (g_outbound_count > 1U) {
            (void)memmove(&g_outbound[0], &g_outbound[1], (g_outbound_count - 1U) * sizeof(g_outbound[0]));
        }
        g_outbound_count--;
        osal_mutex_unlock(&g_outbound_mutex);
    }
    osal_printk("IOTDA_PUBLISHED,type=%u,id=%s\r\n", (unsigned int)item.kind, item.message_id);
    return true;
}

static int connectivity_task(const char *argument)
{
    (void)argument;
    iotda_time_seed_from_build();
    uint32_t reconnect_delay = RECONNECT_MIN_MS;
    uint64_t last_ntp_sync = 0;
    while (1) {
        if (!wifi_station_is_online()) {
            g_wifi_online = false;
            mqtt_disconnect();
            osal_printk("WIFI_CONNECTING\r\n");
            if (wifi_station_connect(JBG_WIFI_SSID, JBG_WIFI_PASSWORD, WIFI_CONNECT_TIMEOUT_MS) != 0) {
                osal_printk("WIFI_RETRY,backoff_ms=%u\r\n", reconnect_delay);
                osal_msleep(reconnect_delay);
                reconnect_delay = reconnect_delay >= RECONNECT_MAX_MS / 2U ?
                    RECONNECT_MAX_MS : reconnect_delay * 2U;
                continue;
            }
            g_wifi_online = true;
            reconnect_delay = RECONNECT_MIN_MS;
            osal_printk("WIFI_CONNECTED\r\n");
        } else {
            g_wifi_online = true;
        }

        uint64_t now_ms = uapi_tcxo_get_ms();
        if (last_ntp_sync == 0U || now_ms - last_ntp_sync >= NTP_RESYNC_MS) {
            if (iotda_time_sync_ntp(JBG_NTP_SERVER)) {
                last_ntp_sync = now_ms;
                osal_printk("TIME_SYNC,source=ntp\r\n");
            } else {
                osal_printk("TIME_SYNC,source=build_fallback\r\n");
            }
        }
        if (!g_mqtt_online && mqtt_connect() != 0) {
            osal_printk("IOTDA_MQTT_RETRY,backoff_ms=%u\r\n", reconnect_delay);
            osal_msleep(reconnect_delay);
            reconnect_delay = reconnect_delay >= RECONNECT_MAX_MS / 2U ?
                RECONNECT_MAX_MS : reconnect_delay * 2U;
            continue;
        }
        reconnect_delay = RECONNECT_MIN_MS;
        if (!flush_one()) {
            osal_msleep(100);
        }
    }
    return 0;
}

static int enqueue_item(const outbound_item_t *item)
{
    int result = -1;
    if (osal_mutex_lock(&g_outbound_mutex) != OSAL_SUCCESS) {
        return -1;
    }
    if (item->kind == OUTBOUND_STATE && g_outbound_count > 0U &&
        g_outbound[g_outbound_count - 1U].kind == OUTBOUND_STATE) {
        g_outbound[g_outbound_count - 1U] = *item;
        result = 0;
    } else if (g_outbound_count < OUTBOUND_QUEUE_SIZE) {
        g_outbound[g_outbound_count++] = *item;
        result = 0;
    } else if (item->kind == OUTBOUND_RESULT) {
        size_t removable = OUTBOUND_QUEUE_SIZE;
        for (size_t i = 0; i < g_outbound_count; i++) {
            if (g_outbound[i].kind == OUTBOUND_STATE) {
                removable = i;
                break;
            }
        }
        if (removable < OUTBOUND_QUEUE_SIZE) {
            if (removable + 1U < g_outbound_count) {
                (void)memmove(&g_outbound[removable], &g_outbound[removable + 1U],
                    (g_outbound_count - removable - 1U) * sizeof(g_outbound[0]));
            }
            g_outbound_count--;
            g_outbound[g_outbound_count++] = *item;
            result = 0;
        }
    }
    osal_mutex_unlock(&g_outbound_mutex);
    if (result != 0) {
        osal_printk("IOTDA_OUTBOUND_DROPPED,type=%u\r\n", (unsigned int)item->kind);
    }
    return result;
}

static void init_item(outbound_item_t *item, outbound_kind_t kind, const char *contract_json,
    const char *boot_id, uint64_t seq)
{
    (void)memset(item, 0, sizeof(*item));
    item->kind = kind;
    copy_text(item->contract_json, sizeof(item->contract_json), contract_json);
    (void)snprintf(item->message_id, sizeof(item->message_id), "%s-%llu", boot_id,
        (unsigned long long)seq);
}

int iotda_mqtt_start(void)
{
    if (g_started) {
        return 0;
    }
    if (!g_paho_initialized) {
        int result = MQTTClient_init();
        if (result != MQTTCLIENT_SUCCESS) {
            osal_printk("IOTDA_MQTT_LIBRARY_FAILED,rc=%d\r\n", result);
            return -1;
        }
        g_paho_initialized = true;
        osal_printk("IOTDA_MQTT_LIBRARY_READY\r\n");
    }
    if (osal_mutex_init(&g_outbound_mutex) != OSAL_SUCCESS ||
        osal_mutex_init(&g_incoming_mutex) != OSAL_SUCCESS) {
        return -1;
    }
    osal_task *task = NULL;
    osal_kthread_lock();
    task = osal_kthread_create((osal_kthread_handler)connectivity_task, 0, "SmartRoomNetwork",
        NETWORK_TASK_STACK_SIZE);
    if (task != NULL) {
        osal_kthread_set_priority(task, NETWORK_TASK_PRIORITY);
        osal_kfree(task);
        g_started = true;
    }
    osal_kthread_unlock();
    return g_started ? 0 : -1;
}

bool iotda_wifi_is_online(void)
{
    return g_wifi_online;
}

bool iotda_mqtt_is_online(void)
{
    return g_mqtt_online;
}

bool iotda_mqtt_poll_command(iotda_incoming_command_t *command)
{
    bool available = false;
    if (osal_mutex_lock(&g_incoming_mutex) != OSAL_SUCCESS) {
        return false;
    }
    if (g_incoming_count > 0U) {
        *command = g_incoming[0];
        if (g_incoming_count > 1U) {
            (void)memmove(&g_incoming[0], &g_incoming[1], (g_incoming_count - 1U) * sizeof(g_incoming[0]));
        }
        g_incoming_count--;
        available = true;
    }
    osal_mutex_unlock(&g_incoming_mutex);
    return available;
}

int iotda_mqtt_enqueue_state(const char *contract_json, const char *boot_id, uint64_t seq,
    bool motion_detected, device_power_t power)
{
    outbound_item_t item;
    init_item(&item, OUTBOUND_STATE, contract_json, boot_id, seq);
    item.report_properties = true;
    item.motion_detected = motion_detected;
    item.power = power;
    return enqueue_item(&item);
}

int iotda_mqtt_enqueue_event(const char *contract_json, const char *boot_id, uint64_t seq)
{
    outbound_item_t item;
    init_item(&item, OUTBOUND_EVENT, contract_json, boot_id, seq);
    return enqueue_item(&item);
}

int iotda_mqtt_enqueue_result(const char *contract_json, const char *boot_id,
    const iotda_incoming_command_t *incoming, const device_command_result_t *result)
{
    outbound_item_t item;
    init_item(&item, OUTBOUND_RESULT, contract_json, boot_id, result->header.seq);
    item.respond_to_command = incoming->needs_iotda_response;
    copy_text(item.request_id, sizeof(item.request_id), incoming->device_command.request_id);
    copy_text(item.response_name, sizeof(item.response_name), incoming->response_name);
    item.result_status = result->status;
    copy_text(item.error_code, sizeof(item.error_code), result->error_code);
    return enqueue_item(&item);
}

int iotda_mqtt_enqueue_bridged_state(const char *contract_json, const char *boot_id, uint64_t seq)
{
    outbound_item_t item;
    init_item(&item, OUTBOUND_BRIDGED_STATE, contract_json, boot_id, seq);
    return enqueue_item(&item);
}
