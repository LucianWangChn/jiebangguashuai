#include "device_codec.h"

#include <string.h>

#include "cJSON.h"

static cJSON *create_message_root(const device_runtime_t *runtime, const char *type,
    const device_message_header_t *header)
{
    cJSON *root = cJSON_CreateObject();
    if (root == NULL) {
        return NULL;
    }
    cJSON_AddStringToObject(root, "schema_version", DEVICE_SCHEMA_VERSION);
    cJSON_AddStringToObject(root, "type", type);
    cJSON_AddStringToObject(root, "device_id", runtime->device_id);
    cJSON_AddStringToObject(root, "boot_id", runtime->boot_id);
    cJSON_AddNumberToObject(root, "seq", (double)header->seq);
    cJSON_AddNumberToObject(root, "uptime_ms", (double)header->uptime_ms);
    return root;
}

static int print_json(cJSON *root, char *buffer, size_t buffer_size)
{
    if (root == NULL || buffer == NULL || buffer_size < 2U || buffer_size > 0x7fffffffU) {
        cJSON_Delete(root);
        return -1;
    }
    int ok = cJSON_PrintPreallocated(root, buffer, (int)buffer_size, 0);
    cJSON_Delete(root);
    return ok ? 0 : -1;
}

int device_codec_encode_state(device_runtime_t *runtime, uint64_t uptime_ms, char *buffer, size_t buffer_size,
    device_message_header_t *header)
{
    device_runtime_next_header(runtime, uptime_ms, header);
    cJSON *root = create_message_root(runtime, "state", header);
    cJSON *sensors = cJSON_CreateObject();
    cJSON *actuators = cJSON_CreateObject();
    cJSON *light = cJSON_CreateObject();
    cJSON *reported = cJSON_CreateObject();
    if (root == NULL || sensors == NULL || actuators == NULL || light == NULL || reported == NULL) {
        cJSON_Delete(root);
        cJSON_Delete(sensors);
        cJSON_Delete(actuators);
        cJSON_Delete(light);
        cJSON_Delete(reported);
        return -1;
    }

    cJSON_AddBoolToObject(sensors, "motion_detected", runtime->state.motion_detected);
    cJSON_AddBoolToObject(sensors, "is_bright", runtime->state.is_bright);
    cJSON_AddNumberToObject(sensors, "temperature_centi", (double)runtime->state.temperature_centi);
    cJSON_AddNumberToObject(sensors, "humidity_centi", (double)runtime->state.humidity_centi);
    cJSON_AddBoolToObject(sensors, "th_sensor_ok", runtime->state.th_sensor_ok);
    cJSON_AddStringToObject(reported, "power", device_power_text(runtime->state.light_power));
    cJSON_AddItemToObject(light, "reported", reported);
    cJSON_AddItemToObject(actuators, "light", light);
    cJSON_AddItemToObject(root, "sensors", sensors);
    cJSON_AddItemToObject(root, "actuators", actuators);
    cJSON_AddStringToObject(root, "control_mode", device_mode_text(runtime->state.control_mode));
    return print_json(root, buffer, buffer_size);
}

static const char *event_name(device_event_kind_t event_kind)
{
    switch (event_kind) {
        case DEVICE_EVENT_MOTION_CHANGED:
            return "motion_changed";
        case DEVICE_EVENT_BRIGHTNESS_CHANGED:
            return "brightness_changed";
        case DEVICE_EVENT_LIGHT_REPORTED_CHANGED:
            return "light_reported_changed";
        case DEVICE_EVENT_CONTROL_MODE_CHANGED:
            return "control_mode_changed";
        default:
            return "unknown";
    }
}

int device_codec_encode_event(device_runtime_t *runtime, const device_transition_t *transition,
    device_event_kind_t event_kind, uint64_t uptime_ms, char *buffer, size_t buffer_size,
    device_message_header_t *header)
{
    device_runtime_next_header(runtime, uptime_ms, header);
    cJSON *root = create_message_root(runtime, "event", header);
    cJSON *data = cJSON_CreateObject();
    if (root == NULL || data == NULL) {
        cJSON_Delete(root);
        cJSON_Delete(data);
        return -1;
    }
    cJSON_AddStringToObject(root, "name", event_name(event_kind));

    if (event_kind == DEVICE_EVENT_MOTION_CHANGED) {
        cJSON_AddBoolToObject(data, "from", transition->motion_from);
        cJSON_AddBoolToObject(data, "to", transition->motion_to);
    } else if (event_kind == DEVICE_EVENT_BRIGHTNESS_CHANGED) {
        cJSON_AddBoolToObject(data, "from", transition->brightness_from);
        cJSON_AddBoolToObject(data, "to", transition->brightness_to);
    } else if (event_kind == DEVICE_EVENT_LIGHT_REPORTED_CHANGED) {
        cJSON_AddStringToObject(data, "from", device_power_text(transition->light_from));
        cJSON_AddStringToObject(data, "to", device_power_text(transition->light_to));
    } else if (event_kind == DEVICE_EVENT_CONTROL_MODE_CHANGED) {
        cJSON_AddStringToObject(data, "from", device_mode_text(transition->mode_from));
        cJSON_AddStringToObject(data, "to", device_mode_text(transition->mode_to));
    }

    if (event_kind == DEVICE_EVENT_LIGHT_REPORTED_CHANGED || event_kind == DEVICE_EVENT_CONTROL_MODE_CHANGED) {
        cJSON *caused_by = cJSON_CreateObject();
        if (caused_by == NULL) {
            cJSON_Delete(root);
            cJSON_Delete(data);
            return -1;
        }
        if (transition->caused_by_command) {
            cJSON_AddStringToObject(caused_by, "request_id", transition->request_id);
        } else {
            cJSON_AddStringToObject(caused_by, "source", "LOCAL_AUTO");
        }
        cJSON_AddItemToObject(root, "caused_by", caused_by);
    }
    cJSON_AddItemToObject(root, "data", data);
    return print_json(root, buffer, buffer_size);
}

int device_codec_encode_command_result(const device_runtime_t *runtime, const device_command_result_t *result,
    char *buffer, size_t buffer_size)
{
    cJSON *root = create_message_root(runtime, "command_result", &result->header);
    if (root == NULL) {
        return -1;
    }
    cJSON_AddStringToObject(root, "request_id", result->request_id);
    cJSON_AddStringToObject(root, "command", result->command_name);
    cJSON_AddStringToObject(root, "status", result->status == DEVICE_RESULT_SUCCESS ? "SUCCESS" : "FAILED");
    if (result->status == DEVICE_RESULT_SUCCESS) {
        cJSON *reported = cJSON_CreateObject();
        if (reported == NULL) {
            cJSON_Delete(root);
            cJSON_Delete(reported);
            return -1;
        }
        if (strcmp(result->command_name, "set_control_mode") == 0) {
            cJSON_AddStringToObject(reported, "control_mode", device_mode_text(result->reported_mode));
        } else {
            cJSON *light = cJSON_CreateObject();
            if (light == NULL) {
                cJSON_Delete(root);
                cJSON_Delete(reported);
                return -1;
            }
            cJSON_AddStringToObject(light, "power", device_power_text(result->reported_power));
            cJSON_AddItemToObject(reported, "light", light);
        }
        cJSON_AddItemToObject(root, "reported", reported);
    } else {
        cJSON *error = cJSON_CreateObject();
        if (error == NULL) {
            cJSON_Delete(root);
            return -1;
        }
        cJSON_AddStringToObject(error, "code", result->error_code);
        cJSON_AddStringToObject(error, "message", result->error_message);
        cJSON_AddItemToObject(root, "error", error);
    }
    return print_json(root, buffer, buffer_size);
}
