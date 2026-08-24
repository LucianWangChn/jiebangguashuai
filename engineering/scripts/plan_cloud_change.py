from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
STRATEGIES = {
    "DEDICATED_PRODUCT",
    "REUSE_EXISTING_PRODUCT",
    "BRIDGE_AGGREGATED",
    "BRIDGE_SUBDEVICE",
    "NO_CLOUD",
}
BRIDGE_STRATEGIES = {"BRIDGE_AGGREGATED", "BRIDGE_SUBDEVICE"}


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


def _pointer_token(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def diff_documents(before: Any, after: Any, prefix: str = "") -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    if isinstance(before, dict) and isinstance(after, dict):
        before_keys = set(before)
        after_keys = set(after)
        for key in sorted(before_keys - after_keys):
            operations.append(
                {
                    "op": "REMOVE",
                    "path": f"{prefix}/{_pointer_token(str(key))}",
                    "before": before[key],
                    "after": None,
                }
            )
        for key in sorted(after_keys - before_keys):
            operations.append(
                {
                    "op": "ADD",
                    "path": f"{prefix}/{_pointer_token(str(key))}",
                    "before": None,
                    "after": after[key],
                }
            )
        for key in sorted(before_keys & after_keys):
            operations.extend(
                diff_documents(
                    before[key], after[key], f"{prefix}/{_pointer_token(str(key))}"
                )
            )
        return operations
    if before != after:
        operations.append(
            {
                "op": "REPLACE",
                "path": prefix or "/",
                "before": before,
                "after": after,
            }
        )
    return operations


def inventory_logical_devices(document: Any) -> list[str]:
    values: Any = document
    if isinstance(document, dict):
        if isinstance(document.get("logical_devices"), list):
            values = document["logical_devices"]
        elif isinstance(document.get("devices"), list):
            values = document["devices"]
        else:
            raise ValueError("inventory must contain logical_devices or devices")
    if not isinstance(values, list):
        raise ValueError("inventory must be a list or object containing a list")
    logical_ids: list[str] = []
    for item in values:
        if isinstance(item, str):
            logical_id = item
        elif isinstance(item, dict):
            logical_id = str(item.get("logical_device_id", ""))
        else:
            logical_id = ""
        if not logical_id.strip():
            raise ValueError("every inventory item must have logical_device_id")
        logical_ids.append(logical_id.strip())
    if len(logical_ids) != len(set(logical_ids)):
        raise ValueError("inventory logical_device_id values must be unique")
    return sorted(logical_ids)


def _block(blockers: list[dict[str, str]], code: str, detail: str) -> None:
    blockers.append({"code": code, "detail": detail})


def _derived_desired_model(task: dict[str, Any], manifest: dict[str, Any]) -> str | None:
    task_value = task.get("cloud_model_plan", {}).get("exact_apply", {}).get("model_manifest")
    if isinstance(task_value, str) and task_value.strip():
        return task_value
    manifest_value = (
        manifest.get("cloud", {})
        .get("exact_model", {})
        .get("manifest_path", {})
        .get("value")
    )
    return manifest_value if isinstance(manifest_value, str) and manifest_value.strip() else None


def build_cloud_change_plan(
    task_path: str | Path,
    manifest_path: str | Path,
    current_snapshot_path: str | Path | None = None,
    desired_model_path: str | Path | None = None,
    affected_inventory_path: str | Path | None = None,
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

    desired_model_path = desired_model_path or _derived_desired_model(task, manifest)
    current_ref = input_ref(current_snapshot_path)
    desired_ref = input_ref(desired_model_path)
    inventory_ref = input_ref(affected_inventory_path)
    blockers: list[dict[str, str]] = []

    task_id = str(task.get("task_id", ""))
    target_device = str(task.get("target_device", ""))
    manifest_logical = fact(
        manifest.get("identity", {}).get("logical_device_id"),
        path_label(manifest_path) or "manifest",
    )
    if manifest_logical["value"] != target_device:
        _block(
            blockers,
            "TARGET_MANIFEST_MISMATCH",
            "EngineeringTask target_device does not match the draft Manifest logical_device_id.",
        )

    cloud_plan = task.get("cloud_model_plan", {})
    task_cloud_status = str(cloud_plan.get("status", "UNKNOWN"))
    task_strategy = cloud_plan.get("strategy")
    if task_strategy not in STRATEGIES:
        task_strategy = None
    representation = fact(
        manifest.get("cloud", {}).get("representation"),
        path_label(manifest_path) or "manifest",
    )

    selected_strategy: str | None = None
    decision = "NEEDS_DECISION"
    if task_cloud_status == "RESOLVED" and task_strategy in STRATEGIES:
        selected_strategy = str(task_strategy)
        decision = "RESOLVED"
    else:
        _block(
            blockers,
            "CLOUD_REPRESENTATION_NEEDS_DECISION",
            "The current task has not resolved the cloud representation/product strategy; draft hints are not promoted to a decision.",
        )

    if selected_strategy in BRIDGE_STRATEGIES:
        if representation.get("status") != "VERIFIED":
            _block(
                blockers,
                "CLOUD_REPRESENTATION_NOT_VERIFIED",
                "A bridge strategy requires a VERIFIED Manifest cloud representation before R3 authorization.",
            )
        elif representation.get("value") != selected_strategy:
            _block(
                blockers,
                "CLOUD_REPRESENTATION_CONFLICT",
                "The resolved task strategy conflicts with the Manifest cloud representation.",
            )

    exact_apply = cloud_plan.get("exact_apply", {})
    mode = str(exact_apply.get("mode", "UNKNOWN"))
    if mode not in {"EXACT_REPLACE", "NONE", "UNKNOWN"}:
        mode = "UNKNOWN"
    manifest_exact = manifest.get("cloud", {}).get("exact_model", {})
    task_affected_devices = sorted(
        {
            str(item)
            for item in exact_apply.get("affected_devices", [])
            if str(item).strip()
        }
    )
    manifest_affected_devices = sorted(
        {
            str(item)
            for item in manifest_exact.get("affected_devices", [])
            if str(item).strip()
        }
    )
    if (
        task_affected_devices
        and manifest_affected_devices
        and task_affected_devices != manifest_affected_devices
    ):
        _block(
            blockers,
            "AFFECTED_DEVICE_DECLARATION_CONFLICT",
            "EngineeringTask and Manifest declare different exact-model affected device sets.",
        )
    affected_devices = task_affected_devices or manifest_affected_devices
    compatibility_status = str(
        exact_apply.get(
            "compatibility_status",
            manifest_exact.get("compatibility_status", "UNKNOWN"),
        )
    )
    if compatibility_status not in {"VERIFIED", "PARTIAL", "UNKNOWN", "NOT_APPLICABLE"}:
        compatibility_status = "UNKNOWN"
    evidence = sorted(
        {
            str(item)
            for item in list(exact_apply.get("evidence", []))
            + list(manifest_exact.get("evidence", []))
            if str(item).strip()
        }
    )

    inventory_devices: list[str] = []
    inventory_document: Any = None
    inventory_valid = False
    if inventory_ref["status"] == "PRESENT":
        try:
            inventory_document = load_document(resolve_input(affected_inventory_path))
            inventory_devices = inventory_logical_devices(inventory_document)
            inventory_valid = True
        except (OSError, ValueError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
            _block(blockers, "AFFECTED_DEVICE_INVENTORY_INVALID", str(exc))

    model_diff: dict[str, Any] = {
        "status": "NOT_COMPUTED",
        "current_sha256": None,
        "desired_sha256": None,
        "operations": [],
    }
    if mode == "UNKNOWN":
        _block(
            blockers,
            "EXACT_APPLY_MODE_UNKNOWN",
            "The task has not decided whether the product model is EXACT_REPLACE or NONE.",
        )
    elif mode == "NONE":
        model_diff["status"] = "NOT_APPLICABLE"
    else:
        if current_ref["status"] != "PRESENT":
            _block(
                blockers,
                "CURRENT_CLOUD_SNAPSHOT_MISSING",
                "EXACT_REPLACE requires a sanitized read-only current product snapshot.",
            )
        if desired_ref["status"] != "PRESENT":
            _block(
                blockers,
                "DESIRED_MODEL_MISSING",
                "EXACT_REPLACE requires a repository desired-model manifest.",
            )
        if inventory_ref["status"] != "PRESENT":
            _block(
                blockers,
                "AFFECTED_DEVICE_INVENTORY_MISSING",
                "EXACT_REPLACE requires the complete logical-device inventory for the product.",
            )
        if not affected_devices:
            _block(
                blockers,
                "AFFECTED_DEVICE_SET_MISSING",
                "EXACT_REPLACE requires an explicit non-empty affected device set.",
            )
        if compatibility_status != "VERIFIED" or not evidence:
            _block(
                blockers,
                "COMPATIBILITY_NOT_VERIFIED",
                "EXACT_REPLACE requires VERIFIED compatibility with non-empty evidence.",
            )
        if inventory_valid:
            if not inventory_devices:
                _block(
                    blockers,
                    "AFFECTED_DEVICE_INVENTORY_EMPTY",
                    "EXACT_REPLACE product inventory must contain at least one logical device.",
                )
            elif affected_devices != inventory_devices:
                _block(
                    blockers,
                    "AFFECTED_DEVICE_SET_MISMATCH",
                    "The declared affected_devices do not equal the supplied product inventory.",
                )
        if current_ref["status"] == "PRESENT" and desired_ref["status"] == "PRESENT":
            try:
                current_document = load_document(resolve_input(current_snapshot_path))
                desired_document = load_document(resolve_input(desired_model_path))
                model_diff = {
                    "status": "COMPUTED",
                    "current_sha256": canonical_sha256(current_document),
                    "desired_sha256": canonical_sha256(desired_document),
                    "operations": diff_documents(current_document, desired_document),
                }
            except (OSError, ValueError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
                _block(blockers, "MODEL_DIFF_INPUT_INVALID", str(exc))

    blockers = sorted(blockers, key=lambda item: (item["code"], item["detail"]))
    status = "READY_FOR_AUTHORIZATION" if not blockers and decision == "RESOLVED" else "BLOCKED"
    plan: dict[str, Any] = {
        "schema_version": "1.0",
        "kind": "cloud_change_plan",
        "task_id": task_id,
        "target_device": target_device,
        "risk": "R3_CLOUD_MUTATION",
        "apply": False,
        "status": status,
        "decision": decision,
        "inputs": {
            "task": input_ref(task_path),
            "manifest": input_ref(manifest_path),
            "current_snapshot": current_ref,
            "desired_model": desired_ref,
            "affected_inventory": inventory_ref,
        },
        "observed": {
            "task_cloud_status": task_cloud_status,
            "task_strategy": task_strategy,
            "manifest_representation": representation,
            "selected_strategy": selected_strategy,
        },
        "exact_apply": {
            "mode": mode,
            "affected_devices": affected_devices,
            "inventory_devices": inventory_devices,
            "compatibility_status": compatibility_status,
            "evidence": evidence,
        },
        "model_diff": model_diff,
        "authorization": {
            "required": True,
            "status": "NOT_GRANTED",
            "bound_plan_id": None,
        },
        "external_actions": {
            "cloud_read": False,
            "cloud_write": False,
            "gateway_start": False,
            "serial_access": False,
            "hardware_access": False,
        },
        "blockers": blockers,
    }
    plan["plan_id"] = f"sha256:{canonical_sha256(plan)}"
    return plan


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
        description="Build a deterministic, apply=false R3 cloud change plan without cloud access"
    )
    parser.add_argument("--task", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--current-snapshot")
    parser.add_argument("--desired-model")
    parser.add_argument("--affected-inventory")
    parser.add_argument("--output", default="-")
    args = parser.parse_args()
    plan = build_cloud_change_plan(
        args.task,
        args.manifest,
        args.current_snapshot,
        args.desired_model,
        args.affected_inventory,
    )
    write_output(plan, args.output)
    return 0 if plan["status"] == "READY_FOR_AUTHORIZATION" else 2


if __name__ == "__main__":
    raise SystemExit(main())
