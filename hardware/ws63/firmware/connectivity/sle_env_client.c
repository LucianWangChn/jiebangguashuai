#include "sle_env_client.h"

#include <string.h>

#include "common_def.h"
#include "sle_connection_manager.h"
#include "sle_device_discovery.h"
#include "sle_errcode.h"
#include "sle_ssap_client.h"
#include "soc_osal.h"

#define ENV_CLIENT_ID_INVALID 0xFFU
#define ENV_MTU_SIZE 64U
#define ENV_SCAN_INTERVAL 100U
#define ENV_SCAN_WINDOW 100U
#define ENV_CONN_INTERVAL 0x14U
#define ENV_CONN_TIMEOUT 0x1F4U

static const uint8_t g_uuid_base[SLE_UUID_LEN] = {
    0x37, 0xBE, 0xA8, 0x80, 0xFC, 0x70, 0x11, 0xEA,
    0xB7, 0x20, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static sle_announce_seek_callbacks_t g_seek_callbacks;
static sle_connection_callbacks_t g_connection_callbacks;
static ssapc_callbacks_t g_ssap_callbacks;
static sle_addr_t g_remote_addr;
static uint8_t g_client_id = ENV_CLIENT_ID_INVALID;
static volatile bool g_connected;
static volatile bool g_service_ready;
static volatile bool g_discovery_started;
static volatile bool g_discovery_pending;
static uint16_t g_connection_id;
static uint16_t g_service_start;
static uint16_t g_service_end;
static uint16_t g_property_handle;
static bool g_started;

static const uint8_t g_local_addr[SLE_ADDR_LEN] = {
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_0, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_1,
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_2, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_3,
    CONFIG_ENV_NODE_SLE_LOCAL_ADDR_4, CONFIG_ENV_NODE_SLE_LOCAL_ADDR_5
};

static const uint8_t g_server_addr[SLE_ADDR_LEN] = {
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_0, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_1,
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_2, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_3,
    CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_4, CONFIG_ROOM_NODE_SLE_LOCAL_ADDR_5
};

static bool uuid16_equal(const sle_uuid_t *uuid, uint16_t expected)
{
    return uuid != NULL && uuid->len == 2U && uuid->uuid[14] == (uint8_t)expected &&
        uuid->uuid[15] == (uint8_t)(expected >> 8U);
}

static void uuid_set_u16(sle_uuid_t *uuid, uint16_t value)
{
    (void)memcpy(uuid->uuid, g_uuid_base, sizeof(g_uuid_base));
    uuid->len = 2U;
    uuid->uuid[14] = (uint8_t)value;
    uuid->uuid[15] = (uint8_t)(value >> 8U);
}

static errcode_t register_client(void)
{
    if (g_client_id != ENV_CLIENT_ID_INVALID) {
        return ERRCODE_SLE_SUCCESS;
    }
    sle_uuid_t app_uuid = {0};
    uuid_set_u16(&app_uuid, (uint16_t)CONFIG_ENV_SLE_SERVICE_UUID);
    errcode_t result = ssapc_register_client(&app_uuid, &g_client_id);
    if (result != ERRCODE_SLE_SUCCESS) {
        g_client_id = ENV_CLIENT_ID_INVALID;
    }
    osal_printk("ENV_SLE_CLIENT_REGISTER,status=0x%x,id=%u\r\n", result, g_client_id);
    return result;
}

static void start_scan(void)
{
    sle_seek_param_t param = {0};
    param.own_addr_type = 0;
    param.filter_duplicates = 0;
    param.seek_filter_policy = 0;
    param.seek_phys = 1;
    param.seek_type[0] = 0;
    param.seek_interval[0] = ENV_SCAN_INTERVAL;
    param.seek_window[0] = ENV_SCAN_WINDOW;
    errcode_t result = sle_set_seek_param(&param);
    if (result == ERRCODE_SLE_SUCCESS) {
        result = sle_start_seek();
    }
    osal_printk("ENV_SLE_SCAN,status=0x%x\r\n", result);
}

static void sle_enable_cb(errcode_t status)
{
    if (status != ERRCODE_SLE_SUCCESS) {
        osal_printk("ENV_SLE_ENABLE_FAILED,status=0x%x\r\n", status);
        return;
    }
    sle_addr_t local = {0};
    local.type = 0;
    (void)memcpy(local.addr, g_local_addr, sizeof(local.addr));
    (void)sle_set_local_addr(&local);

    sle_default_connect_param_t connection = {0};
    connection.gt_negotiate = SLE_ANNOUNCE_ROLE_G_CAN_NEGO;
    connection.initiate_phys = 1;
    connection.min_interval = ENV_CONN_INTERVAL;
    connection.max_interval = ENV_CONN_INTERVAL;
    connection.scan_interval = 400;
    connection.scan_window = 20;
    connection.timeout = ENV_CONN_TIMEOUT;
    (void)sle_default_connection_param_set(&connection);
    if (register_client() == ERRCODE_SLE_SUCCESS) {
        start_scan();
    }
}

static void seek_result_cb(sle_seek_result_info_t *result)
{
    if (result != NULL && memcmp(result->addr.addr, g_server_addr, SLE_ADDR_LEN) == 0) {
        (void)memcpy(&g_remote_addr, &result->addr, sizeof(g_remote_addr));
        (void)sle_stop_seek();
    }
}

static void seek_disable_cb(errcode_t status)
{
    if (status == ERRCODE_SLE_SUCCESS && !g_connected) {
        errcode_t result = sle_connect_remote_device(&g_remote_addr);
        osal_printk("ENV_SLE_CONNECT,status=0x%x\r\n", result);
    }
}

static errcode_t find_primary_service(uint16_t connection_id)
{
    ssapc_find_structure_param_t param = {0};
    param.type = SSAP_FIND_TYPE_PRIMARY_SERVICE;
    param.start_hdl = 1U;
    param.end_hdl = 0xFFFFU;
    return ssapc_find_structure(g_client_id, connection_id, &param);
}

static void start_service_discovery(uint16_t connection_id)
{
    if (g_service_ready || g_discovery_started) {
        return;
    }
    if (register_client() != ERRCODE_SLE_SUCCESS) {
        g_discovery_pending = true;
        return;
    }
    ssap_exchange_info_t info = {.mtu_size = ENV_MTU_SIZE, .version = 1};
    errcode_t result = ssapc_exchange_info_req(g_client_id, connection_id, &info);
    if (result == ERRCODE_SLE_SUCCESS || find_primary_service(connection_id) == ERRCODE_SLE_SUCCESS) {
        g_discovery_started = true;
        g_discovery_pending = false;
    } else {
        g_discovery_pending = true;
    }
}

static void connection_changed_cb(uint16_t connection_id, const sle_addr_t *addr, sle_acb_state_t state,
    sle_pair_state_t pair_state, sle_disc_reason_t reason)
{
    unused(addr);
    unused(pair_state);
    osal_printk("ENV_SLE_LINK,state=%d,reason=0x%x\r\n", state, reason);
    if (state == SLE_ACB_STATE_CONNECTED) {
        g_connection_id = connection_id;
        g_connected = true;
        g_service_ready = false;
        g_discovery_started = false;
        g_discovery_pending = true;
        g_service_start = 0U;
        g_service_end = 0U;
        g_property_handle = 0U;
    } else if (state == SLE_ACB_STATE_DISCONNECTED) {
        g_connected = false;
        g_service_ready = false;
        g_discovery_started = false;
        g_discovery_pending = false;
        g_service_start = 0U;
        g_service_end = 0U;
        g_property_handle = 0U;
        start_scan();
    }
}

static void pair_complete_cb(uint16_t connection_id, const sle_addr_t *addr, errcode_t status)
{
    unused(connection_id);
    unused(addr);
    if (status == ERRCODE_SLE_SUCCESS) {
        g_discovery_pending = true;
    }
}

static void auth_complete_cb(uint16_t connection_id, const sle_addr_t *addr, errcode_t status,
    const sle_auth_info_evt_t *event)
{
    unused(connection_id);
    unused(event);
    if (status != ERRCODE_SLE_SUCCESS) {
        (void)sle_remove_paired_remote_device(addr);
        start_scan();
    } else if (g_connected) {
        g_discovery_pending = true;
    }
}

static void exchange_info_cb(uint8_t client_id, uint16_t connection_id, ssap_exchange_info_t *info,
    errcode_t status)
{
    unused(client_id);
    unused(info);
    if (status == ERRCODE_SLE_SUCCESS) {
        (void)find_primary_service(connection_id);
    } else {
        g_discovery_started = false;
        g_discovery_pending = true;
    }
}

static void find_service_cb(uint8_t client_id, uint16_t connection_id,
    ssapc_find_service_result_t *service, errcode_t status)
{
    unused(client_id);
    unused(connection_id);
    if (status == ERRCODE_SLE_SUCCESS && service != NULL &&
        uuid16_equal(&service->uuid, (uint16_t)CONFIG_ENV_SLE_SERVICE_UUID)) {
        g_service_start = service->start_hdl;
        g_service_end = service->end_hdl;
    }
}

static void find_property_cb(uint8_t client_id, uint16_t connection_id,
    ssapc_find_property_result_t *property, errcode_t status)
{
    unused(client_id);
    unused(connection_id);
    if (status == ERRCODE_SLE_SUCCESS && property != NULL &&
        uuid16_equal(&property->uuid, (uint16_t)CONFIG_ENV_SLE_PROPERTY_UUID)) {
        g_property_handle = property->handle;
    }
}

static void find_complete_cb(uint8_t client_id, uint16_t connection_id,
    ssapc_find_structure_result_t *result, errcode_t status)
{
    unused(client_id);
    if (status != ERRCODE_SLE_SUCCESS || result == NULL) {
        g_discovery_started = false;
        g_discovery_pending = true;
        return;
    }
    if (result->type == SSAP_FIND_TYPE_PRIMARY_SERVICE && g_service_start != 0U) {
        ssapc_find_structure_param_t param = {0};
        param.type = SSAP_FIND_TYPE_PROPERTY;
        param.start_hdl = g_service_start;
        param.end_hdl = g_service_end;
        (void)ssapc_find_structure(g_client_id, connection_id, &param);
    } else if (result->type == SSAP_FIND_TYPE_PRIMARY_SERVICE) {
        g_discovery_started = false;
        g_discovery_pending = true;
    } else if (result->type == SSAP_FIND_TYPE_PROPERTY) {
        g_service_ready = g_property_handle != 0U;
        g_discovery_started = g_service_ready;
        g_discovery_pending = !g_service_ready;
        osal_printk("ENV_SLE_SERVICE_READY,value=%u\r\n", g_service_ready ? 1U : 0U);
    }
}

static void write_confirm_cb(uint8_t client_id, uint16_t connection_id, ssapc_write_result_t *result,
    errcode_t status)
{
    unused(client_id);
    unused(connection_id);
    unused(result);
    if (status != ERRCODE_SLE_SUCCESS) {
        osal_printk("ENV_SLE_WRITE_CONFIRM_FAILED,status=0x%x\r\n", status);
    }
}

int sle_env_client_start(void)
{
    if (g_started) {
        return 0;
    }
    (void)memset(&g_seek_callbacks, 0, sizeof(g_seek_callbacks));
    (void)memset(&g_connection_callbacks, 0, sizeof(g_connection_callbacks));
    (void)memset(&g_ssap_callbacks, 0, sizeof(g_ssap_callbacks));
    g_seek_callbacks.sle_enable_cb = sle_enable_cb;
    g_seek_callbacks.seek_disable_cb = seek_disable_cb;
    g_seek_callbacks.seek_result_cb = seek_result_cb;
    g_connection_callbacks.connect_state_changed_cb = connection_changed_cb;
    g_connection_callbacks.pair_complete_cb = pair_complete_cb;
    g_connection_callbacks.auth_complete_cb = auth_complete_cb;
    g_ssap_callbacks.exchange_info_cb = exchange_info_cb;
    g_ssap_callbacks.find_structure_cb = find_service_cb;
    g_ssap_callbacks.ssapc_find_property_cbk = find_property_cb;
    g_ssap_callbacks.find_structure_cmp_cb = find_complete_cb;
    g_ssap_callbacks.write_cfm_cb = write_confirm_cb;
    (void)sle_announce_seek_register_callbacks(&g_seek_callbacks);
    (void)sle_connection_register_callbacks(&g_connection_callbacks);
    (void)ssapc_register_callbacks(&g_ssap_callbacks);
    errcode_t result = enable_sle();
    g_started = result == ERRCODE_SLE_SUCCESS;
    return g_started ? 0 : -1;
}

void sle_env_client_poll(void)
{
    if (g_connected && !g_service_ready && g_discovery_pending) {
        start_service_discovery(g_connection_id);
    }
}

bool sle_env_client_is_ready(void)
{
    return g_connected && g_service_ready;
}

int sle_env_client_send(const uint8_t *frame, size_t length)
{
    if (!sle_env_client_is_ready() || frame == NULL || length == 0U || length > ENV_MTU_SIZE) {
        return -1;
    }
    ssapc_write_param_t param = {0};
    param.handle = g_property_handle;
    param.type = SSAP_PROPERTY_TYPE_VALUE;
    param.data_len = (uint16_t)length;
    param.data = (uint8_t *)frame;
    return ssapc_write_req(g_client_id, g_connection_id, &param) == ERRCODE_SLE_SUCCESS ? 0 : -1;
}
