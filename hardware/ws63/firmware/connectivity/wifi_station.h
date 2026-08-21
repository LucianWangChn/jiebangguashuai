#ifndef JBG_WIFI_STATION_H
#define JBG_WIFI_STATION_H

#include <stdbool.h>
#include <stdint.h>

int wifi_station_connect(const char *ssid, const char *password, uint32_t timeout_ms);
bool wifi_station_is_online(void);

#endif
