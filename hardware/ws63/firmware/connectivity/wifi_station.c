#include "wifi_station.h"

#include <stdlib.h>
#include <string.h>

#include "lwip/netifapi.h"
#include "generated_runtime_config.h"
#include "soc_osal.h"
#include "wifi_device.h"

#define WIFI_SCAN_LIMIT 64U
#define WIFI_WAIT_STEP_MS 100U

typedef enum {
    WIFI_STEP_IDLE = 0,
    WIFI_STEP_SCANNING,
    WIFI_STEP_SCAN_DONE,
    WIFI_STEP_CONNECTING,
    WIFI_STEP_LINKED,
    WIFI_STEP_FAILED,
} wifi_step_t;

static volatile wifi_step_t g_step = WIFI_STEP_IDLE;
static bool g_callback_registered;

static void scan_changed(int32_t state, int32_t size)
{
    (void)state;
    (void)size;
    g_step = WIFI_STEP_SCAN_DONE;
}

static void connection_changed(int32_t state, const wifi_linked_info_stru *info, int32_t reason_code)
{
    (void)info;
    (void)reason_code;
    g_step = state == WIFI_STATE_AVALIABLE ? WIFI_STEP_LINKED : WIFI_STEP_FAILED;
}

static const wifi_event_stru g_wifi_events = {
    .wifi_event_connection_changed = connection_changed,
    .wifi_event_scan_state_changed = scan_changed,
};

static bool wait_for_step(wifi_step_t wanted, uint32_t timeout_ms)
{
    uint32_t elapsed = 0;
    while (elapsed < timeout_ms) {
        if (g_step == wanted) {
            return true;
        }
        if (g_step == WIFI_STEP_FAILED) {
            return false;
        }
        osal_msleep(WIFI_WAIT_STEP_MS);
        elapsed += WIFI_WAIT_STEP_MS;
    }
    return false;
}

static int find_network(const char *ssid, const char *password, wifi_sta_config_stru *config)
{
    uint32_t count = WIFI_SCAN_LIMIT;
    wifi_scan_info_stru *results = osal_kmalloc(sizeof(*results) * WIFI_SCAN_LIMIT, OSAL_GFP_ATOMIC);
    if (results == NULL) {
        return -1;
    }
    (void)memset(results, 0, sizeof(*results) * WIFI_SCAN_LIMIT);
    if (wifi_sta_get_scan_info(results, &count) != ERRCODE_SUCC) {
        osal_kfree(results);
        return -1;
    }

    int status = -1;
    size_t ssid_length = strlen(ssid);
    size_t password_length = strlen(password);
    for (uint32_t i = 0; i < count; i++) {
        if (ssid_length == strlen((const char *)results[i].ssid) &&
            memcmp(ssid, results[i].ssid, ssid_length) == 0) {
            (void)memset(config, 0, sizeof(*config));
            (void)memcpy(config->ssid, ssid, ssid_length);
            (void)memcpy(config->bssid, results[i].bssid, WIFI_MAC_LEN);
            (void)memcpy(config->pre_shared_key, password, password_length);
            config->security_type = results[i].security_type;
            config->ip_type = 1;
            status = 0;
            break;
        }
    }
    osal_kfree(results);
    return status;
}

static bool wait_for_ip(uint32_t timeout_ms)
{
    uint32_t elapsed = 0;
    struct netif *network = netifapi_netif_find("wlan0");
    if (network == NULL || netifapi_dhcp_start(network) != ERR_OK) {
        return false;
    }
    while (elapsed < timeout_ms) {
        if (!ip_addr_isany(&network->ip_addr)) {
            return true;
        }
        osal_msleep(WIFI_WAIT_STEP_MS);
        elapsed += WIFI_WAIT_STEP_MS;
    }
    return false;
}

static int configure_enterprise_auth(void)
{
#if JBG_WIFI_EAP_METHOD_PEAP
    if (JBG_WIFI_IDENTITY[0] == '\0' ||
        uapi_wifi_sta_ent_set_eap_method(EXT_WIFI_EAP_METHOD_PEAP) != ERRCODE_SUCC ||
        uapi_wifi_sta_ent_set_identity(JBG_WIFI_IDENTITY, strlen(JBG_WIFI_IDENTITY)) != ERRCODE_SUCC) {
        return -1;
    }
#endif
    return 0;
}

bool wifi_station_is_online(void)
{
    wifi_linked_info_stru link = {0};
    struct netif *network = netifapi_netif_find("wlan0");
    return network != NULL && !ip_addr_isany(&network->ip_addr) &&
        wifi_sta_get_ap_info(&link) == ERRCODE_SUCC && link.conn_state == WIFI_CONNECTED;
}

int wifi_station_connect(const char *ssid, const char *password, uint32_t timeout_ms)
{
    if (wifi_station_is_online()) {
        return 0;
    }
    if (ssid == NULL || password == NULL || ssid[0] == '\0' ||
        strlen(ssid) >= WIFI_MAX_SSID_LEN || strlen(password) >= WIFI_MAX_KEY_LEN) {
        return -1;
    }

    uint32_t elapsed = 0;
    while (wifi_is_wifi_inited() == 0 && elapsed < timeout_ms) {
        osal_msleep(WIFI_WAIT_STEP_MS);
        elapsed += WIFI_WAIT_STEP_MS;
    }
    if (wifi_is_wifi_inited() == 0) {
        return -1;
    }
    if (!g_callback_registered) {
        if (wifi_register_event_cb(&g_wifi_events) != ERRCODE_SUCC) {
            return -1;
        }
        g_callback_registered = true;
    }
    if (wifi_is_sta_enabled() == 0 && wifi_sta_enable() != ERRCODE_SUCC) {
        return -1;
    }

    g_step = WIFI_STEP_SCANNING;
    if (wifi_sta_scan() != ERRCODE_SUCC || !wait_for_step(WIFI_STEP_SCAN_DONE, timeout_ms)) {
        g_step = WIFI_STEP_IDLE;
        return -1;
    }

    wifi_sta_config_stru config = {0};
    if (find_network(ssid, password, &config) != 0) {
        g_step = WIFI_STEP_IDLE;
        return -1;
    }
    if (configure_enterprise_auth() != 0) {
        g_step = WIFI_STEP_IDLE;
        return -1;
    }
    g_step = WIFI_STEP_CONNECTING;
    if (wifi_sta_connect(&config) != ERRCODE_SUCC || !wait_for_step(WIFI_STEP_LINKED, timeout_ms)) {
        (void)wifi_sta_disconnect();
        g_step = WIFI_STEP_IDLE;
        return -1;
    }
    if (!wait_for_ip(timeout_ms)) {
        (void)wifi_sta_disconnect();
        g_step = WIFI_STEP_IDLE;
        return -1;
    }
    (void)wifi_sta_set_reconnect_policy(1, 5, 5, 10);
    return 0;
}
