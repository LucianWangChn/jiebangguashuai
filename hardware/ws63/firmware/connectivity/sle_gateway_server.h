#ifndef JBG_SLE_GATEWAY_SERVER_H
#define JBG_SLE_GATEWAY_SERVER_H

#include <stdbool.h>
#include <stdint.h>

#include "env_wire_codec.h"

int sle_gateway_server_start(void);
bool sle_gateway_server_is_linked(void);
bool sle_gateway_server_poll(env_wire_sample_t *sample);
bool sle_gateway_server_poll_nb(env_wire_sample_t *sample);
uint32_t sle_gateway_server_queued(void);
uint32_t sle_gateway_server_dropped_frames(void);

#endif
