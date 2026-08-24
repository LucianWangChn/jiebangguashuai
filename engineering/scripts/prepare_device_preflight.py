from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]


def load_document(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_sha256(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def resolve_input(value: str | Path | None) -> Path | None:
    if value is None:
        return None
    path = Path(value)
    return path if path.is_absolute() else REPO_ROOT / path


def path_label(value: str | Path | None) -> str | None:
    if value is None:
        return None
    return Path(value).as_posix()


def input_ref(value: str | Path | None, absent_status: str = "MISSING") -> dict[str, Any]:
    path = resolve_input(value)
    if path is None:
        return {"path": None, "sha256": None, "status": absent_status}
    if not path.is_file():
        return {"path": path_label(value), "sha256": None, "status": "MISSING"}
    return {
        "path": path_label(value),
        "sha256": sha256_file(path),
        "status": "PRESENT",
    }


def fact(value: Any, fallback_source: str) -> dict[str, Any]:
    if isinstance(value, dict):
        result = {
            "value": value.get("value"),
            "status": str(value.get("status", "UNKNOWN")),
            "source": str(value.get("source") or fallback_source),
        }
        if "note" in value:
            result["note"] = str(value.get("note") or "")
        return result
    return {"value": value, "status": "UNKNOWN", "source": fallback_source}


def unknown_fact(source: str) -> dict[str, Any]:
    return {"value": None, "status": "UNKNOWN", "source": source}


def _block(blockers: list[dict[str, str]], code: str, detail: str) -> None:
    blockers.append({"code": code, "detail": detail})


def _build_evidence(
    manifest: dict[str, Any], build_result: dict[str, Any] | None
) -> tuple[str | None, str | None, bool | None, str]:
    artifact = manifest.get("firmware", {}).get("last_verified_artifact")
    artifact = artifact if isinstance(artifact, dict) else {}
    if build_result is None:
        return (
            str(artifact.get("build_id")) if artifact.get("build_id") else None,
            str(artifact.get("sha256")) if artifact.get("sha256") else None,
            None,
            "PARTIAL" if artifact.get("sha256") else "UNKNOWN",
        )
    map_validation = build_result.get("map_validation")
    map_valid_value = map_validation.get("valid") if isinstance(map_validation, dict) else None
    map_valid = map_valid_value if isinstance(map_valid_value, bool) else None
    build_ok = build_result.get("result") == "BUILD_SUCCESS"
    sha256 = build_result.get("firmware_sha256")
    build_id = build_result.get("run_id")
    status = "VERIFIED_BUILD_E1" if build_ok and sha256 and map_valid is True else "PARTIAL"
    return (
        str(build_id) if build_id else None,
        str(sha256) if sha256 else None,
        map_valid,
        status,
    )


def _unresolved_components(manifest: dict[str, Any]) -> list[str]:
    unresolved: list[str] = []
    hardware = manifest.get("hardware", {})
    for collection, prefix in (("sensors", "sensor"), ("actuators", "actuator"), ("displays", "display")):
        for item in hardware.get(collection, []):
            if isinstance(item, dict) and item.get("status") != "VERIFIED":
                unresolved.append(f"{prefix}:{item.get('id', 'unknown')}")
    for collection, prefix in (("buses", "bus"), ("pins", "pin")):
        for item in hardware.get(collection, []):
            if not isinstance(item, dict):
                continue
            status = str(item.get("status", "UNKNOWN"))
            if status != "VERIFIED":
                unresolved.append(f"{prefix}:{item.get('id', 'unknown')}")
    return sorted(set(unresolved))


def build_device_preflight(
    task_path: str | Path,
    manifest_path: str | Path,
    build_result_path: str | Path | None = None,
    device_config_path: str | Path | None = None,
    peer_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    task_file = resolve_input(task_path)
    manifest_file = resolve_input(manifest_path)
    if task_file is None or not task_file.is_file():
        raise FileNotFoundError(f"task not found: {task_path}")
    if manifest_file is None or not manifest_file.is_file():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    task = load_document(task_file)
    manifest = load_document(manifest_file)
    if not isinstance(task, dict) or not isinstance(manifest, dict):
        raise ValueError("task and manifest must be objects")

    blockers: list[dict[str, str]] = []
    source = path_label(manifest_path) or "manifest"
    identity = manifest.get("identity", {})
    logical_device_id = fact(identity.get("logical_device_id"), source)
    asset_id = fact(identity.get("asset_id"), source)
    board_family = fact(identity.get("board_family"), source)
    board_model = fact(identity.get("board_model"), source)
    hardware_revision = fact(identity.get("hardware_revision"), source)
    binding_status = str(identity.get("binding_status", "UNKNOWN"))
    task_target = str(task.get("target_device", ""))
    if logical_device_id.get("value") != task_target:
        _block(
            blockers,
            "TARGET_MANIFEST_MISMATCH",
            "EngineeringTask target_device does not match the draft Manifest logical_device_id.",
        )
    if (
        logical_device_id.get("status") != "VERIFIED"
        or logical_device_id.get("value") is None
    ):
        _block(
            blockers,
            "LOGICAL_DEVICE_ID_UNVERIFIED",
            "The target logical_device_id is not VERIFIED.",
        )

    if asset_id.get("status") != "VERIFIED" or asset_id.get("value") is None:
        _block(blockers, "ASSET_ID_UNKNOWN", "The physical asset_id is not VERIFIED.")
    if binding_status != "BOUND":
        _block(blockers, "DEVICE_UNBOUND", "The target Manifest is not physically BOUND.")
    if board_family.get("status") != "VERIFIED" or board_family.get("value") is None:
        _block(
            blockers,
            "BOARD_FAMILY_UNVERIFIED",
            "The target board family is not VERIFIED.",
        )
    if board_model.get("status") != "VERIFIED" or board_model.get("value") is None:
        _block(
            blockers,
            "BOARD_MODEL_UNVERIFIED",
            "The exact board model is not VERIFIED from physical identity evidence.",
        )
    if (
        hardware_revision.get("status") != "VERIFIED"
        or hardware_revision.get("value") is None
    ):
        _block(
            blockers,
            "HARDWARE_REVISION_UNVERIFIED",
            "The target hardware revision is not VERIFIED.",
        )

    unresolved_components = _unresolved_components(manifest)
    if unresolved_components:
        _block(
            blockers,
            "HARDWARE_BINDING_UNVERIFIED",
            "Sensor, actuator, display, bus or pin facts remain unverified: "
            + ", ".join(unresolved_components),
        )

    build_ref = input_ref(build_result_path, absent_status="MISSING")
    build_result: dict[str, Any] | None = None
    if build_ref["status"] == "PRESENT":
        try:
            loaded = load_document(resolve_input(build_result_path))
            if not isinstance(loaded, dict):
                raise ValueError("build result must be an object")
            build_result = loaded
        except (OSError, ValueError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
            _block(blockers, "BUILD_RESULT_INVALID", str(exc))

    profile = fact(manifest.get("firmware", {}).get("build_profile"), source)
    expected_boot_marker = fact(
        manifest.get("firmware", {}).get("expected_boot_marker"), source
    )
    build_id, firmware_sha256, map_valid, build_status = _build_evidence(
        manifest, build_result
    )
    if build_result is not None:
        result_profile = str(build_result.get("profile", ""))
        if result_profile != str(profile.get("value") or ""):
            _block(
                blockers,
                "BUILD_PROFILE_MISMATCH",
                "The build result profile does not match the target Manifest build_profile.",
            )
        manifest_artifact = manifest.get("firmware", {}).get("last_verified_artifact")
        if isinstance(manifest_artifact, dict) and manifest_artifact.get("sha256"):
            if str(manifest_artifact["sha256"]) != str(firmware_sha256 or ""):
                _block(
                    blockers,
                    "FIRMWARE_HASH_MISMATCH",
                    "The build result firmware hash does not match the Manifest artifact hash.",
                )
    if not firmware_sha256:
        _block(blockers, "FIRMWARE_HASH_UNKNOWN", "No build-level firmware SHA-256 is available.")
    if build_status != "VERIFIED_BUILD_E1":
        _block(
            blockers,
            "BUILD_MAP_EVIDENCE_MISSING",
            "A structured BUILD_SUCCESS result with map_validation.valid=true is required.",
        )
    if expected_boot_marker.get("value") is None or expected_boot_marker.get("status") == "UNKNOWN":
        _block(
            blockers,
            "BOOT_MARKER_UNKNOWN",
            "The expected boot marker must be known before requesting R4 authorization.",
        )

    serial_port = unknown_fact("No target-matched device config was supplied")
    pnp_id_regex = unknown_fact("No target-matched device config was supplied")
    config_ref = input_ref(device_config_path, absent_status="MISSING")
    if config_ref["status"] == "PRESENT":
        try:
            config = load_document(resolve_input(device_config_path))
            if not isinstance(config, dict):
                raise ValueError("device config must be an object")
            config_logical_id = str(config.get("logical_device_id", ""))
            config_asset_id = str(config.get("asset_id", config.get("device_id", "")))
            if config_logical_id != str(logical_device_id.get("value") or ""):
                _block(
                    blockers,
                    "DEVICE_CONFIG_TARGET_MISMATCH",
                    "The supplied device config belongs to a different logical_device_id.",
                )
            elif asset_id.get("value") and config_asset_id != str(asset_id["value"]):
                _block(
                    blockers,
                    "DEVICE_CONFIG_ASSET_MISMATCH",
                    "The supplied device config asset_id does not match the Manifest asset_id.",
                )
            else:
                serial = config.get("serial", {})
                port = serial.get("port")
                regex = serial.get("expected_pnp_id_regex")
                serial_port = {
                    "value": str(port) if port else None,
                    "status": "PARTIAL" if port else "UNKNOWN",
                    "source": path_label(device_config_path) or "device config",
                }
                pnp_id_regex = {
                    "value": str(regex) if regex else None,
                    "status": "PARTIAL" if regex else "UNKNOWN",
                    "source": path_label(device_config_path) or "device config",
                }
        except (OSError, ValueError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
            _block(blockers, "DEVICE_CONFIG_INVALID", str(exc))
    if serial_port.get("value") is None:
        _block(
            blockers,
            "SERIAL_PORT_UNKNOWN",
            "No target-specific serial port is bound; no PnP query was attempted.",
        )
    if pnp_id_regex.get("value") is None:
        _block(
            blockers,
            "PNP_IDENTITY_RULE_UNKNOWN",
            "No target-specific PnP identity rule is available.",
        )

    topology = manifest.get("topology", {})
    mode = fact(topology.get("mode"), source).get("value")
    peer_required = mode == "SLE_BRIDGE"
    peer_logical_id: str | None = None
    if peer_required:
        for link in topology.get("links", []):
            if isinstance(link, dict) and link.get("transport") == "SLE":
                peer_logical_id = str(link.get("peer_logical_device_id") or "") or None
                break
    peer_binding_status = "NOT_APPLICABLE" if not peer_required else "UNKNOWN"
    peer_status = "NOT_APPLICABLE" if not peer_required else "UNKNOWN"
    peer_ref = input_ref(
        peer_manifest_path, absent_status="NOT_APPLICABLE" if not peer_required else "MISSING"
    )
    if peer_required:
        if not peer_logical_id:
            _block(
                blockers,
                "SLE_PEER_ID_UNKNOWN",
                "SLE_BRIDGE requires an explicit peer logical_device_id.",
            )
        elif peer_ref["status"] != "PRESENT":
            _block(
                blockers,
                "SLE_PEER_MANIFEST_MISSING",
                "SLE_BRIDGE requires the peer active Manifest for identity binding.",
            )
        else:
            try:
                peer_manifest = load_document(resolve_input(peer_manifest_path))
                peer_identity = peer_manifest.get("identity", {})
                observed_peer_identity = fact(
                    peer_identity.get("logical_device_id"),
                    path_label(peer_manifest_path) or "peer manifest",
                )
                observed_peer_id = observed_peer_identity.get("value")
                peer_binding_status = str(peer_identity.get("binding_status", "UNKNOWN"))
                if observed_peer_id != peer_logical_id:
                    _block(
                        blockers,
                        "SLE_PEER_ID_MISMATCH",
                        "The supplied peer Manifest does not match the target SLE link.",
                    )
                elif observed_peer_identity.get("status") != "VERIFIED":
                    _block(
                        blockers,
                        "SLE_PEER_ID_UNVERIFIED",
                        "The SLE peer logical_device_id is not VERIFIED.",
                    )
                elif peer_binding_status != "BOUND":
                    _block(
                        blockers,
                        "SLE_PEER_UNBOUND",
                        "The SLE peer Manifest is not physically BOUND.",
                    )
                else:
                    peer_status = "PARTIAL"
                    _block(
                        blockers,
                        "SLE_PEER_RUNTIME_UNVERIFIED",
                        "A BOUND peer identity does not prove the target SLE bridge role, firmware and protocol are deployed.",
                    )
            except (OSError, ValueError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
                _block(blockers, "SLE_PEER_MANIFEST_INVALID", str(exc))

    live_checks = [
        "BOOT_MARKER",
        "BURN_TOOL_AVAILABLE",
        "FIRMWARE_FILE_SHA256",
        "MANUAL_RESET_CONFIRMATION",
        "PNP_IDENTITY",
        "PORT_AVAILABLE",
    ]
    if peer_required:
        live_checks.append("SLE_PAIRING_AND_LINK")

    blockers = sorted(blockers, key=lambda item: (item["code"], item["detail"]))
    preflight: dict[str, Any] = {
        "schema_version": "1.0",
        "kind": "device_deployment_preflight",
        "task_id": str(task.get("task_id", "")),
        "risk": "R4_FLASH_OR_PHYSICAL",
        "apply": False,
        "status": "READY_FOR_AUTHORIZATION" if not blockers else "BLOCKED",
        "inputs": {
            "task": input_ref(task_path),
            "manifest": input_ref(manifest_path),
            "build_result": build_ref,
            "device_config": config_ref,
            "peer_manifest": peer_ref,
        },
        "target": {
            "logical_device_id": logical_device_id,
            "asset_id": asset_id,
            "binding_status": binding_status,
            "board_family": board_family,
            "board_model": board_model,
            "hardware_revision": hardware_revision,
        },
        "firmware": {
            "profile": profile,
            "build_id": build_id,
            "sha256": firmware_sha256,
            "build_status": build_status,
            "map_valid": map_valid,
            "expected_boot_marker": expected_boot_marker,
            "flashed": False,
        },
        "physical_binding": {
            "serial_port": serial_port,
            "pnp_id_regex": pnp_id_regex,
            "unresolved_components": unresolved_components,
        },
        "peer_binding": {
            "required": peer_required,
            "logical_device_id": peer_logical_id,
            "binding_status": peer_binding_status,
            "status": peer_status,
        },
        "authorization": {
            "required": True,
            "status": "NOT_GRANTED",
            "bound_preflight_id": None,
        },
        "live_checks_required": sorted(live_checks),
        "external_actions": {
            "cloud_read": False,
            "cloud_write": False,
            "serial_access": False,
            "pnp_query": False,
            "burn_tool": False,
            "workflow": False,
            "flash": False,
            "reset": False,
        },
        "blockers": blockers,
    }
    preflight["preflight_id"] = f"sha256:{canonical_sha256(preflight)}"
    return preflight


def write_output(document: dict[str, Any], destination: str | None) -> None:
    if not destination or destination == "-":
        print(json.dumps(document, ensure_ascii=False, indent=2))
        return
    path = Path(destination)
    if path.suffix.lower() in {".yaml", ".yml"}:
        text = yaml.safe_dump(document, allow_unicode=True, sort_keys=False)
    else:
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare a deterministic, apply=false R4 device preflight without hardware access"
    )
    parser.add_argument("--task", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--build-result")
    parser.add_argument("--device-config")
    parser.add_argument("--peer-manifest")
    parser.add_argument("--output", default="-")
    args = parser.parse_args()
    preflight = build_device_preflight(
        args.task,
        args.manifest,
        args.build_result,
        args.device_config,
        args.peer_manifest,
    )
    write_output(preflight, args.output)
    return 0 if preflight["status"] == "READY_FOR_AUTHORIZATION" else 2


if __name__ == "__main__":
    raise SystemExit(main())
