#ifndef JBG_OLED_DISPLAY_H
#define JBG_OLED_DISPLAY_H

#include <stdbool.h>
#include <stdint.h>

#include "device_runtime.h"

int oled_display_init(void);
void oled_display_render(const device_state_t *state, bool wifi_online, bool mqtt_online, uint64_t seq);

#endif
