#ifndef JBG_IOTDA_MQTT_H
#define JBG_IOTDA_MQTT_H

#include <stdbool.h>
#include <stdint.h>

#include "device_runtime.h"

typedef struct {
    device_command_t device_command;
    bool needs_iotda_response;
    char response_name[DEVICE_COMMAND_NAME_MAX];
} iotda_incoming_command_t;

int iotda_mqtt_start(void);
bool iotda_wifi_is_online(void);
bool iotda_mqtt_is_online(void);
bool iotda_mqtt_poll_command(iotda_incoming_command_t *command);

int iotda_mqtt_enqueue_state(const char *contract_json, const char *boot_id, uint64_t seq,
    bool motion_detected, device_power_t power);
int iotda_mqtt_enqueue_event(const char *contract_json, const char *boot_id, uint64_t seq);
int iotda_mqtt_enqueue_result(const char *contract_json, const char *boot_id,
    const iotda_incoming_command_t *incoming, const device_command_result_t *result);
int iotda_mqtt_enqueue_bridged_state(const char *contract_json, const char *boot_id, uint64_t seq);

#endif
