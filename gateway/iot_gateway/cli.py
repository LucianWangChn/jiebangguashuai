from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from .api import GatewayApiServer
from .cloud import ensure_cloud_configuration, load_capability_patch
from .command import CommandExecutor, CommandLedger, make_command
from .config import CONTROL_OWNERS, GatewayConfig
from .contract import ContractCodec
from .env_contract import EnvContractCodec
from .iotda import IoTDAClient, reported_properties
from .mqtt import ApplicationSubscriber
from .routing import ContractSchemaRouter
from .runtime import GatewayRuntime
from .service_records import ServiceRecordStore


GATEWAY_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = GATEWAY_ROOT.parent
DEFAULT_LOCAL_ROOT = REPO_ROOT / ".local" / "gateway"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WS63 Huawei IoTDA Gateway")
    parser.add_argument("--config", default=str(DEFAULT_LOCAL_ROOT / "config.json"))
    subparsers = parser.add_subparsers(dest="action", required=True)

    subparsers.add_parser("doctor", help="check configuration, device status and shadow")
    cloud = subparsers.add_parser("sync-cloud", help="plan or apply product/routing changes")
    cloud.add_argument("--apply", action="store_true")

    listen = subparsers.add_parser("listen", help="listen to both application MQTT topics")
    listen.add_argument("--seconds", type=float, default=20)

    command = subparsers.add_parser("command", help="execute one Device Contract command")
    command.add_argument("name", choices=("set_light", "set_control_mode"))
    command.add_argument("value", choices=("ON", "OFF", "AUTO", "REMOTE"))
    command.add_argument("--request-id", default="")

    subparsers.add_parser("verify", help="verify REMOTE, ON, OFF and restore AUTO")

    serve = subparsers.add_parser("serve", help="run Agent HTTP API with selected control owner")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--duration", type=float, default=0)
    serve.add_argument("--control-owner", choices=CONTROL_OWNERS, default=None)
    serve.add_argument("--no-restore-auto", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = GatewayConfig.from_sources(args.config)
        if args.action == "serve" and args.control_owner is not None:
            config = replace(config, control_owner=args.control_owner)
        if (
            args.action == "serve"
            and config.control_owner == "agent"
            and args.no_restore_auto
        ):
            raise ValueError("--no-restore-auto is not allowed when control_owner=agent")
        if args.action == "doctor":
            return _doctor(config)
        if args.action == "sync-cloud":
            return _sync_cloud(config, args.apply)
        if args.action == "listen":
            return _listen(config, args.seconds)
        if args.action == "command":
            return _command(config, args.name, args.value, args.request_id)
        if args.action == "verify":
            return _verify(config)
        if args.action == "serve":
            return _serve(
                config,
                args.host,
                args.port,
                args.duration,
                restore_auto=not args.no_restore_auto,
            )
        raise ValueError(f"unknown action: {args.action}")
    except (ValueError, RuntimeError, TimeoutError) as exc:
        _emit({"ok": False, "error": str(exc)})
        return 1


def _components(config: GatewayConfig) -> tuple[ContractCodec, IoTDAClient, CommandExecutor]:
    config.require_device()
    codec = ContractCodec(REPO_ROOT / "book" / "contracts" / "device-contract.schema.json")
    client = IoTDAClient(config)
    ledger = CommandLedger(DEFAULT_LOCAL_ROOT / "command-ledger.json")
    return codec, client, CommandExecutor(client, config, ledger)


def _doctor(config: GatewayConfig) -> int:
    config.require_device()
    config.require_mqtt()
    client = IoTDAClient(config)
    device = client.get_device(config.cloud_device_id)
    shadow = client.get_shadow(config.cloud_device_id)
    _emit(
        {
            "ok": True,
            "config": config.redacted(),
            "device": {
                "device_id": device.get("device_id"),
                "device_name": device.get("device_name"),
                "status": device.get("status"),
                "product_id": device.get("product_id"),
            },
            "reported": reported_properties(shadow, config.service_id),
        }
    )
    return 0


def _sync_cloud(config: GatewayConfig, apply: bool) -> int:
    config.require_device()
    client = IoTDAClient(config)
    patch = load_capability_patch(GATEWAY_ROOT / "cloud" / "smarthome-capabilities.json")
    result = ensure_cloud_configuration(client, config, patch, apply)
    result["ok"] = True
    _emit(result)
    return 0


def _listen(config: GatewayConfig, seconds: float) -> int:
    config.require_device()
    codec = ContractCodec(REPO_ROOT / "book" / "contracts" / "device-contract.schema.json")
    env_codec = EnvContractCodec(
        REPO_ROOT / "book" / "contracts" / "env-sensing-contract.schema.json"
    )
    contracts = ContractSchemaRouter(config, codec, env_codec)
    messages: list[dict[str, Any]] = []
    topic_counts = {topic: 0 for topic in config.mqtt_topics}

    def record(item: dict[str, Any]) -> None:
        messages.append(item)
        topic = str(item["topic"])
        topic_counts[topic] = topic_counts.get(topic, 0) + 1
        if len(messages) <= 10:
            _emit(item)

    def on_property(payload: bytes, topic: str) -> None:
        report = codec.parse_property_report(payload)
        route = config.match_property_route(report.cloud_device_id, report.service_id)
        if route is not None and route.property_topic == topic:
            item = {
                "topic": route.property_topic,
                "device_id": report.cloud_device_id,
                "logical_device_id": route.logical_device_id,
                "service_id": report.service_id,
                "properties": report.properties,
            }
            record(item)

    def on_contract(payload: bytes, topic: str) -> None:
        routed = contracts.parse_contract_message(payload)
        if routed.route.contract_topic != topic:
            raise ValueError(
                f"contract topic {topic!r} does not match route for "
                f"{routed.logical_device_id!r}"
            )
        item = {
            "topic": routed.route.contract_topic,
            "device_id": routed.cloud_device_id,
            "logical_device_id": routed.logical_device_id,
            "contract": routed.payload,
        }
        record(item)

    subscriber = ApplicationSubscriber(config, on_property, on_contract, lambda value: _emit({"error": value}))
    subscriber.start()
    try:
        time.sleep(seconds)
    finally:
        subscriber.stop()
    both_topics = all(topic_counts.get(topic, 0) > 0 for topic in topic_counts)
    _emit({"ok": both_topics, "messages": len(messages), "topic_counts": topic_counts})
    return 0 if both_topics else 2


def _command(config: GatewayConfig, name: str, value: str, request_id: str) -> int:
    _codec, _client, executor = _components(config)
    args = {"power": value} if name == "set_light" else {"mode": value}
    command = make_command(
        config.logical_device_id,
        request_id or f"cli-{uuid.uuid4().hex}",
        name,
        args,
    )
    result = executor.execute(command)
    _emit(result)
    return 0 if result.get("status") == "SUCCESS" else 3


def _verify(config: GatewayConfig) -> int:
    _codec, client, executor = _components(config)
    device = client.get_device(config.cloud_device_id)
    if device.get("status") != "ONLINE":
        raise RuntimeError(f"device is not ONLINE: {device.get('status')}")
    sequence = (
        ("set_control_mode", {"mode": "REMOTE"}),
        ("set_light", {"power": "ON"}),
        ("set_light", {"power": "OFF"}),
        ("set_control_mode", {"mode": "AUTO"}),
    )
    results: list[dict[str, Any]] = []
    for name, command_args in sequence:
        result = executor.execute(
            make_command(
                config.logical_device_id,
                f"verify-{uuid.uuid4().hex}",
                name,
                command_args,
            )
        )
        results.append({"command": name, "args": command_args, "result": result})
        if result.get("status") != "SUCCESS":
            _emit({"ok": False, "results": results})
            return 4
    final_shadow = reported_properties(client.get_shadow(config.cloud_device_id), config.service_id)
    evidence = {
        "ok": final_shadow.get("power") == "OFF",
        "device_status": device.get("status"),
        "results": results,
        "final_shadow": final_shadow,
        "finished_at": _utc_now(),
    }
    _write_json(DEFAULT_LOCAL_ROOT / "evidence" / "roundtrip.json", evidence)
    _emit(evidence)
    return 0 if evidence["ok"] else 5


def _serve(
    config: GatewayConfig,
    host: str,
    port: int,
    duration: float,
    restore_auto: bool,
) -> int:
    codec, _client, executor = _components(config)
    env_codec = EnvContractCodec(
        REPO_ROOT / "book" / "contracts" / "env-sensing-contract.schema.json"
    )
    runtime = GatewayRuntime(
        config, codec, executor, DEFAULT_LOCAL_ROOT, env_codec=env_codec
    )
    api = GatewayApiServer(
        runtime,
        executor,
        host=host,
        port=port,
        bearer_token=os.getenv("GATEWAY_API_TOKEN", "").strip(),
        service_record_store=ServiceRecordStore(DEFAULT_LOCAL_ROOT / "service-tasks.sqlite3"),
    )
    stop_file = DEFAULT_LOCAL_ROOT / "stop.request"
    if stop_file.exists():
        stop_file.unlink()
    runtime_started = False
    interrupted = False
    serve_error: BaseException | None = None
    try:
        runtime.start()
        runtime_started = True
        api.start()
        _emit(
            {
                "ok": True,
                "gateway": f"http://{api.address[0]}:{api.address[1]}",
                "control_owner": config.control_owner,
            }
        )
        deadline = time.monotonic() + duration if duration > 0 else None
        while not runtime.stop_event.wait(0.5):
            runtime.refresh_connection_status()
            if stop_file.exists() or (deadline is not None and time.monotonic() >= deadline):
                break
    except KeyboardInterrupt:
        interrupted = True
    except BaseException as exc:
        serve_error = exc
    finally:
        cleanup_errors: list[str] = []
        try:
            api.stop()
        except BaseException as exc:
            cleanup_errors.append(f"API stop failed: {type(exc).__name__}: {exc}")
        # Runtime cleanup is independent of API cleanup. In particular, an
        # HTTP shutdown exception must never skip the final AUTO restoration.
        if runtime_started:
            try:
                runtime.stop(restore_auto=restore_auto)
            except BaseException as exc:
                cleanup_errors.append(f"runtime stop failed: {type(exc).__name__}: {exc}")
        if cleanup_errors:
            if serve_error is not None:
                cleanup_errors.insert(
                    0, f"serve failed: {type(serve_error).__name__}: {serve_error}"
                )
            raise RuntimeError("; ".join(cleanup_errors)) from serve_error
    if serve_error is not None:
        raise serve_error
    if interrupted:
        _emit({"ok": True, "stopped": "keyboard_interrupt"})
    return 0


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


if __name__ == "__main__":
    raise SystemExit(main())
