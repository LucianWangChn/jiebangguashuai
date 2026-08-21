#ifndef JBG_BOARD_IO_H
#define JBG_BOARD_IO_H

#include <stdbool.h>

#include "device_runtime.h"

int board_io_init(void);
void board_io_self_test(void);
void board_io_read_inputs(bool *motion_detected, bool *is_bright);
int board_io_apply_light(device_power_t power, void *context);

#endif
