from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from iot_gateway.api import GatewayApiServer
from iot_gateway.config import (
    ENV_SCHEMA_VERSION,
    LIGHTING_SCHEMA_VERSION,
    DeviceRoute,
    GatewayConfig,
)
from iot_gateway.contract import ContractCodec, ContractError
from iot_gateway.env_contract import EnvContractCodec
from iot_gateway.mqtt import ApplicationSubscriber
from iot_gateway.routing import ContractSchemaRouter
from iot_gateway.runtime import GatewayRuntime


REPO_ROOT = Path(__file__).resolve().parents[2]


class _PassiveSubscriber:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.connected = threading.Event()

    def start(self) -> None:
        self.connected.set()

    def stop(self) -> None:
        self.connected.clear()


class _FakeExecutor:
    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []

    def execute(
        self, command: dict[str, Any], availability: str | None = None
    ) -> dict[str, Any]:
        self.commands.append(dict(command))
        if availability in ("STALE", "OFFLINE"):
            code = "STALE_STATE" if availability == "STALE" else "DEVICE_OFFLINE"
            return {
                "request_id": command["request_id"],
                "status": "FAILED",
                "error": {"code": code, "message": f"availability={availability}"},
            }
        if command["command"] == "set_light":
            reported = {"light": {"power": command["args"]["power"]}}
        else:
            reported = {"control_mode": command["args"]["mode"]}
        return {
            "request_id": command["request_id"],
            "status": "SUCCESS",
            "result": {"reported": reported},
        }


class GatewayRouteConfigTests(unittest.TestCase):
    def test_legacy_single_device_config_becomes_one_primary_route(self) -> None:
        config = _legacy_config()

        self.assertEqual(len(config.routes), 1)
        self.assertEqual(config.primary_route.logical_device_id, "room_node_01")
        self.assertEqual(config.primary_route.schema_version, LIGHTING_SCHEMA_VERSION)
        self.assertTrue(config.primary_route.command_enabled)
        self.assertEqual(config.property_topics, ("sensor_data",))
        self.assertEqual(config.contract_topics, ("device_contract",))

    def test_device_collection_loads_topics_and_explicit_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "cloud": {
                            "endpoint": "https://example.iotda.cn-north-4.myhuaweicloud.com",
                            "instance_id": "instance",
                        },
                        "devices": [
                            {
                                "primary": True,
                                "logical_device_id": "room_node_01",
                                "cloud_device_id": "cloud-room",
                                "product_id": "product-room",
                                "schema_version": LIGHTING_SCHEMA_VERSION,
                                "property_topic": "room_properties",
                                "contract_topic": "room_contract",
                                "command_enabled": True,
                            },
                            {
                                "logical_device_id": "env_node_01",
                                "cloud_device_id": "cloud-room",
                                "product_id": "product-room",
                                "schema_version": ENV_SCHEMA_VERSION,
                                "contract_topic": "env_contract",
                                "command_enabled": False,
                                "bridge_via_logical_device_id": "room_node_01",
                            },
                        ],
                        "runtime": {"control_owner": "agent"},
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict("os.environ", {}, clear=True):
                config = GatewayConfig.from_sources(path)

        env_route = config.route_for_logical("env_node_01")
        self.assertIsNotNone(env_route)
        self.assertTrue(env_route.is_bridge)  # type: ignore[union-attr]
        self.assertEqual(config.logical_device_id, "room_node_01")
        self.assertEqual(config.property_topics, ("room_properties",))
        self.assertEqual(
            config.contract_topics, ("env_contract", "room_contract")
        )
        self.assertEqual(
            config.mqtt_topics,
            ("env_contract", "room_contract", "room_properties"),
        )

    def test_bridge_requires_existing_source_with_same_cloud_envelope(self) -> None:
        with self.assertRaisesRegex(ValueError, "references unknown"):
            _config(
                (
                    _room_route(),
                    _env_route(bridge="missing_node"),
                )
            )
        with self.assertRaisesRegex(ValueError, "must use the cloud envelope"):
            _config(
                (
                    _room_route(),
                    _env_route(cloud_device_id="cloud-env", bridge="room_node_01"),
                )
            )

    def test_shared_cloud_envelope_requires_explicit_direct_owner_bridge(self) -> None:
        with self.assertRaisesRegex(ValueError, "shared cloud envelope"):
            _config(
                (
                    _room_route(),
                    _env_route(),
                )
            )

        chained_bridge = DeviceRoute(
            logical_device_id="env_node_02",
            cloud_device_id="cloud-room",
            product_id="product-room",
            service_id="smarthome",
            schema_version=ENV_SCHEMA_VERSION,
            contract_topic="device_contract",
            bridge_via_logical_device_id="env_node_01",
        )
        with self.assertRaisesRegex(ValueError, "direct owner room_node_01"):
            _config(
                (
                    _room_route(),
                    _env_route(bridge="room_node_01"),
                    chained_bridge,
                )
            )

    def test_bridge_route_cannot_enable_cloud_commands(self) -> None:
        command_bridge = DeviceRoute(
            logical_device_id="bridge_light",
            cloud_device_id="cloud-room",
            product_id="product-room",
            service_id="smarthome",
            schema_version=LIGHTING_SCHEMA_VERSION,
            contract_topic="device_contract",
            command_enabled=True,
            bridge_via_logical_device_id="room_node_01",
        )
        with self.assertRaisesRegex(ValueError, "cannot enable cloud commands"):
            _config((_room_route(), command_bridge))


class ContractSchemaRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.lighting_codec = ContractCodec(
            REPO_ROOT / "book/contracts/device-contract.schema.json"
        )
        self.env_codec = EnvContractCodec(
            REPO_ROOT / "book/contracts/env-sensing-contract.schema.json"
        )

    def test_room_cloud_envelope_can_carry_env_only_with_explicit_bridge(self) -> None:
        bridge_config = _config((_room_route(), _env_route(bridge="room_node_01")))
        router = ContractSchemaRouter(
            bridge_config, self.lighting_codec, self.env_codec
        )
        routed = router.parse_contract_message(
            _envelope("cloud-room", _env_state(1))
        )
        self.assertEqual(routed.logical_device_id, "env_node_01")
        self.assertTrue(routed.route.is_bridge)
        with self.assertRaisesRegex(ContractError, "cloud envelope"):
            router.parse_contract_message(
                json.dumps({"content": _env_state(2)})
            )

        direct_config = _config(
            (_room_route(), _env_route(cloud_device_id="cloud-env"))
        )
        direct_router = ContractSchemaRouter(
            direct_config, self.lighting_codec, self.env_codec
        )
        with self.assertRaisesRegex(ContractError, "cloud envelope"):
            direct_router.parse_contract_message(
                _envelope("cloud-room", _env_state(1))
            )

    def test_schema_version_must_match_the_explicit_logical_route(self) -> None:
        config = _config((_room_route(), _env_route(bridge="room_node_01")))
        router = ContractSchemaRouter(config, self.lighting_codec, self.env_codec)
        wrong = _env_state(1)
        wrong["device_id"] = "room_node_01"

        with self.assertRaisesRegex(ContractError, "is not configured"):
            router.parse_contract_message(_envelope("cloud-room", wrong))


class ApplicationSubscriberRoutingTests(unittest.TestCase):
    def test_subscribes_and_dispatches_all_configured_route_topics(self) -> None:
        env_route = replace(
            _env_route(bridge="room_node_01"), contract_topic="env_contract"
        )
        config = _config((_room_route(), env_route))
        properties: list[bytes] = []
        contracts: list[bytes] = []
        client = Mock()
        with patch("iot_gateway.mqtt.mqtt.Client", return_value=client):
            subscriber = ApplicationSubscriber(
                config,
                lambda payload, _topic: properties.append(payload),
                lambda payload, _topic: contracts.append(payload),
            )

        subscriber._on_connect(client, None, None, "Success")
        client.subscribe.assert_called_once_with(
            [
                ("device_contract", 1),
                ("env_contract", 1),
                ("sensor_data", 1),
            ]
        )
        subscriber._on_message(
            client, None, SimpleNamespace(topic="sensor_data", payload=b"property")
        )
        subscriber._on_message(
            client, None, SimpleNamespace(topic="env_contract", payload=b"env")
        )
        subscriber._on_message(
            client, None, SimpleNamespace(topic="unknown", payload=b"ignored")
        )

        self.assertEqual(properties, [b"property"])
        self.assertEqual(contracts, [b"env"])


class GatewayRuntimeRoutingTests(unittest.TestCase):
    def test_runtime_partitions_states_and_keeps_primary_state_alias(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="agent")
            runtime._on_contract(_envelope("cloud-room", _room_state(1)))
            runtime._on_contract(_envelope("cloud-room", _env_state(1)))

            room = runtime.snapshot("room_node_01")
            env = runtime.snapshot("env_node_01")
            self.assertEqual(room["device"]["schema_version"], LIGHTING_SCHEMA_VERSION)
            self.assertEqual(env["device"]["schema_version"], ENV_SCHEMA_VERSION)
            self.assertEqual(env["device"]["sensors"]["temperature"], 24.6)
            self.assertEqual(runtime.state.snapshot(), room)
            self.assertEqual(
                set(runtime.public_status()["snapshots"]),
                {"room_node_01", "env_node_01"},
            )

    def test_env_state_never_enters_lighting_presence_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="presence_policy")
            runtime._on_contract(_envelope("cloud-room", _env_state(1)))
            self.assertTrue(runtime._observations.empty())

            runtime._on_contract(_envelope("cloud-room", _room_state(1)))
            observation = runtime._observations.get_nowait()
            self.assertEqual(observation["logical_device_id"], "room_node_01")

    def test_secondary_direct_lighting_route_updates_without_entering_primary_policy(self) -> None:
        secondary = DeviceRoute(
            logical_device_id="room_node_02",
            cloud_device_id="cloud-room-2",
            product_id="product-room",
            service_id="smarthome",
            schema_version=LIGHTING_SCHEMA_VERSION,
            property_topic="sensor_data_2",
            contract_topic="device_contract_2",
            command_enabled=True,
        )
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(
                Path(temporary),
                control_owner="presence_policy",
                routes=(_room_route(), secondary),
            )
            property_report = json.dumps(
                {
                    "device_id": "cloud-room-2",
                    "services": [
                        {
                            "service_id": "smarthome",
                            "properties": {"power": "ON", "presence": True},
                        }
                    ],
                }
            ).encode("utf-8")
            runtime._on_property(property_report, topic="sensor_data_2")

            status = runtime.public_status()
            self.assertEqual(
                status["last_properties_by_device"]["room_node_02"]["power"],
                "ON",
            )
            self.assertEqual(status["last_power"], "")
            self.assertTrue(runtime._observations.empty())

            secondary_state = _room_state(1)
            secondary_state["device_id"] = "room_node_02"
            secondary_state["boot_id"] = "room-2-boot"
            runtime._on_contract(
                _envelope("cloud-room-2", secondary_state),
                topic="device_contract_2",
            )

            snapshot = runtime.snapshot("room_node_02")
            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot["device"]["device_id"], "room_node_02")
            self.assertTrue(runtime._observations.empty())

    def test_wrong_bridge_envelope_is_recorded_and_not_ingested(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="agent")
            runtime._on_contract(_envelope("cloud-other", _env_state(1)))

            self.assertIsNone(runtime.snapshot("env_node_01"))
            self.assertEqual(runtime._status["contract_violation_count"], 1)
            self.assertIn("cloud envelope", runtime._status["last_contract_violation"])

    def test_contract_topic_must_match_the_selected_route(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="agent")
            runtime._on_contract(
                _envelope("cloud-room", _env_state(1)), topic="wrong_contract"
            )

            self.assertIsNone(runtime.snapshot("env_node_01"))
            self.assertEqual(runtime._status["contract_violation_count"], 1)
            self.assertIn("contract topic", runtime._status["last_contract_violation"])


class GatewayApiRoutingTests(unittest.TestCase):
    def test_state_routes_by_logical_id_and_env_rejects_lighting_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="agent")
            runtime._on_contract(_envelope("cloud-room", _room_state(1)))
            runtime._on_contract(_envelope("cloud-room", _env_state(1)))
            executor = _FakeExecutor()
            server = GatewayApiServer(runtime, executor, port=0)  # type: ignore[arg-type]
            server.start()
            try:
                status, env = _json_request(
                    server, "GET", "/v1/devices/env_node_01/state"
                )
                self.assertEqual(status, 200)
                self.assertEqual(env["device"]["schema_version"], ENV_SCHEMA_VERSION)

                status, result = _json_request(
                    server,
                    "POST",
                    "/v1/commands",
                    _lighting_command("room_node_01", "room-command"),
                )
                self.assertEqual(status, 200)
                self.assertEqual(result["status"], "SUCCESS")
                self.assertEqual(len(executor.commands), 1)

                status, error = _json_request(
                    server,
                    "POST",
                    "/v1/commands",
                    _lighting_command("env_node_01", "env-command"),
                )
                self.assertEqual(status, 400)
                self.assertIn("read-only", error["error"])
                self.assertEqual(len(executor.commands), 1)
            finally:
                server.stop()

    def test_env_sse_uses_env_codec_and_device_partition(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary), control_owner="agent")
            executor = _FakeExecutor()
            server = GatewayApiServer(
                runtime,
                executor,  # type: ignore[arg-type]
                port=0,
                sse_heartbeat_seconds=0.1,
            )
            server.start()
            connection = http.client.HTTPConnection(*server.address, timeout=2)
            try:
                connection.request(
                    "GET",
                    "/v1/devices/env_node_01/events",
                    headers={"Accept": "text/event-stream"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                runtime._on_contract(_envelope("cloud-room", _env_event(1)))
                received = _read_sse_event(response)
                self.assertEqual(received["event"], "temperature_changed")
                self.assertEqual(received["data"]["device_id"], "env_node_01")
                self.assertEqual(
                    received["data"]["schema_version"], ENV_SCHEMA_VERSION
                )
            finally:
                connection.close()
                server.stop()


def _runtime(
    root: Path,
    control_owner: str,
    routes: tuple[DeviceRoute, ...] | None = None,
) -> GatewayRuntime:
    config = _config(
        routes or (_room_route(), _env_route(bridge="room_node_01")),
        control_owner=control_owner,
    )
    lighting_codec = ContractCodec(
        REPO_ROOT / "book/contracts/device-contract.schema.json"
    )
    env_codec = EnvContractCodec(
        REPO_ROOT / "book/contracts/env-sensing-contract.schema.json"
    )
    with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
        return GatewayRuntime(
            config,
            lighting_codec,
            _FakeExecutor(),  # type: ignore[arg-type]
            root,
            env_codec=env_codec,
        )


def _legacy_config() -> GatewayConfig:
    return GatewayConfig(
        endpoint="https://example.invalid",
        project_id="project",
        iam_endpoint="https://iam.invalid",
        iam_domain="domain",
        iam_user="user",
        iam_password="password",
        instance_id="instance",
        app_broker="broker.invalid",
        app_access_key="key",
        app_access_code="code",
        cloud_device_id="cloud-room",
        logical_device_id="room_node_01",
        product_id="product-room",
        control_owner="agent",
    )


def _config(
    routes: tuple[DeviceRoute, ...], control_owner: str = "agent"
) -> GatewayConfig:
    primary = routes[0]
    return GatewayConfig(
        endpoint="https://example.invalid",
        project_id="project",
        iam_endpoint="https://iam.invalid",
        iam_domain="domain",
        iam_user="user",
        iam_password="password",
        instance_id="instance",
        app_broker="broker.invalid",
        app_access_key="key",
        app_access_code="code",
        cloud_device_id=primary.cloud_device_id,
        logical_device_id=primary.logical_device_id,
        product_id=primary.product_id,
        service_id=primary.service_id,
        property_topic=primary.property_topic,
        contract_topic=primary.contract_topic,
        stale_after_seconds=15,
        control_owner=control_owner,
        routes=routes,
    )


def _room_route() -> DeviceRoute:
    return DeviceRoute(
        logical_device_id="room_node_01",
        cloud_device_id="cloud-room",
        product_id="product-room",
        service_id="smarthome",
        schema_version=LIGHTING_SCHEMA_VERSION,
        property_topic="sensor_data",
        contract_topic="device_contract",
        command_enabled=True,
        primary=True,
    )


def _env_route(
    cloud_device_id: str = "cloud-room", bridge: str = ""
) -> DeviceRoute:
    return DeviceRoute(
        logical_device_id="env_node_01",
        cloud_device_id=cloud_device_id,
        product_id="product-room",
        service_id="smarthome",
        schema_version=ENV_SCHEMA_VERSION,
        property_topic="",
        contract_topic="device_contract",
        command_enabled=False,
        bridge_via_logical_device_id=bridge,
    )


def _envelope(cloud_device_id: str, payload: dict[str, Any]) -> bytes:
    return json.dumps(
        {"device_id": cloud_device_id, "content": payload},
        separators=(",", ":"),
    ).encode("utf-8")


def _room_state(seq: int) -> dict[str, Any]:
    return {
        "schema_version": LIGHTING_SCHEMA_VERSION,
        "type": "state",
        "device_id": "room_node_01",
        "boot_id": "room-boot",
        "seq": seq,
        "uptime_ms": seq * 100,
        "sensors": {"motion_detected": False, "is_bright": True},
        "actuators": {"light": {"reported": {"power": "OFF"}}},
        "control_mode": "AUTO",
    }


def _env_state(seq: int) -> dict[str, Any]:
    return {
        "schema_version": ENV_SCHEMA_VERSION,
        "type": "state",
        "device_id": "env_node_01",
        "boot_id": "env-boot",
        "seq": seq,
        "uptime_ms": seq * 100,
        "sensors": {"temperature": 24.6, "humidity": 55.2},
    }


def _env_event(seq: int) -> dict[str, Any]:
    return {
        "schema_version": ENV_SCHEMA_VERSION,
        "type": "event",
        "device_id": "env_node_01",
        "boot_id": "env-boot",
        "seq": seq,
        "uptime_ms": seq * 100,
        "name": "temperature_changed",
        "data": {"from": 24.0, "to": 24.6},
    }


def _lighting_command(device_id: str, request_id: str) -> dict[str, Any]:
    return {
        "schema_version": LIGHTING_SCHEMA_VERSION,
        "type": "command",
        "request_id": request_id,
        "device_id": device_id,
        "command": "set_light",
        "args": {"power": "ON"},
    }


def _json_request(
    server: GatewayApiServer,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    connection = http.client.HTTPConnection(*server.address, timeout=2)
    encoded = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"} if encoded is not None else {}
    try:
        connection.request(method, path, body=encoded, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


def _read_sse_event(response: http.client.HTTPResponse) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    while True:
        raw = response.readline()
        if not raw:
            raise AssertionError("SSE connection closed before event")
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith(":"):
            continue
        if not line:
            if fields:
                return fields
            continue
        name, separator, value = line.partition(":")
        if separator:
            value = value.lstrip(" ")
            fields[name] = json.loads(value) if name == "data" else value
