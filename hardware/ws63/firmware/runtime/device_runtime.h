#ifndef JBG_DEVICE_RUNTIME_H
#define JBG_DEVICE_RUNTIME_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define DEVICE_SCHEMA_VERSION "0.1-rc1"
#define DEVICE_BOOT_ID_MAX 24
#define DEVICE_ID_MAX 64
#define DEVICE_REQUEST_ID_MAX 96
#define DEVICE_COMMAND_NAME_MAX 32
#define DEVICE_COMMAND_ARG_MAX 16
#define DEVICE_IDEMPOTENCY_CACHE_SIZE 8

typedef enum {
    DEVICE_POWER_OFF = 0,
    DEVICE_POWER_ON = 1,
} device_power_t;

typedef enum {
    DEVICE_MODE_AUTO = 0,
    DEVICE_MODE_REMOTE = 1,
} device_control_mode_t;

typedef enum {
    DEVICE_COMMAND_SET_LIGHT = 0,
    DEVICE_COMMAND_SET_CONTROL_MODE = 1,
    DEVICE_COMMAND_UNSUPPORTED = 2,
} device_command_kind_t;

typedef enum {
    DEVICE_RESULT_SUCCESS = 0,
    DEVICE_RESULT_FAILED = 1,
} device_result_status_t;

typedef struct {
    uint64_t seq;
    uint64_t uptime_ms;
} device_message_header_t;

typedef struct {
    bool motion_detected;
    bool is_bright;
    device_power_t light_power;
    device_control_mode_t control_mode;
    int16_t temperature_centi;
    int16_t humidity_centi;
    bool th_sensor_ok;
} device_state_t;

typedef struct {
    char request_id[DEVICE_REQUEST_ID_MAX];
    char command_name[DEVICE_COMMAND_NAME_MAX];
    char argument[DEVICE_COMMAND_ARG_MAX];
    device_command_kind_t kind;
    bool target_matches;
} device_command_t;

typedef struct {
    char request_id[DEVICE_REQUEST_ID_MAX];
    char command_name[DEVICE_COMMAND_NAME_MAX];
    device_result_status_t status;
    char error_code[DEVICE_COMMAND_NAME_MAX];
    char error_message[128];
    device_power_t reported_power;
    device_control_mode_t reported_mode;
    device_message_header_t header;
    bool replayed;
} device_command_result_t;

typedef struct {
    bool motion_changed;
    bool motion_from;
    bool motion_to;
    bool brightness_changed;
    bool brightness_from;
    bool brightness_to;
    bool light_changed;
    device_power_t light_from;
    device_power_t light_to;
    bool mode_changed;
    device_control_mode_t mode_from;
    device_control_mode_t mode_to;
    bool caused_by_command;
    char request_id[DEVICE_REQUEST_ID_MAX];
} device_transition_t;

typedef int (*device_light_apply_fn)(device_power_t power, void *context);

typedef struct {
    bool used;
    bool target_matches;
    char request_id[DEVICE_REQUEST_ID_MAX];
    char command_name[DEVICE_COMMAND_NAME_MAX];
    char argument[DEVICE_COMMAND_ARG_MAX];
    device_command_result_t result;
} device_idempotency_entry_t;

typedef struct {
    char device_id[DEVICE_ID_MAX];
    char boot_id[DEVICE_BOOT_ID_MAX];
    device_state_t state;
    uint64_t next_seq;
    size_t next_cache_slot;
    device_idempotency_entry_t cache[DEVICE_IDEMPOTENCY_CACHE_SIZE];
} device_runtime_t;

void device_runtime_init(device_runtime_t *runtime, const char *device_id, const char *boot_id,
    bool motion_detected, bool is_bright);
void device_runtime_next_header(device_runtime_t *runtime, uint64_t uptime_ms, device_message_header_t *header);
bool device_runtime_update_inputs(device_runtime_t *runtime, bool motion_detected, bool is_bright,
    device_light_apply_fn apply_light, void *apply_context, device_transition_t *transition);
bool device_runtime_update_environment(device_runtime_t *runtime, int16_t temperature_centi,
    int16_t humidity_centi, bool sensor_ok);
void device_runtime_execute_command(device_runtime_t *runtime, const device_command_t *command, uint64_t uptime_ms,
    device_light_apply_fn apply_light, void *apply_context, device_transition_t *transition,
    device_command_result_t *result);

const char *device_power_text(device_power_t power);
const char *device_mode_text(device_control_mode_t mode);

#endif
