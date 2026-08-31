set(MQTT_SRC_DIR ${ROOT_DIR}/open_source/mqtt/paho.mqtt.c/src)

set(COMMON_HEADERS
    ${CMAKE_CURRENT_SOURCE_DIR}
    ${CMAKE_CURRENT_SOURCE_DIR}/runtime
    ${CMAKE_CURRENT_SOURCE_DIR}/drivers
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity
)

set(ENV_NODE_SOURCES
    ${CMAKE_CURRENT_SOURCE_DIR}/app/env_node.c
    ${CMAKE_CURRENT_SOURCE_DIR}/runtime/env_wire_codec.c
    ${CMAKE_CURRENT_SOURCE_DIR}/drivers/aht20_sensor.c
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity/sle_env_client.c
)

set(ROOM_NODE_SOURCES
    ${CMAKE_CURRENT_SOURCE_DIR}/app/smart_room.c
    ${CMAKE_CURRENT_SOURCE_DIR}/runtime/device_runtime.c
    ${CMAKE_CURRENT_SOURCE_DIR}/runtime/device_codec.c
    ${CMAKE_CURRENT_SOURCE_DIR}/runtime/env_wire_codec.c
    ${CMAKE_CURRENT_SOURCE_DIR}/drivers/board_io.c
    ${CMAKE_CURRENT_SOURCE_DIR}/drivers/oled_display.c
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity/sle_gateway_server.c
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity/wifi_station.c
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity/iotda_time.c
    ${CMAKE_CURRENT_SOURCE_DIR}/connectivity/iotda_mqtt.c
    ${MQTT_SRC_DIR}/Base64.c
    ${MQTT_SRC_DIR}/Clients.c
    ${MQTT_SRC_DIR}/Heap.c
    ${MQTT_SRC_DIR}/LinkedList.c
    ${MQTT_SRC_DIR}/Log.c
    ${MQTT_SRC_DIR}/Messages.c
    ${MQTT_SRC_DIR}/MQTTClient.c
    ${MQTT_SRC_DIR}/MQTTPacket.c
    ${MQTT_SRC_DIR}/MQTTPacketOut.c
    ${MQTT_SRC_DIR}/MQTTPersistence.c
    ${MQTT_SRC_DIR}/MQTTPersistenceDefault.c
    ${MQTT_SRC_DIR}/MQTTProperties.c
    ${MQTT_SRC_DIR}/MQTTProtocolClient.c
    ${MQTT_SRC_DIR}/MQTTProtocolOut.c
    ${MQTT_SRC_DIR}/MQTTReasonCodes.c
    ${MQTT_SRC_DIR}/OsWrapper.c
    ${MQTT_SRC_DIR}/Proxy.c
    ${MQTT_SRC_DIR}/SHA1.c
    ${MQTT_SRC_DIR}/Socket.c
    ${MQTT_SRC_DIR}/SocketBuffer.c
    ${MQTT_SRC_DIR}/SSLSocket.c
    ${MQTT_SRC_DIR}/SSLSocket_mbedtls.c
    ${MQTT_SRC_DIR}/StackTrace.c
    ${MQTT_SRC_DIR}/Thread.c
    ${MQTT_SRC_DIR}/Tree.c
    ${MQTT_SRC_DIR}/utf-8.c
    ${MQTT_SRC_DIR}/WebSocket.c
    ${MQTT_SRC_DIR}/MQTTTime.c
)

set(ROOM_NODE_DEFINES
    IOT_LITEOS_ADAPT
    NO_PERSISTENCE
    COMPAT_CMSIS
    NOSTACKTRACE
    MBEDTLS
    MBEDTLS_USE_CRT
    HIGH_PERFORMANCE
)

if(CONFIG_WS63_PROFILE_ENV_NODE)
    set(ACTIVE_PROFILE_SOURCES ${ENV_NODE_SOURCES})
    set(ACTIVE_PROFILE_HEADERS ${COMMON_HEADERS})
    set(ACTIVE_PROFILE_DEFINES)
else()
    set(ACTIVE_PROFILE_SOURCES ${ROOM_NODE_SOURCES})
    set(ACTIVE_PROFILE_HEADERS
        ${COMMON_HEADERS}
        ${MQTT_SRC_DIR}
        ${ROOT_DIR}/open_source/cjson/cjson
    )
    set(ACTIVE_PROFILE_DEFINES ${ROOM_NODE_DEFINES})
endif()

set(SOURCES "${SOURCES}" ${ACTIVE_PROFILE_SOURCES} PARENT_SCOPE)
set(PUBLIC_HEADER "${PUBLIC_HEADER}" ${ACTIVE_PROFILE_HEADERS} PARENT_SCOPE)
set(PRIVATE_DEFINES "${PRIVATE_DEFINES}" ${ACTIVE_PROFILE_DEFINES} PARENT_SCOPE)
