#ifndef JBG_DEVICE_CODEC_H
#define JBG_DEVICE_CODEC_H

#include "device_runtime.h"

typedef enum {
    DEVICE_EVENT_MOTION_CHANGED = 0,
    DEVICE_EVENT_BRIGHTNESS_CHANGED = 1,
    DEVICE_EVENT_LIGHT_REPORTED_CHANGED = 2,
    DEVICE_EVENT_CONTROL_MODE_CHANGED = 3,
} device_event_kind_t;

int device_codec_encode_state(device_runtime_t *runtime, uint64_t uptime_ms, char *buffer, size_t buffer_size,
    device_message_header_t *header);
int device_codec_encode_event(device_runtime_t *runtime, const device_transition_t *transition,
    device_event_kind_t event_kind, uint64_t uptime_ms, char *buffer, size_t buffer_size,
    device_message_header_t *header);
int device_codec_encode_command_result(const device_runtime_t *runtime, const device_command_result_t *result,
    char *buffer, size_t buffer_size);

#endif
