#include "iotda_time.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "generated_runtime_config.h"
#include "lwip/netdb.h"
#include "lwip/sockets.h"

#define NTP_PACKET_SIZE 48U
#define NTP_UNIX_OFFSET 2208988800UL
#define MIN_VALID_UTC_EPOCH 1704067200UL

static bool set_utc_epoch(uint32_t epoch)
{
    struct timeval value = {
        .tv_sec = (time_t)epoch,
        .tv_usec = 0,
    };
    return settimeofday(&value, NULL) == 0;
}

void iotda_time_seed_from_build(void)
{
    time_t current = time(NULL);
    if (current < (time_t)MIN_VALID_UTC_EPOCH) {
        (void)set_utc_epoch((uint32_t)JBG_BUILD_UTC_EPOCH);
    }
}

bool iotda_time_sync_ntp(const char *server)
{
    struct addrinfo hints = {0};
    struct addrinfo *addresses = NULL;
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    if (getaddrinfo(server, "123", &hints, &addresses) != 0 || addresses == NULL) {
        return false;
    }

    int socket_fd = socket(addresses->ai_family, addresses->ai_socktype, addresses->ai_protocol);
    if (socket_fd < 0) {
        freeaddrinfo(addresses);
        return false;
    }
    struct timeval timeout = {.tv_sec = 3, .tv_usec = 0};
    (void)setsockopt(socket_fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));

    uint8_t packet[NTP_PACKET_SIZE] = {0};
    packet[0] = 0x1b;
    int sent = sendto(socket_fd, packet, sizeof(packet), 0, addresses->ai_addr, addresses->ai_addrlen);
    int received = -1;
    if (sent == (int)sizeof(packet)) {
        received = recvfrom(socket_fd, packet, sizeof(packet), 0, NULL, NULL);
    }
    lwip_close(socket_fd);
    freeaddrinfo(addresses);
    if (received < (int)NTP_PACKET_SIZE) {
        return false;
    }

    uint32_t ntp_seconds = ((uint32_t)packet[40] << 24U) | ((uint32_t)packet[41] << 16U) |
        ((uint32_t)packet[42] << 8U) | (uint32_t)packet[43];
    if (ntp_seconds <= NTP_UNIX_OFFSET) {
        return false;
    }
    uint32_t unix_epoch = ntp_seconds - NTP_UNIX_OFFSET;
    return unix_epoch >= MIN_VALID_UTC_EPOCH && set_utc_epoch(unix_epoch);
}

bool iotda_time_auth_timestamp(char output[11])
{
    time_t now = time(NULL);
    struct tm utc = {0};
    if (now < (time_t)MIN_VALID_UTC_EPOCH || gmtime_r(&now, &utc) == NULL) {
        return false;
    }
    return strftime(output, 11U, "%Y%m%d%H", &utc) == 10U;
}
