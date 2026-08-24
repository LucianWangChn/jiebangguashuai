from __future__ import annotations

import ssl
import threading
import time
import uuid
from typing import Any, Callable

import paho.mqtt.client as mqtt

from .config import GatewayConfig


def build_username(access_key: str, instance_id: str, timestamp_ms: int | None = None) -> str:
    timestamp = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    return f"accessKey={access_key}|timestamp={timestamp}|instanceId={instance_id}"


class ApplicationSubscriber:
    def __init__(
        self,
        config: GatewayConfig,
        on_property: Callable[[bytes, str], None],
        on_contract: Callable[[bytes, str], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        config.require_mqtt()
        self.config = config
        self.on_property = on_property
        self.on_contract = on_contract
        self.on_error = on_error or (lambda _message: None)
        self.property_topics = frozenset(config.property_topics)
        self.contract_topics = frozenset(config.contract_topics)
        self.connected = threading.Event()
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"jbg-gateway-{uuid.uuid4().hex[:12]}",
        )
        self._client.username_pw_set(
            build_username(config.app_access_key, config.instance_id),
            config.app_access_code,
        )
        self._client.tls_set_context(ssl.create_default_context())
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self, timeout: float = 10.0) -> None:
        self._client.connect(self.config.app_broker, port=8883, keepalive=60)
        self._client.loop_start()
        if not self.connected.wait(timeout):
            self.stop()
            raise TimeoutError("application-side MQTT connection timed out")

    def stop(self) -> None:
        try:
            self._client.disconnect()
        finally:
            self._client.loop_stop()
            self.connected.clear()

    def _on_connect(
        self,
        client: mqtt.Client,
        _userdata: Any,
        _flags: Any,
        reason_code: Any,
        _properties: Any = None,
    ) -> None:
        if not _reason_ok(reason_code):
            self.on_error(f"MQTTS connection failed: {reason_code}")
            return
        client.subscribe([(topic, 1) for topic in self.config.mqtt_topics])
        self.connected.set()

    def _on_disconnect(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        _disconnect_flags: Any,
        reason_code: Any,
        _properties: Any = None,
    ) -> None:
        self.connected.clear()
        if not _reason_ok(reason_code):
            self.on_error(f"MQTTS disconnected: {reason_code}")

    def _on_message(self, _client: mqtt.Client, _userdata: Any, message: Any) -> None:
        try:
            if message.topic in self.property_topics:
                self.on_property(message.payload, str(message.topic))
            elif message.topic in self.contract_topics:
                self.on_contract(message.payload, str(message.topic))
        except Exception as exc:  # The MQTT network loop must survive malformed messages.
            self.on_error(str(exc))


def _reason_ok(reason_code: Any) -> bool:
    text = str(reason_code)
    return text in ("0", "Success", "ReasonCode(0)", "Normal disconnection") or text.endswith(": 0")
