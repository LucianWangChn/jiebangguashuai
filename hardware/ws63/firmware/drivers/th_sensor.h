#ifndef JBG_TH_SENSOR_H
#define JBG_TH_SENSOR_H

#include <stdbool.h>
#include <stdint.h>

int th_sensor_init(void);
int th_sensor_read(int16_t *temperature_centi, int16_t *humidity_centi);

#endif
