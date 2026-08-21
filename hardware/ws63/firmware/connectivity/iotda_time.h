#ifndef JBG_IOTDA_TIME_H
#define JBG_IOTDA_TIME_H

#include <stdbool.h>

void iotda_time_seed_from_build(void);
bool iotda_time_sync_ntp(const char *server);
bool iotda_time_auth_timestamp(char output[11]);

#endif
