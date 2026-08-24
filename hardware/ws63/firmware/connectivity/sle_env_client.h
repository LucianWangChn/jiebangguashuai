#ifndef JBG_SLE_ENV_CLIENT_H
#define JBG_SLE_ENV_CLIENT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

int sle_env_client_start(void);
void sle_env_client_poll(void);
bool sle_env_client_is_ready(void);
int sle_env_client_send(const uint8_t *frame, size_t length);

#endif
