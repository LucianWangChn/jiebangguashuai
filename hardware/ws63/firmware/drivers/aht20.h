#ifndef AHT20_H
#define AHT20_H

#include <stdint.h>

typedef struct {
    int32_t temperature_milli_c;
    uint32_t humidity_milli_pct;
} aht20_reading_t;

int aht20_init(void);
int aht20_read(aht20_reading_t *out);

int32_t aht20_temperature_milli_c(uint32_t raw_temperature);
int32_t aht20_humidity_milli_pct(uint32_t raw_humidity);

#endif
