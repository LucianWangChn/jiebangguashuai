#include "sle_gateway_server.h"

#include <string.h>

#include "common_def.h"
#include "osal_mutex.h"
#include "sle_common.h"
#include "sle_connection_manager.h"
#include "sle_device_discovery.h"
#include "sle_errcode.h"
#include "sle_ssap_server.h"
#include "soc_osal.h"

#define SLE_GATEWAY_MTU 64U
#define SLE_GATEWAY_ADV_HANDLE 1U
#define SLE_GATEWAY_CHANNEL_MAP 0x07U
#define SLE_AD_TYPE_DISCOVERY_LEVEL 0x01U
#define SLE_AD_TYPE_COMPLETE_UUID16 0x05U
#define SLE_AD_TYPE_COMPLETE_NAME 0x0BU
#define SLE_AD_TYPE_TX_POWER 0x0CU
#define SLE_GATEWAY_QUEUE_SIZE 8U
#define RETIRED_BOOT_COUNT 4U

static const uint8_t g_uuid_base[SLE_UUID_LEN] = {
    0x37, 0xBE, 0xA8, 0x80, 0xFC, 0x70, 0x11, 0xEA,
    0xB7, 0x20, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static const uint8_t g_local_addr[SLE_ADDR_LEN] = {
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_0, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_1,
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_2, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_3,
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_4, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_5
};

static const uint8_t g_expected_env_addr[SLE_ADDR_LEN] = {
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_0, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_1,
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_2, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_3,
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_4, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_5
};

static sle_connection_callbacks_t g_connection_callbacks;
static ssaps_callbacks_t g_server_callbacks;
static sle_announce_seek_callbacks_t g_seek_callbacks;
static uint8_t g_server_id;
static uint16_t g_service_handle;
static uint16_t g_property_handle;
static uint8_t g_property_value[ENV_WIRE_FRAME_SIZE];
static volatile bool g_linked;
static uint16_t g_connection_id;
static bool g_started;
static osal_mutex g_queue_mutex;
static env_wire_sample_t g_queue[SLE_GATEWAY_QUEUE_SIZE];
static volatile size_t g_queue_head;
static volatile size_t g_queue_count;
static volatile uint32_t g_dropped_frames;
static bool g_sequence_seen;
static uint32_t g_active_boot_nonce;
static uint64_t g_last_sequence;
static uint32_t g_retired_boots[RETIRED_BOOT_COUNT];
static size_t g_retired_boot_count;

static void uuid_set_u16(sle_uuid_t *uuid, uint16_t value)
{
    (void)memcpy(uuid->uuid, g_uuid_base, sizeof(g_uuid_base));
    uuid->len = 2U;
    uuid->uuid[14] = (uint8_t)value;
    uuid->uuid[15] = (uint8_t)(value >> 8U);
}

static bool boot_is_retired(uint32_t boot_nonce)
{
    for (size_t i = 0; i < g_retired_boot_count; i++) {
        if (g_retired_boots[i] == boot_nonce) {
            return true;
        }
    }
    return false;
}

static void retire_active_boot(void)
{
    if (!g_sequence_seen || boot_is_retired(g_active_boot_nonce)) {
        return;
    }
    if (g_retired_boot_count < RETIRED_BOOT_COUNT) {
        g_retired_boots[g_retired_boot_count++] = g_active_boot_nonce;
        return;
    }
    (void)memmove(&g_retired_boots[0], &g_retired_boots[1],
        (RETIRED_BOOT_COUNT - 1U) * sizeof(g_retired_boots[0]));
    g_retired_boots[RETIRED_BOOT_COUNT - 1U] = g_active_boot_nonce;
}

static bool sequence_is_acceptable(const env_wire_sample_t *sample)
{
    if (!g_sequence_seen) {
        g_sequence_seen = true;
        g_active_boot_nonce = sample->boot_nonce;
        g_last_sequence = sample->seq;
        return true;
    }
    if (sample->boot_nonce == g_active_boot_nonce) {
        if (sample->seq <= g_last_sequence) {
            return false;
        }
        g_last_sequence = sample->seq;
        return true;
    }
    if (boot_is_retired(sample->boot_nonce)) {
        return false;
    }
    retire_active_boot();
    g_active_boot_nonce = sample->boot_nonce;
    g_last_sequence = sample->seq;
    return true;
}

static bool enqueue_sample(const env_wire_sample_t *sample)
{
    /* Producer side runs in the SLE stack/ISR context where osal mutex APIs must not be
     * used (unlock in interrupt context is illegal on this SDK). SLE delivers writes for a
     * single connection serially, so a plain bounded ring with volatile counters is safe:
     * only this producer increments g_queue_count/g_dropped_frames; the consumer task only
     * reads and decrements under g_queue_mutex. */
    bool accepted = false;
    if (g_queue_count < SLE_GATEWAY_QUEUE_SIZE) {
        size_t index = (g_queue_head + g_queue_count) % SLE_GATEWAY_QUEUE_SIZE;
        g_queue[index] = *sample;
        g_queue_count++;
        accepted = true;
    } else {
        g_dropped_frames++;
    }
    return accepted;
}

static void write_request_cb(uint8_t server_id, uint16_t connection_id, ssaps_req_write_cb_t *request,
    errcode_t status)
{
    uint8_t response_status = (uint8_t)ERRCODE_SSAP_INCORRECT_DATA_VALUE;
    env_wire_sample_t sample = {0};
    osal_printk("ROOM_SLE_WRITE_IN,status=0x%x,conn=%u,link=%d,handle=0x%x,len=%u\r\n",
        (unsigned int)status, connection_id, g_linked ? 1 : 0,
        request != NULL ? (unsigned int)request->handle : 0U,
        request != NULL ? (unsigned int)request->length : 0U);
    if (status == ERRCODE_SLE_SUCCESS && request != NULL && g_linked &&
        connection_id == g_connection_id && request->handle == g_property_handle &&
        env_wire_decode(request->value, request->length, &sample) == ENV_WIRE_OK &&
        sequence_is_acceptable(&sample) && enqueue_sample(&sample)) {
        response_status = ERRCODE_SLE_SUCCESS;
        osal_printk("ROOM_SLE_WRITE_ACCEPTED,seq=%llu,q=%u\r\n",
            (unsigned long long)sample.seq, (unsigned int)g_queue_count);
    } else {
        osal_printk("ROOM_SLE_WRITE_REJECTED,status=0x%x,link=%d,conn=%u,handle=0x%x,len=%u,decode=%d\r\n",
            (unsigned int)status, g_linked ? 1 : 0, connection_id,
            request != NULL ? (unsigned int)request->handle : 0U,
            request != NULL ? (unsigned int)request->length : 0U,
            (request != NULL && env_wire_decode(request->value, request->length, &sample) == ENV_WIRE_OK) ? 1 : 0);
    }
    if (request != NULL && request->need_rsp) {
        ssaps_send_rsp_t response = {0};
        response.request_id = request->request_id;
        response.status = response_status;
        (void)ssaps_send_response(server_id, connection_id, &response);
    }
}

static void connection_changed_cb(uint16_t connection_id, const sle_addr_t *addr, sle_acb_state_t state,
    sle_pair_state_t pair_state, sle_disc_reason_t reason)
{
    unused(pair_state);
    if (state == SLE_ACB_STATE_CONNECTED) {
        if (addr == NULL || memcmp(addr->addr, g_expected_env_addr, SLE_ADDR_LEN) != 0) {
            g_linked = false;
            if (addr != NULL) {
                (void)sle_disconnect_remote_device(addr);
            }
            osal_printk("ROOM_SLE_REJECTED_PEER\r\n");
            return;
        }
        g_connection_id = connection_id;
        g_linked = true;
        osal_printk("ROOM_SLE_LINK,state=CONNECTED,id=%u\r\n", connection_id);
    } else if (state == SLE_ACB_STATE_DISCONNECTED && connection_id == g_connection_id) {
        g_linked = false;
        osal_printk("ROOM_SLE_LINK,state=DISCONNECTED,reason=0x%x\r\n", reason);
        (void)sle_start_announce(SLE_GATEWAY_ADV_HANDLE);
    }
}

static void auth_complete_cb(uint16_t connection_id, const sle_addr_t *addr, errcode_t status,
    const sle_auth_info_evt_t *event)
{
    unused(connection_id);
    unused(event);
    if (status != ERRCODE_SLE_SUCCESS && addr != NULL) {
        (void)sle_remove_paired_remote_device(addr);
        (void)sle_start_announce(SLE_GATEWAY_ADV_HANDLE);
    }
}

static void pair_complete_cb(uint16_t connection_id, const sle_addr_t *addr, errcode_t status)
{
    unused(connection_id);
    if (status != ERRCODE_SLE_SUCCESS && addr != NULL) {
        (void)sle_remove_paired_remote_device(addr);
        (void)sle_start_announce(SLE_GATEWAY_ADV_HANDLE);
    }
}

static errcode_t add_service(void)
{
    sle_uuid_t app_uuid = {0};
    sle_uuid_t service_uuid = {0};
    ssaps_property_info_t property = {0};
    uuid_set_u16(&app_uuid, (uint16_t)CONFIG_ENV_SLE_SERVICE_UUID);
    errcode_t result = ssaps_register_server(&app_uuid, &g_server_id);
    if (result != ERRCODE_SLE_SUCCESS) {
        return result;
    }
    uuid_set_u16(&service_uuid, (uint16_t)CONFIG_ENV_SLE_SERVICE_UUID);
    result = ssaps_add_service_sync(g_server_id, &service_uuid, true, &g_service_handle);
    if (result != ERRCODE_SLE_SUCCESS) {
        return result;
    }
    uuid_set_u16(&property.uuid, (uint16_t)CONFIG_ENV_SLE_PROPERTY_UUID);
    property.permissions = SSAP_PERMISSION_READ | SSAP_PERMISSION_WRITE;
    property.operate_indication = SSAP_OPERATE_INDICATION_BIT_READ | SSAP_OPERATE_INDICATION_BIT_WRITE;
    property.value_len = sizeof(g_property_value);
    property.value = g_property_value;
    result = ssaps_add_property_sync(g_server_id, g_service_handle, &property, &g_property_handle);
    if (result != ERRCODE_SLE_SUCCESS) {
        return result;
    }
    return ssaps_start_service(g_server_id, g_service_handle);
}

static errcode_t configure_advertising(void)
{
    static uint8_t announce_data[] = {
        SLE_AD_TYPE_DISCOVERY_LEVEL, 1U, SLE_ANNOUNCE_LEVEL_NORMAL,
        SLE_AD_TYPE_COMPLETE_UUID16, 2U,
        (uint8_t)CONFIG_ENV_SLE_SERVICE_UUID, (uint8_t)(CONFIG_ENV_SLE_SERVICE_UUID >> 8U)
    };
    static uint8_t response_data[] = {
        SLE_AD_TYPE_TX_POWER, 1U, 20U,
        SLE_AD_TYPE_COMPLETE_NAME, 10U,
        'j', 'b', 'g', '_', 'e', 'n', 'v', '_', 'g', 'w'
    };
    sle_addr_t local = {0};
    local.type = 0;
    (void)memcpy(local.addr, g_local_addr, sizeof(local.addr));
    (void)sle_set_local_addr(&local);

    sle_announce_param_t param = {0};
    param.announce_mode = SLE_ANNOUNCE_MODE_CONNECTABLE_SCANABLE;
    param.announce_handle = SLE_GATEWAY_ADV_HANDLE;
    param.announce_gt_role = SLE_ANNOUNCE_ROLE_T_CAN_NEGO;
    param.announce_level = SLE_ANNOUNCE_LEVEL_NORMAL;
    param.announce_channel_map = SLE_GATEWAY_CHANNEL_MAP;
    param.announce_interval_min = 0xC8U;
    param.announce_interval_max = 0xC8U;
    param.conn_interval_min = 0x14U;
    param.conn_interval_max = 0x14U;
    param.conn_max_latency = 0x1F3U;
    param.conn_supervision_timeout = 0x1F4U;
    param.announce_tx_power = 20;
    param.own_addr = local;
    errcode_t result = sle_set_announce_param(SLE_GATEWAY_ADV_HANDLE, &param);
    if (result != ERRCODE_SLE_SUCCESS) {
        return result;
    }
    sle_announce_data_t data = {0};
    data.announce_data = announce_data;
    data.announce_data_len = sizeof(announce_data);
    data.seek_rsp_data = response_data;
    data.seek_rsp_data_len = sizeof(response_data);
    result = sle_set_announce_data(SLE_GATEWAY_ADV_HANDLE, &data);
    return result == ERRCODE_SLE_SUCCESS ? sle_start_announce(SLE_GATEWAY_ADV_HANDLE) : result;
}

static void sle_enable_cb(errcode_t status)
{
    errcode_t result = status;
    if (result == ERRCODE_SLE_SUCCESS) {
        result = add_service();
    }
    if (result == ERRCODE_SLE_SUCCESS) {
        ssap_exchange_info_t info = {.mtu_size = SLE_GATEWAY_MTU, .version = 1};
        (void)ssaps_set_info(g_server_id, &info);
        result = configure_advertising();
    }
    osal_printk("ROOM_SLE_SERVER_READY,status=0x%x,service=0x%x,property=0x%x\r\n",
        result, g_service_handle, g_property_handle);
}

int sle_gateway_server_start(void)
{
    if (g_started) {
        return 0;
    }
    if (osal_mutex_init(&g_queue_mutex) != OSAL_SUCCESS) {
        return -1;
    }
    (void)memset(&g_connection_callbacks, 0, sizeof(g_connection_callbacks));
    (void)memset(&g_server_callbacks, 0, sizeof(g_server_callbacks));
    (void)memset(&g_seek_callbacks, 0, sizeof(g_seek_callbacks));
    g_connection_callbacks.connect_state_changed_cb = connection_changed_cb;
    g_connection_callbacks.auth_complete_cb = auth_complete_cb;
    g_connection_callbacks.pair_complete_cb = pair_complete_cb;
    g_server_callbacks.write_request_cb = write_request_cb;
    g_seek_callbacks.sle_enable_cb = sle_enable_cb;
    (void)sle_connection_register_callbacks(&g_connection_callbacks);
    (void)ssaps_register_callbacks(&g_server_callbacks);
    (void)sle_announce_seek_register_callbacks(&g_seek_callbacks);
    errcode_t result = enable_sle();
    g_started = result == ERRCODE_SLE_SUCCESS;
    return g_started ? 0 : -1;
}

bool sle_gateway_server_is_linked(void)
{
    return g_linked;
}

bool sle_gateway_server_poll(env_wire_sample_t *sample)
{
    if (sample == NULL || osal_mutex_lock(&g_queue_mutex) != OSAL_SUCCESS) {
        return false;
    }
    bool available = false;
    if (g_queue_count > 0U) {
        *sample = g_queue[g_queue_head];
        g_queue_head = (g_queue_head + 1U) % SLE_GATEWAY_QUEUE_SIZE;
        g_queue_count--;
        available = true;
    }
    osal_mutex_unlock(&g_queue_mutex);
    return available;
}

bool sle_gateway_server_poll_nb(env_wire_sample_t *sample)
{
    if (sample == NULL || osal_mutex_trylock(&g_queue_mutex) == 0) {
        return false;
    }
    bool available = false;
    if (g_queue_count > 0U) {
        *sample = g_queue[g_queue_head];
        g_queue_head = (g_queue_head + 1U) % SLE_GATEWAY_QUEUE_SIZE;
        g_queue_count--;
        available = true;
    }
    osal_mutex_unlock(&g_queue_mutex);
    return available;
}

uint32_t sle_gateway_server_queued(void)
{
    uint32_t count = 0xFFFFFFFFu;
    if (osal_mutex_lock(&g_queue_mutex) == OSAL_SUCCESS) {
        count = (uint32_t)g_queue_count;
        osal_mutex_unlock(&g_queue_mutex);
    }
    return count;
}

uint32_t sle_gateway_server_dropped_frames(void)
{
    return g_dropped_frames;
}
