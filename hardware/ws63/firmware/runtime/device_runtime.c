#include "device_runtime.h"

#include <stdio.h>
#include <string.h>

static void copy_text(char *destination, size_t destination_size, const char *source)
{
    if (destination_size == 0) {
        return;
    }
    if (source == NULL) {
        source = "";
    }
    (void)snprintf(destination, destination_size, "%s", source);
}

static device_power_t auto_power(bool motion_detected, bool is_bright)
{
    return (motion_detected && !is_bright) ? DEVICE_POWER_ON : DEVICE_POWER_OFF;
}

static void clear_transition(device_transition_t *transition)
{
    (void)memset(transition, 0, sizeof(*transition));
}

static bool command_signature_matches(const device_idempotency_entry_t *entry, const device_command_t *command)
{
    return entry->target_matches == command->target_matches &&
        strcmp(entry->command_name, command->command_name) == 0 &&
        strcmp(entry->argument, command->argument) == 0;
}

static device_idempotency_entry_t *find_cached(device_runtime_t *runtime, const char *request_id)
{
    for (size_t i = 0; i < DEVICE_IDEMPOTENCY_CACHE_SIZE; i++) {
        if (runtime->cache[i].used && strcmp(runtime->cache[i].request_id, request_id) == 0) {
            return &runtime->cache[i];
        }
    }
    return NULL;
}

static void store_cached(device_runtime_t *runtime, const device_command_t *command,
    const device_command_result_t *result)
{
    device_idempotency_entry_t *entry = &runtime->cache[runtime->next_cache_slot];
    (void)memset(entry, 0, sizeof(*entry));
    entry->used = true;
    entry->target_matches = command->target_matches;
    copy_text(entry->request_id, sizeof(entry->request_id), command->request_id);
    copy_text(entry->command_name, sizeof(entry->command_name), command->command_name);
    copy_text(entry->argument, sizeof(entry->argument), command->argument);
    entry->result = *result;
    runtime->next_cache_slot = (runtime->next_cache_slot + 1U) % DEVICE_IDEMPOTENCY_CACHE_SIZE;
}

static void set_failed(device_command_result_t *result, const char *code, const char *message)
{
    result->status = DEVICE_RESULT_FAILED;
    copy_text(result->error_code, sizeof(result->error_code), code);
    copy_text(result->error_message, sizeof(result->error_message), message);
}

static void record_light_change(device_transition_t *transition, device_power_t from, device_power_t to,
    const char *request_id)
{
    if (from == to) {
        return;
    }
    transition->light_changed = true;
    transition->light_from = from;
    transition->light_to = to;
    if (request_id != NULL && request_id[0] != '\0') {
        transition->caused_by_command = true;
        copy_text(transition->request_id, sizeof(transition->request_id), request_id);
    }
}

void device_runtime_init(device_runtime_t *runtime, const char *device_id, const char *boot_id,
    bool motion_detected, bool is_bright)
{
    (void)memset(runtime, 0, sizeof(*runtime));
    copy_text(runtime->device_id, sizeof(runtime->device_id), device_id);
    copy_text(runtime->boot_id, sizeof(runtime->boot_id), boot_id);
    runtime->state.motion_detected = motion_detected;
    runtime->state.is_bright = is_bright;
    runtime->state.control_mode = DEVICE_MODE_AUTO;
    runtime->state.light_power = auto_power(motion_detected, is_bright);
    runtime->next_seq = 1;
}

void device_runtime_next_header(device_runtime_t *runtime, uint64_t uptime_ms, device_message_header_t *header)
{
    header->seq = runtime->next_seq++;
    header->uptime_ms = uptime_ms;
}

bool device_runtime_update_inputs(device_runtime_t *runtime, bool motion_detected, bool is_bright,
    device_light_apply_fn apply_light, void *apply_context, device_transition_t *transition)
{
    clear_transition(transition);
    if (runtime->state.motion_detected != motion_detected) {
        transition->motion_changed = true;
        transition->motion_from = runtime->state.motion_detected;
        transition->motion_to = motion_detected;
        runtime->state.motion_detected = motion_detected;
    }
    if (runtime->state.is_bright != is_bright) {
        transition->brightness_changed = true;
        transition->brightness_from = runtime->state.is_bright;
        transition->brightness_to = is_bright;
        runtime->state.is_bright = is_bright;
    }

    if ((transition->motion_changed || transition->brightness_changed) &&
        runtime->state.control_mode == DEVICE_MODE_AUTO) {
        device_power_t desired = auto_power(motion_detected, is_bright);
        device_power_t previous = runtime->state.light_power;
        if (desired != previous && apply_light != NULL && apply_light(desired, apply_context) == 0) {
            runtime->state.light_power = desired;
            record_light_change(transition, previous, desired, NULL);
        }
    }
    return transition->motion_changed || transition->brightness_changed || transition->light_changed;
}

bool device_runtime_update_environment(device_runtime_t *runtime, int16_t temperature_centi,
    int16_t humidity_centi, bool sensor_ok)
{
    bool changed = runtime->state.th_sensor_ok != sensor_ok ||
        runtime->state.temperature_centi != temperature_centi ||
        runtime->state.humidity_centi != humidity_centi;
    runtime->state.temperature_centi = temperature_centi;
    runtime->state.humidity_centi = humidity_centi;
    runtime->state.th_sensor_ok = sensor_ok;
    return changed;
}

void device_runtime_execute_command(device_runtime_t *runtime, const device_command_t *command, uint64_t uptime_ms,
    device_light_apply_fn apply_light, void *apply_context, device_transition_t *transition,
    device_command_result_t *result)
{
    clear_transition(transition);
    (void)memset(result, 0, sizeof(*result));
    copy_text(result->request_id, sizeof(result->request_id), command->request_id);
    copy_text(result->command_name, sizeof(result->command_name), command->command_name);
    result->status = DEVICE_RESULT_SUCCESS;
    result->reported_power = runtime->state.light_power;
    result->reported_mode = runtime->state.control_mode;

    device_idempotency_entry_t *cached = find_cached(runtime, command->request_id);
    if (cached != NULL) {
        if (command_signature_matches(cached, command)) {
            *result = cached->result;
            result->replayed = true;
            return;
        }
        set_failed(result, "REQUEST_ID_CONFLICT", "request_id was already used for different command content");
        device_runtime_next_header(runtime, uptime_ms, &result->header);
        return;
    }

    if (!command->target_matches) {
        set_failed(result, "UNKNOWN_DEVICE", "command target does not match this device");
    } else if (command->kind == DEVICE_COMMAND_SET_LIGHT) {
        device_power_t desired = DEVICE_POWER_OFF;
        if (strcmp(command->argument, "ON") == 0) {
            desired = DEVICE_POWER_ON;
        } else if (strcmp(command->argument, "OFF") != 0) {
            set_failed(result, "INVALID_ARGUMENT", "set_light requires args.power=ON or OFF");
        }
        if (result->status == DEVICE_RESULT_SUCCESS && runtime->state.control_mode != DEVICE_MODE_REMOTE) {
            set_failed(result, "MODE_CONFLICT", "set_light is not allowed while control_mode=AUTO");
        } else if (result->status == DEVICE_RESULT_SUCCESS && desired != runtime->state.light_power) {
            device_power_t previous = runtime->state.light_power;
            if (apply_light == NULL || apply_light(desired, apply_context) != 0) {
                set_failed(result, "ACTUATOR_ERROR", "failed to set the RGB light output");
            } else {
                runtime->state.light_power = desired;
                record_light_change(transition, previous, desired, command->request_id);
            }
        }
    } else if (command->kind == DEVICE_COMMAND_SET_CONTROL_MODE) {
        device_control_mode_t desired_mode = DEVICE_MODE_AUTO;
        if (strcmp(command->argument, "AUTO") == 0) {
            desired_mode = DEVICE_MODE_AUTO;
        } else if (strcmp(command->argument, "REMOTE") == 0) {
            desired_mode = DEVICE_MODE_REMOTE;
        } else {
            set_failed(result, "INVALID_ARGUMENT", "set_control_mode requires args.mode=AUTO or REMOTE");
        }

        if (result->status == DEVICE_RESULT_SUCCESS && desired_mode != runtime->state.control_mode) {
            device_power_t desired_power = runtime->state.light_power;
            if (desired_mode == DEVICE_MODE_AUTO) {
                desired_power = auto_power(runtime->state.motion_detected, runtime->state.is_bright);
            }
            if (desired_power != runtime->state.light_power &&
                (apply_light == NULL || apply_light(desired_power, apply_context) != 0)) {
                set_failed(result, "ACTUATOR_ERROR", "failed to apply AUTO light output");
            } else {
                device_control_mode_t previous_mode = runtime->state.control_mode;
                device_power_t previous_power = runtime->state.light_power;
                runtime->state.control_mode = desired_mode;
                runtime->state.light_power = desired_power;
                transition->mode_changed = true;
                transition->mode_from = previous_mode;
                transition->mode_to = desired_mode;
                transition->caused_by_command = true;
                copy_text(transition->request_id, sizeof(transition->request_id), command->request_id);
                record_light_change(transition, previous_power, desired_power, command->request_id);
            }
        }
    } else {
        set_failed(result, "UNSUPPORTED_COMMAND", "command is not supported by Device Contract v0.1-rc1");
    }

    result->reported_power = runtime->state.light_power;
    result->reported_mode = runtime->state.control_mode;
    device_runtime_next_header(runtime, uptime_ms, &result->header);
    store_cached(runtime, command, result);
}

const char *device_power_text(device_power_t power)
{
    return power == DEVICE_POWER_ON ? "ON" : "OFF";
}

const char *device_mode_text(device_control_mode_t mode)
{
    return mode == DEVICE_MODE_REMOTE ? "REMOTE" : "AUTO";
}
