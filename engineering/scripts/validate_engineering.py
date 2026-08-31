from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from jsonschema import Draft202012Validator


REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINEERING_ROOT = REPO_ROOT / "engineering"
SCHEMA_ROOT = ENGINEERING_ROOT / "schemas"
EXPECTED_LAYERS = {
    "DEVICE_MANIFEST",
    "DEVICE_CONTRACT",
    "FIRMWARE",
    "CLOUD_MODEL",
    "GATEWAY",
    "AGENT",
    "HARMONY",
    "TEST",
    "DOCUMENTATION",
}
EXPECTED_PROJECT_SKILLS = {
    "inspect-aiot-project",
    "create-device",
    "evolve-device",
    "propagate-interface-change",
    "record-engineering-memory",
    "verify-engineering-change",
}
REQUIRED_MULTI_DEVICE_DIMENSIONS = {
    "STATE_ISOLATION",
    "EVENT_ISOLATION",
    "COMMAND_ISOLATION",
    "FAILURE_ISOLATION",
    "CLOUD_MAPPING_ISOLATION",
}
SLE_ACCEPTANCE_DIMENSIONS = {
    "BRIDGE_ATTRIBUTION",
    "SLE_LINK_FAILURE_ISOLATION",
}
REQUIRED_ENVIRONMENT_DEPENDENCY_IDS = {
    "codearts_project_assets",
    "codearts_doer_runtime",
}
REQUIRED_INTERFACE_FACTS = {
    "firmware_iotda": "command_result",
}
REQUIRED_INTERFACE_IDS = {
    "codearts_engineering_harness",
}
EVIDENCE_LEVELS = {"E0", "E1", "E2", "E3", "E4", "E5"}
ABSOLUTE_PATH_RE = re.compile(r"(?i)^(?:[A-Z]:[\\/]|/)")
MEMORY_EVIDENCE_LEVELS_REQUIRING_ARTIFACT = {"E2", "E3", "E4", "E5"}
MEMORY_FORBIDDEN_SOURCE_PREFIXES = (
    ".local/",
    "agent/src/memory/",
    "engineering/examples/",
)
MEMORY_FORBIDDEN_SOURCE_FILES = {
    "book/project.json",
    "book/CURRENT_STATE.md",
}
MEMORY_CHAT_OR_ATTACHMENT_RE = re.compile(
    r"(?i)(?:^|[/_.-])(?:chat|transcript|conversation|pasted[-_]?text|attachments?)(?:[/_.-]|$)"
)
MEMORY_RAW_LOG_SUFFIXES = {".log", ".har", ".trace"}


def _load(path: Path) -> Any:
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _validate(path: Path, schema_name: str) -> list[str]:
    schema_path = SCHEMA_ROOT / schema_name
    validator = Draft202012Validator(_load(schema_path))
    document = _load(path)
    errors = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.path)):
        location = ".".join(str(part) for part in error.path) or "<root>"
        errors.append(f"{path.relative_to(REPO_ROOT)}:{location}: {error.message}")
    return errors


def _schema_valid(path: Path, schema_name: str) -> bool:
    return not _validate(path, schema_name)


def _known_value(document: dict[str, Any], field: str) -> Any:
    value = document.get(field)
    return value.get("value") if isinstance(value, dict) else value


def _known_status(document: dict[str, Any], field: str) -> str:
    value = document.get(field)
    return str(value.get("status", "")) if isinstance(value, dict) else ""


def _example_fixture_binding_errors(
    project_document: dict[str, Any],
    fixture_paths: list[str],
    task_ids_by_path: dict[str, str],
    label: str,
) -> list[str]:
    """Bind current root-level example fixtures to one active EngineeringTask."""
    errors: list[str] = []
    supported_paths = {
        path
        for path in fixture_paths
        if path.endswith(
            (
                ".task.yaml",
                ".manifest.yaml",
                ".result.yaml",
                ".cloud-change-plan.json",
                ".device-deployment-preflight.json",
            )
        )
    }
    unsupported_paths = sorted(set(fixture_paths) - supported_paths)
    if unsupported_paths:
        errors.append(
            f"{label}: engineering/examples contains unsupported files: {unsupported_paths}"
        )

    active_task = project_document.get("active_task")
    if active_task is None:
        if task_ids_by_path:
            errors.append(
                f"{label}: active_task is null, so root engineering/examples active tasks "
                f"must be empty: {sorted(task_ids_by_path)}"
            )
        return errors

    if not isinstance(active_task, dict):
        errors.append(f"{label}: active_task must be null or an object")
        return errors

    task_id = active_task.get("task_id")
    task_path = active_task.get("task_path")
    if not isinstance(task_id, str) or not task_id.strip():
        errors.append(f"{label}: active_task.task_id must be a non-empty string")
    if not isinstance(task_path, str) or not task_path.strip():
        errors.append(f"{label}: active_task.task_path must be a non-empty string")
        return errors
    if task_path not in task_ids_by_path:
        errors.append(
            f"{label}: active_task.task_path must identify a saved *.task.yaml fixture: "
            f"{task_path!r}"
        )
        return errors
    if len(task_ids_by_path) != 1:
        errors.append(
            f"{label}: exactly one active *.task.yaml fixture is allowed, found "
            f"{sorted(task_ids_by_path)}"
        )
    if isinstance(task_id, str) and task_id.strip() and task_ids_by_path[task_path] != task_id:
        errors.append(
            f"{label}: active_task.task_id {task_id!r} does not match "
            f"{task_path} task_id {task_ids_by_path[task_path]!r}"
        )
    return errors


def _is_active_task_fixture_path(path: Path) -> bool:
    return path.parent == ENGINEERING_ROOT / "examples" and path.name.endswith(".task.yaml")


def _canonical_artifact_id(document: dict[str, Any], id_field: str) -> str:
    payload = copy.deepcopy(document)
    payload.pop(id_field, None)
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(canonical).hexdigest()}"


def _gate_input_ref_errors(document: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    inputs = document.get("inputs", {})
    if not isinstance(inputs, dict):
        return errors
    repository_root = REPO_ROOT.resolve()
    for input_name, input_ref in inputs.items():
        if not isinstance(input_ref, dict):
            continue
        if input_ref.get("status") != "PRESENT":
            if input_ref.get("sha256") is not None:
                errors.append(
                    f"{label}:inputs.{input_name}: non-PRESENT input must have sha256 null"
                )
            continue
        input_label = f"{label}:inputs.{input_name}"
        source = input_ref.get("path")
        if not isinstance(source, str) or not source:
            errors.append(f"{input_label}: PRESENT input requires a repository-relative path")
            continue
        path_invalid = False
        if "\\" in source:
            errors.append(f"{input_label}: path must use POSIX separators")
            path_invalid = True
        if ABSOLUTE_PATH_RE.search(source) or source.startswith("//") or ":" in source:
            errors.append(f"{input_label}: absolute or URI-like paths are forbidden")
            path_invalid = True
        raw_parts = source.split("/")
        if any(part in {"", ".", ".."} for part in raw_parts):
            errors.append(f"{input_label}: path must be canonical and must not contain traversal")
            path_invalid = True
        if ".local" in {part.casefold() for part in raw_parts}:
            errors.append(f"{input_label}: .local inputs are forbidden in saved gate artifacts")
            path_invalid = True
        canonical = PurePosixPath(source).as_posix()
        if canonical != source:
            errors.append(f"{input_label}: path is not canonical: {source!r}")
            path_invalid = True
        if path_invalid:
            continue
        candidate = (REPO_ROOT / Path(*PurePosixPath(source).parts)).resolve()
        try:
            candidate.relative_to(repository_root)
        except ValueError:
            errors.append(f"{input_label}: path escapes the repository")
            continue
        if not candidate.is_file():
            errors.append(f"{input_label}: referenced file does not exist: {source}")
            continue
        expected_sha256 = str(input_ref.get("sha256") or "")
        actual_sha256 = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if expected_sha256 != actual_sha256:
            errors.append(
                f"{input_label}: sha256 mismatch; regenerate the artifact from current inputs"
            )
    return errors


def _gate_artifact_common_errors(
    document: dict[str, Any], label: str, id_field: str
) -> list[str]:
    errors = _gate_input_ref_errors(document, label)
    blockers = document.get("blockers", [])
    if isinstance(blockers, list):
        codes = [
            str(item.get("code", ""))
            for item in blockers
            if isinstance(item, dict)
        ]
        if codes != sorted(codes):
            errors.append(f"{label}: blocker codes must be sorted")
        if len(codes) != len(set(codes)):
            errors.append(f"{label}: blocker codes must be unique")
    expected_id = _canonical_artifact_id(document, id_field)
    if document.get(id_field) != expected_id:
        errors.append(
            f"{label}: {id_field} must equal the canonical document SHA-256 {expected_id}"
        )
    return errors


def _task_bound_gate_input_errors(
    document: dict[str, Any],
    label: str,
    task: dict[str, Any],
    task_path: str | None,
) -> list[str]:
    errors: list[str] = []
    inputs = document.get("inputs", {})
    inputs = inputs if isinstance(inputs, dict) else {}
    task_ref = inputs.get("task", {})
    task_ref = task_ref if isinstance(task_ref, dict) else {}
    if task_ref.get("status") != "PRESENT" or task_ref.get("path") != task_path:
        errors.append(f"{label}: inputs.task must bind the active task path {task_path!r}")

    classification = task.get("classification", {})
    classification = classification if isinstance(classification, dict) else {}
    expected_manifest_path = classification.get("draft_manifest_path") or classification.get(
        "registry_manifest_path"
    )
    manifest_ref = inputs.get("manifest", {})
    manifest_ref = manifest_ref if isinstance(manifest_ref, dict) else {}
    if manifest_ref.get("status") != "PRESENT":
        errors.append(f"{label}: inputs.manifest must be PRESENT")
    elif isinstance(expected_manifest_path, str) and manifest_ref.get("path") != expected_manifest_path:
        errors.append(
            f"{label}: inputs.manifest must bind the task target Manifest {expected_manifest_path!r}"
        )
    return errors


def _cloud_change_plan_semantic_errors(
    document: dict[str, Any],
    path: Path,
    task: dict[str, Any] | None,
    task_path: str | None = None,
) -> list[str]:
    label = str(path.relative_to(REPO_ROOT)).replace("\\", "/")
    errors = _gate_artifact_common_errors(document, label, "plan_id")
    if task is None:
        errors.append(f"{label}: cloud plan is not bound to the unique active EngineeringTask")
        return errors
    errors.extend(_task_bound_gate_input_errors(document, label, task, task_path))

    task_id = str(task.get("task_id", ""))
    target_device = str(task.get("target_device", ""))
    if document.get("task_id") != task_id:
        errors.append(f"{label}: task_id must match the active EngineeringTask {task_id!r}")
    if document.get("target_device") != target_device:
        errors.append(f"{label}: target_device must match the active task target {target_device!r}")
    expected_name = f"{target_device}.cloud-change-plan.json"
    if path.name != expected_name:
        errors.append(f"{label}: filename must equal {expected_name!r}")

    observed = document.get("observed", {})
    selected_strategy = observed.get("selected_strategy") if isinstance(observed, dict) else None
    task_cloud = task.get("cloud_model_plan", {})
    task_cloud = task_cloud if isinstance(task_cloud, dict) else {}
    expected_task_cloud_status = str(task_cloud.get("status", "UNKNOWN"))
    expected_task_strategy = task_cloud.get("strategy")
    if isinstance(observed, dict):
        if observed.get("task_cloud_status") != expected_task_cloud_status:
            errors.append(f"{label}: observed.task_cloud_status must match the active task")
        if observed.get("task_strategy") != expected_task_strategy:
            errors.append(f"{label}: observed.task_strategy must match the active task")
    explicit_strategy = (
        expected_task_strategy
        if expected_task_cloud_status == "RESOLVED"
        else None
    )
    if explicit_strategy is None:
        if selected_strategy is not None:
            errors.append(
                f"{label}: unresolved task cloud representation must not be auto-selected"
            )
        if document.get("decision") != "NEEDS_DECISION" or document.get("status") != "BLOCKED":
            errors.append(
                f"{label}: unresolved task cloud representation requires NEEDS_DECISION/BLOCKED"
            )
    elif selected_strategy != explicit_strategy:
        errors.append(
            f"{label}: selected_strategy must equal the task's explicit strategy {explicit_strategy!r}"
        )
    if selected_strategy is None and (
        document.get("decision") != "NEEDS_DECISION" or document.get("status") != "BLOCKED"
    ):
        errors.append(f"{label}: null selected_strategy requires NEEDS_DECISION/BLOCKED")
    if document.get("decision") == "NEEDS_DECISION" and document.get("status") != "BLOCKED":
        errors.append(f"{label}: NEEDS_DECISION cannot be READY_FOR_AUTHORIZATION")

    exact_apply = document.get("exact_apply", {})
    model_diff = document.get("model_diff", {})
    if document.get("status") == "READY_FOR_AUTHORIZATION":
        mode = exact_apply.get("mode") if isinstance(exact_apply, dict) else None
        if document.get("decision") != "RESOLVED" or selected_strategy is None:
            errors.append(f"{label}: READY cloud plan requires an explicit resolved strategy")
        if mode == "UNKNOWN":
            errors.append(f"{label}: READY cloud plan cannot keep exact apply mode UNKNOWN")
        if mode == "EXACT_REPLACE":
            affected = exact_apply.get("affected_devices", [])
            inventory = exact_apply.get("inventory_devices", [])
            inputs = document.get("inputs", {})
            required_inputs = ("current_snapshot", "desired_model", "affected_inventory")
            if any(inputs.get(name, {}).get("status") != "PRESENT" for name in required_inputs):
                errors.append(f"{label}: READY EXACT_REPLACE requires all sanitized plan inputs")
            if not affected or affected != inventory:
                errors.append(
                    f"{label}: READY EXACT_REPLACE requires affected_devices to equal full inventory"
                )
            if exact_apply.get("compatibility_status") != "VERIFIED" or not exact_apply.get("evidence"):
                errors.append(
                    f"{label}: READY EXACT_REPLACE requires VERIFIED compatibility evidence"
                )
            if not isinstance(model_diff, dict) or model_diff.get("status") != "COMPUTED":
                errors.append(f"{label}: READY EXACT_REPLACE requires a computed model diff")
    return errors


def _device_preflight_semantic_errors(
    document: dict[str, Any],
    path: Path,
    task: dict[str, Any] | None,
    task_path: str | None = None,
) -> list[str]:
    label = str(path.relative_to(REPO_ROOT)).replace("\\", "/")
    errors = _gate_artifact_common_errors(document, label, "preflight_id")
    if task is None:
        errors.append(f"{label}: preflight is not bound to the unique active EngineeringTask")
        return errors
    errors.extend(_task_bound_gate_input_errors(document, label, task, task_path))

    task_id = str(task.get("task_id", ""))
    target_device = str(task.get("target_device", ""))
    if document.get("task_id") != task_id:
        errors.append(f"{label}: task_id must match the active EngineeringTask {task_id!r}")
    target = document.get("target", {})
    target = target if isinstance(target, dict) else {}
    logical_device = target.get("logical_device_id", {})
    logical_device = logical_device if isinstance(logical_device, dict) else {}
    if logical_device.get("value") != target_device:
        errors.append(
            f"{label}: target.logical_device_id.value must match the active task target {target_device!r}"
        )
    expected_name = f"{target_device}.device-deployment-preflight.json"
    if path.name != expected_name:
        errors.append(f"{label}: filename must equal {expected_name!r}")

    if document.get("status") == "READY_FOR_AUTHORIZATION":
        inputs = document.get("inputs", {})
        inputs = inputs if isinstance(inputs, dict) else {}
        for field in (
            "logical_device_id",
            "asset_id",
            "board_family",
            "board_model",
            "hardware_revision",
        ):
            fact_value = target.get(field, {})
            if not isinstance(fact_value, dict) or fact_value.get("status") != "VERIFIED" or fact_value.get("value") is None:
                errors.append(f"{label}: READY preflight requires VERIFIED target.{field}")
        if target.get("binding_status") != "BOUND":
            errors.append(f"{label}: READY preflight requires target binding_status BOUND")
        firmware = document.get("firmware", {})
        firmware = firmware if isinstance(firmware, dict) else {}
        profile = firmware.get("profile", {})
        if (
            not isinstance(profile, dict)
            or profile.get("status") != "VERIFIED"
            or profile.get("value") is None
        ):
            errors.append(f"{label}: READY preflight requires a VERIFIED firmware profile")
        if (
            firmware.get("build_status") != "VERIFIED_BUILD_E1"
            or firmware.get("map_valid") is not True
            or not firmware.get("sha256")
        ):
            errors.append(
                f"{label}: READY preflight requires a map-validated E1 build and firmware SHA-256"
            )
        if inputs.get("build_result", {}).get("status") != "PRESENT":
            errors.append(f"{label}: READY preflight requires a PRESENT structured build result")
        physical = document.get("physical_binding", {})
        physical = physical if isinstance(physical, dict) else {}
        if physical.get("unresolved_components"):
            errors.append(f"{label}: READY preflight cannot contain unresolved hardware components")
        for field in ("serial_port", "pnp_id_regex"):
            fact_value = physical.get(field, {})
            if not isinstance(fact_value, dict) or fact_value.get("value") is None:
                errors.append(f"{label}: READY preflight requires target-specific {field}")
        if inputs.get("device_config", {}).get("status") != "PRESENT":
            errors.append(f"{label}: READY preflight requires a PRESENT target device config")
        peer = document.get("peer_binding", {})
        peer = peer if isinstance(peer, dict) else {}
        if peer.get("required") and (
            not peer.get("logical_device_id")
            or peer.get("status") != "VERIFIED"
            or peer.get("binding_status") != "BOUND"
        ):
            errors.append(f"{label}: READY SLE preflight requires a VERIFIED BOUND peer")
        if peer.get("required") and inputs.get("peer_manifest", {}).get("status") != "PRESENT":
            errors.append(f"{label}: READY SLE preflight requires a PRESENT peer Manifest")
    return errors


def _duplicate_id_errors(
    items: list[dict[str, Any]], key: str, collection: str, label: str
) -> list[str]:
    values = [str(item.get(key, "")) for item in items]
    if len(values) == len(set(values)):
        return []
    return [f"{label}: {collection} {key} values must be unique"]


def _capability_snapshot_semantic_errors(document: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    for collection in ("capabilities_before", "capabilities_after"):
        items = document.get(collection, [])
        errors.extend(_duplicate_id_errors(items, "capability_id", collection, label))
        for item in items:
            verification = item.get("verification", {})
            if (
                item.get("lifecycle") == "TARGET"
                and verification.get("status") == "UNKNOWN"
                and item.get("provider") is not None
            ):
                errors.append(
                    f"{label}: {collection} TARGET/UNKNOWN capability "
                    f"{item.get('capability_id')!r} must not assign a provider"
                )
    return errors


def _cloud_product_semantic_errors(cloud_plan: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    products = cloud_plan.get("products", [])
    if not isinstance(products, list):
        return errors
    for index, product in enumerate(products):
        if not isinstance(product, dict):
            continue
        disposition = product.get("disposition")
        apply_mode = product.get("apply_mode")
        if disposition is None or apply_mode is None:
            errors.append(f"{label}: cloud_model_plan.products[{index}] is missing schema-required fields")
            continue
        if disposition == "REUSE_EXISTING" and apply_mode == "EXACT_REPLACE":
            if product.get("compatibility_status") != "VERIFIED" or not product.get("evidence"):
                errors.append(
                    f"{label}: reused product EXACT_REPLACE requires verified compatibility evidence"
                )
    return errors


def _completed_result_semantic_errors(document: dict[str, Any], label: str) -> list[str]:
    if document.get("status") != "COMPLETED":
        return []

    errors: list[str] = []
    if document.get("execution_mode") != "APPLY":
        errors.append(f"{label}: COMPLETED requires execution_mode APPLY")
    if document.get("classification", {}).get("status") != "RESOLVED":
        errors.append(f"{label}: COMPLETED requires resolved classification")
    if document.get("repository_baseline", {}).get("status") != "VERIFIED":
        errors.append(f"{label}: COMPLETED requires a verified repository baseline")
    if document.get("topology_decision", {}).get("status") != "RESOLVED":
        errors.append(f"{label}: COMPLETED requires topology_decision to be RESOLVED")
    cloud_status = document.get("cloud_model_plan", {}).get("status")
    if cloud_status not in {"RESOLVED", "NOT_APPLICABLE"}:
        errors.append(
            f"{label}: COMPLETED requires cloud_model_plan to be RESOLVED or NOT_APPLICABLE"
        )

    for check in document.get("source_consistency", []):
        if check.get("severity") == "BLOCKING" and check.get("status") in {"DRIFT", "UNKNOWN"}:
            errors.append(
                f"{label}: COMPLETED has unresolved blocking source consistency {check.get('id')!r}"
            )

    check_results = {
        "build_result": document.get("build_result", {}),
        "test_result": document.get("test_result", {}),
        "verification.software": document.get("verification", {}).get("software", {}),
        "verification.cloud": document.get("verification", {}).get("cloud", {}),
        "verification.physical": document.get("verification", {}).get("physical", {}),
    }
    allowed_completion_statuses = {"PASS", "NOT_APPLICABLE"}
    for name, result in check_results.items():
        if result.get("status") not in allowed_completion_statuses:
            errors.append(
                f"{label}: COMPLETED requires {name} status PASS or NOT_APPLICABLE, "
                f"got {result.get('status')!r}"
            )

    acceptance_statuses = []
    acceptance_matrix = document.get("acceptance_matrix", [])
    if not acceptance_matrix:
        errors.append(f"{label}: COMPLETED requires at least one acceptance_matrix row")
    for row in acceptance_matrix:
        row_status = row.get("status")
        acceptance_statuses.append(row_status)
        if row_status not in allowed_completion_statuses:
            errors.append(
                f"{label}: COMPLETED requires acceptance row {row.get('id')!r} "
                f"status PASS or NOT_APPLICABLE, got {row_status!r}"
            )

    observed_statuses = [result.get("status") for result in check_results.values()]
    observed_statuses.extend(acceptance_statuses)
    if "PASS" not in observed_statuses:
        errors.append(f"{label}: COMPLETED requires at least one PASS verification result")
    requested = {str(item) for item in document.get("requested_capabilities", [])}
    after_ids = {
        str(item.get("capability_id", "")) for item in document.get("capabilities_after", [])
    }
    missing_requested = requested - after_ids
    if missing_requested:
        errors.append(
            f"{label}: COMPLETED capabilities_after missing requested capabilities "
            f"{sorted(missing_requested)}"
        )
    if document.get("missing_information"):
        errors.append(f"{label}: COMPLETED must not retain missing_information")
    if document.get("remaining_unknowns"):
        errors.append(f"{label}: COMPLETED must not retain remaining_unknowns")
    return errors


def _result_semantic_errors(document: dict[str, Any], label: str) -> list[str]:
    errors = _capability_snapshot_semantic_errors(document, label)
    side_effects = set(str(item) for item in document.get("side_effects_performed", []))
    if "NONE" in side_effects and len(side_effects) != 1:
        errors.append(f"{label}: NONE cannot be combined with another side effect")
    if document.get("execution_mode") == "PLAN_ONLY":
        if document.get("status") == "COMPLETED":
            errors.append(f"{label}: PLAN_ONLY result cannot be COMPLETED")
        forbidden = side_effects & {"CLOUD_MUTATION", "FLASH", "PHYSICAL_INTERACTION"}
        if forbidden:
            errors.append(
                f"{label}: PLAN_ONLY result cannot perform side effects {sorted(forbidden)}"
            )

    authorization_risks = {
        str(item.get("risk", "")) for item in document.get("authorization_evidence", [])
    }
    verification = document.get("verification", {})
    if "CLOUD_MUTATION" in side_effects:
        if "R3_CLOUD_MUTATION" not in authorization_risks:
            errors.append(f"{label}: CLOUD_MUTATION requires current R3 authorization evidence")
        if verification.get("cloud", {}).get("status") == "NOT_RUN":
            errors.append(f"{label}: CLOUD_MUTATION requires cloud verification to run")
    if side_effects & {"FLASH", "PHYSICAL_INTERACTION"}:
        if "R4_FLASH_OR_PHYSICAL" not in authorization_risks:
            errors.append(
                f"{label}: FLASH/PHYSICAL_INTERACTION requires current R4 authorization evidence"
            )
        if verification.get("physical", {}).get("status") == "NOT_RUN":
            errors.append(
                f"{label}: FLASH/PHYSICAL_INTERACTION requires physical verification to run"
            )

    errors.extend(_completed_result_semantic_errors(document, label))
    return errors


def _result_completion_self_test() -> list[str]:
    schema = _load(SCHEMA_ROOT / "engineering-result.schema.json")
    validator = Draft202012Validator(schema)
    capability_before = {
        "capability_id": "selftest.capability",
        "lifecycle": "CURRENT",
        "provider": "synthetic_existing_device",
        "definition": {
            "inputs": {},
            "outputs": {"value": "boolean"},
            "contract_path": "selftest.before",
            "related_command": None,
            "related_tool": "get_state",
            "semantics": "positive control before snapshot",
        },
        "verification": {
            "claim": "PRESENCE",
            "status": "VERIFIED",
            "scope": "SOFTWARE",
            "evidence_level": "E1",
            "sources": ["engineering/scripts/validate_engineering.py"],
        },
    }
    capability_after = copy.deepcopy(capability_before)
    capability_after["definition"]["contract_path"] = "selftest.after"
    capability_after["definition"]["semantics"] = "positive control after snapshot"
    completed = {
        "schema_version": "1.1",
        "task_id": "result-completion-self-test",
        "task_type": "EVOLVE_DEVICE",
        "target_device": "synthetic_existing_device",
        "requested_capabilities": ["selftest.capability"],
        "classification": {
            "status": "RESOLVED",
            "registry_manifest_state": "PRESENT",
            "registry_manifest_path": "engineering/registry/devices/synthetic_existing_device.yaml",
            "draft_manifest_path": None,
            "evidence": ["self-test"],
            "rationale": "positive control",
        },
        "goal": "validate COMPLETED semantics",
        "execution_mode": "APPLY",
        "repository_baseline": {
            "status": "VERIFIED",
            "branch": "self-test",
            "commit": "0" * 40,
            "dirty": False,
            "dirty_paths": [],
            "scope_overlap": [],
            "captured_at": "2026-08-23T00:00:00+08:00",
            "source": "validator self-test",
        },
        "source_consistency": [],
        "topology_decision": {
            "status": "RESOLVED",
            "selected": "DIRECT_IOTDA",
            "candidates": ["DIRECT_IOTDA"],
            "nodes": [
                {
                    "logical_device_id": "synthetic_existing_device",
                    "role": "DIRECT_NODE",
                    "change_kind": "EVOLVE_DEVICE",
                    "manifest_path": "engineering/registry/devices/synthetic_existing_device.yaml",
                }
            ],
            "links": [],
            "source": "validator self-test",
            "note": "positive control",
        },
        "cloud_model_plan": {
            "status": "NOT_APPLICABLE",
            "strategy": None,
            "products": [],
            "exact_apply": {
                "mode": "NONE",
                "affected_devices": [],
                "model_manifest": None,
                "compatibility_status": "NOT_APPLICABLE",
                "evidence": [],
            },
            "source": "validator self-test",
            "note": "positive control",
        },
        "facts_used": [],
        "missing_information": [],
        "impact_report": [],
        "files_changed": [],
        "contract_changes": [],
        "build_result": {"status": "NOT_APPLICABLE", "evidence": []},
        "test_result": {"status": "PASS", "evidence": ["validator positive control"]},
        "side_effects_performed": ["BUILD_TEST"],
        "authorization_evidence": [],
        "verification": {
            "software": {"status": "PASS", "evidence": ["validator positive control"]},
            "cloud": {"status": "NOT_APPLICABLE", "evidence": []},
            "physical": {"status": "NOT_APPLICABLE", "evidence": []},
        },
        "acceptance_matrix": [
            {
                "id": "selftest-acceptance",
                "dimension": "STATE_ISOLATION",
                "subject_devices": ["synthetic_existing_device"],
                "unaffected_devices": [],
                "status": "PASS",
                "evidence": ["validator positive control"],
            }
        ],
        "capabilities_before": [capability_before],
        "capabilities_after": [capability_after],
        "remaining_unknowns": [],
        "status": "COMPLETED",
    }

    errors: list[str] = []
    if list(validator.iter_errors(completed)):
        errors.append("EngineeringResult completion self-test: positive control was rejected by schema")
    if _result_semantic_errors(completed, "completion-positive-control"):
        errors.append("EngineeringResult completion self-test: positive control was rejected by semantic guard")

    negative_cases: dict[str, tuple[dict[str, Any], bool, bool]] = {}
    all_not_run = copy.deepcopy(completed)
    all_not_run["build_result"] = {"status": "NOT_RUN", "evidence": []}
    all_not_run["test_result"] = {"status": "NOT_RUN", "evidence": []}
    all_not_run["verification"]["software"] = {"status": "NOT_RUN", "evidence": []}
    all_not_run["verification"]["cloud"] = {"status": "NOT_RUN", "evidence": []}
    all_not_run["verification"]["physical"] = {"status": "NOT_RUN", "evidence": []}
    all_not_run["acceptance_matrix"][0]["status"] = "NOT_RUN"
    all_not_run["acceptance_matrix"][0]["evidence"] = []
    negative_cases["all-verification-not-run"] = (all_not_run, True, True)

    partial_check = copy.deepcopy(completed)
    partial_check["build_result"] = {"status": "PARTIAL", "evidence": []}
    negative_cases["partial-check"] = (partial_check, True, True)

    unknown_check = copy.deepcopy(completed)
    unknown_check["verification"]["software"] = {"status": "UNKNOWN", "evidence": []}
    negative_cases["blocking-unknown-check"] = (unknown_check, True, True)

    failed_check = copy.deepcopy(completed)
    failed_check["test_result"] = {"status": "FAIL", "evidence": ["expected negative"]}
    negative_cases["failed-check"] = (failed_check, True, True)

    blocking_drift = copy.deepcopy(completed)
    blocking_drift["source_consistency"] = [
        {
            "id": "selftest.blocking-drift",
            "claim_sources": ["claim"],
            "implementation_sources": ["implementation"],
            "status": "UNKNOWN",
            "severity": "BLOCKING",
            "detail": "expected negative",
        }
    ]
    negative_cases["blocking-source-unknown"] = (blocking_drift, True, True)

    missing_information = copy.deepcopy(completed)
    missing_information["missing_information"] = ["blocking identity is unknown"]
    negative_cases["remaining-missing-information"] = (missing_information, True, True)

    remaining_unknowns = copy.deepcopy(completed)
    remaining_unknowns["remaining_unknowns"] = ["blocking outcome is unknown"]
    negative_cases["remaining-unknowns"] = (remaining_unknowns, True, True)

    failed_acceptance = copy.deepcopy(completed)
    failed_acceptance["acceptance_matrix"] = [
        {
            "id": "selftest-failed-acceptance",
            "dimension": "STATE_ISOLATION",
            "subject_devices": ["synthetic_existing_device"],
            "unaffected_devices": [],
            "status": "FAIL",
            "evidence": ["expected negative"],
        }
    ]
    negative_cases["failed-acceptance"] = (failed_acceptance, True, True)

    empty_acceptance = copy.deepcopy(completed)
    empty_acceptance["acceptance_matrix"] = []
    negative_cases["empty-acceptance"] = (empty_acceptance, True, True)

    no_pass = copy.deepcopy(completed)
    no_pass["build_result"] = {"status": "NOT_APPLICABLE", "evidence": []}
    no_pass["test_result"] = {"status": "NOT_APPLICABLE", "evidence": []}
    no_pass["verification"]["software"] = {"status": "NOT_APPLICABLE", "evidence": []}
    no_pass["acceptance_matrix"][0]["status"] = "NOT_APPLICABLE"
    no_pass["acceptance_matrix"][0]["evidence"] = []
    negative_cases["no-pass"] = (no_pass, True, True)

    invalid_none_mix = copy.deepcopy(completed)
    invalid_none_mix["side_effects_performed"] = ["NONE", "CLOUD_MUTATION"]
    negative_cases["none-side-effect-mix"] = (invalid_none_mix, True, True)

    plan_only_completed = copy.deepcopy(completed)
    plan_only_completed["execution_mode"] = "PLAN_ONLY"
    negative_cases["plan-only-completed"] = (plan_only_completed, True, True)

    r3_authorization = {
        "risk": "R3_CLOUD_MUTATION",
        "scope": "validator cloud mutation self-test",
        "granted_at": "2026-08-23T00:00:00+08:00",
        "source": "validator self-test",
        "note": "synthetic structured authorization evidence for schema testing only",
    }
    plan_only_cloud = copy.deepcopy(completed)
    plan_only_cloud["status"] = "PARTIAL"
    plan_only_cloud["execution_mode"] = "PLAN_ONLY"
    plan_only_cloud["side_effects_performed"] = ["CLOUD_MUTATION"]
    plan_only_cloud["authorization_evidence"] = [r3_authorization]
    plan_only_cloud["verification"]["cloud"] = {
        "status": "PASS",
        "evidence": ["validator synthetic cloud check"],
    }
    negative_cases["plan-only-cloud-mutation"] = (plan_only_cloud, True, True)

    requested_missing = copy.deepcopy(completed)
    requested_missing["requested_capabilities"] = ["selftest.missing"]
    negative_cases["requested-capability-missing-after"] = (requested_missing, False, True)

    unstructured_topology = copy.deepcopy(completed)
    unstructured_topology["topology_decision"] = {
        "status": "RESOLVED",
        "source": "legacy unstructured snapshot",
        "note": "expected negative",
    }
    negative_cases["unstructured-topology"] = (unstructured_topology, True, False)

    unstructured_cloud = copy.deepcopy(completed)
    unstructured_cloud["cloud_model_plan"] = {
        "status": "NOT_APPLICABLE",
        "source": "legacy unstructured snapshot",
        "note": "expected negative",
    }
    negative_cases["unstructured-cloud-plan"] = (unstructured_cloud, True, False)

    cloud_without_r3 = copy.deepcopy(completed)
    cloud_without_r3["side_effects_performed"] = ["CLOUD_MUTATION"]
    cloud_without_r3["verification"]["cloud"] = {
        "status": "PASS",
        "evidence": ["validator synthetic cloud check"],
    }
    negative_cases["cloud-mutation-without-r3"] = (cloud_without_r3, True, True)

    cloud_not_run = copy.deepcopy(cloud_without_r3)
    cloud_not_run["authorization_evidence"] = [r3_authorization]
    cloud_not_run["verification"]["cloud"] = {"status": "NOT_RUN", "evidence": []}
    negative_cases["cloud-mutation-not-run"] = (cloud_not_run, True, True)

    r4_authorization = {
        "risk": "R4_FLASH_OR_PHYSICAL",
        "scope": "validator physical mutation self-test",
        "granted_at": "2026-08-23T00:00:00+08:00",
        "source": "validator self-test",
        "note": "synthetic structured authorization evidence for schema testing only",
    }
    physical_without_r4 = copy.deepcopy(completed)
    physical_without_r4["side_effects_performed"] = ["FLASH"]
    physical_without_r4["verification"]["physical"] = {
        "status": "PASS",
        "evidence": ["validator synthetic physical check"],
    }
    negative_cases["flash-without-r4"] = (physical_without_r4, True, True)

    physical_not_run = copy.deepcopy(physical_without_r4)
    physical_not_run["authorization_evidence"] = [r4_authorization]
    physical_not_run["verification"]["physical"] = {"status": "NOT_RUN", "evidence": []}
    negative_cases["flash-physical-not-run"] = (physical_not_run, True, True)

    for name, (document, expect_schema_rejection, expect_semantic_rejection) in negative_cases.items():
        schema_rejected = bool(list(validator.iter_errors(document)))
        semantic_rejected = bool(_result_semantic_errors(document, name))
        if expect_schema_rejection and not schema_rejected:
            errors.append(f"EngineeringResult completion self-test {name!r}: schema accepted negative case")
        if not expect_schema_rejection and schema_rejected:
            errors.append(
                f"EngineeringResult completion self-test {name!r}: schema rejected semantic-only control"
            )
        if expect_semantic_rejection and not semantic_rejected:
            errors.append(f"EngineeringResult completion self-test {name!r}: semantic guard accepted negative case")
        if not expect_semantic_rejection and semantic_rejected:
            errors.append(
                f"EngineeringResult completion self-test {name!r}: semantic guard rejected schema-only control"
            )
    return errors


def _task_semantic_errors(
    document: dict[str, Any], label: str, logical_ids: set[str]
) -> list[str]:
    errors = _capability_snapshot_semantic_errors(document, label)
    errors.extend(_cloud_product_semantic_errors(document.get("cloud_model_plan", {}), label))
    errors.extend(_task_local_artifact_reference_errors(document, label))
    task_type = str(document.get("type", ""))
    target_device = str(document.get("target_device", ""))
    classification = document.get("classification", {})

    if task_type == "CREATE_DEVICE":
        expected_draft = f"engineering/examples/{target_device}.manifest.yaml"
        if classification.get("draft_manifest_path") != expected_draft:
            errors.append(
                f"{label}: CREATE_DEVICE draft_manifest_path must equal {expected_draft!r}"
            )
    elif task_type == "EVOLVE_DEVICE":
        expected_registry = f"engineering/registry/devices/{target_device}.yaml"
        if classification.get("registry_manifest_path") != expected_registry:
            errors.append(
                f"{label}: EVOLVE_DEVICE registry_manifest_path must equal {expected_registry!r}"
            )

    for collection in ("plan", "known_facts", "source_consistency", "acceptance_matrix"):
        errors.extend(_duplicate_id_errors(document.get(collection, []), "id", collection, label))

    if task_type == "EVOLVE_DEVICE":
        capabilities_before = document.get("capabilities_before", [])
        capabilities_after = document.get("capabilities_after", [])
        before_by_id = {
            str(item.get("capability_id", "")): item for item in capabilities_before
        }
        after_by_id = {
            str(item.get("capability_id", "")): item for item in capabilities_after
        }
        requested = {str(item) for item in document.get("requested_capabilities", [])}
        missing_requested = requested - set(after_by_id)
        if missing_requested:
            errors.append(
                f"{label}: capabilities_after missing requested capabilities "
                f"{sorted(missing_requested)}"
            )
        if not any(
            before_by_id.get(capability_id) != after_by_id.get(capability_id)
            for capability_id in requested
        ):
            errors.append(
                f"{label}: EVOLVE_DEVICE must record an observable requested capability change"
            )

    topology = document.get("topology_decision", {})
    topology_nodes = topology.get("nodes", [])
    topology_ids = [str(item.get("logical_device_id", "")) for item in topology_nodes]
    if len(topology_ids) != len(set(topology_ids)):
        errors.append(f"{label}: topology node logical_device_id values must be unique")
    target_nodes = [
        item for item in topology_nodes if str(item.get("logical_device_id", "")) == target_device
    ]
    if len(target_nodes) != 1:
        errors.append(f"{label}: topology must include target_device {target_device!r} exactly once")
    else:
        target_node = target_nodes[0]
        if target_node.get("change_kind") != task_type:
            errors.append(
                f"{label}: target topology node change_kind must equal task type {task_type!r}"
            )
        expected_manifest = (
            classification.get("draft_manifest_path")
            if task_type == "CREATE_DEVICE"
            else classification.get("registry_manifest_path")
        )
        if target_node.get("manifest_path") != expected_manifest:
            errors.append(
                f"{label}: target topology node manifest_path must match classification path"
            )

    node_by_id = {
        str(item.get("logical_device_id", "")): item for item in topology_nodes
    }
    sle_links = [item for item in topology.get("links", []) if item.get("transport") == "SLE"]
    connected_tg = False
    for link in sle_links:
        from_id = str(link.get("from", ""))
        to_id = str(link.get("to", ""))
        if from_id not in node_by_id or to_id not in node_by_id:
            errors.append(f"{label}: SLE link endpoints must both exist in topology nodes")
            continue
        if from_id == to_id:
            errors.append(f"{label}: SLE link must not be a self-loop")
            continue
        roles = {node_by_id[from_id].get("role"), node_by_id[to_id].get("role")}
        if roles != {"SLE_T_NODE", "SLE_G_BRIDGE"}:
            errors.append(f"{label}: every SLE link must connect the declared T and G nodes")
            continue
        connected_tg = True
    if topology.get("status") == "RESOLVED" and topology.get("selected") == "SLE_BRIDGE":
        t_ids = {
            node_id for node_id, item in node_by_id.items() if item.get("role") == "SLE_T_NODE"
        }
        g_ids = {
            node_id for node_id, item in node_by_id.items() if item.get("role") == "SLE_G_BRIDGE"
        }
        if len(t_ids) != 1 or len(g_ids) != 1:
            errors.append(f"{label}: SLE_BRIDGE requires exactly one T node and one G node")
        if not sle_links:
            errors.append(f"{label}: SLE_BRIDGE requires an explicit SLE T/G link")
        if not connected_tg:
            errors.append(f"{label}: SLE_BRIDGE has no valid link connecting its T and G nodes")

    allowed_acceptance_devices = set(topology_ids) | logical_ids
    for row in document.get("acceptance_matrix", []):
        row_devices = {
            str(item)
            for item in row.get("subject_devices", []) + row.get("unaffected_devices", [])
        }
        unknown_devices = row_devices - allowed_acceptance_devices
        if unknown_devices:
            errors.append(
                f"{label}: acceptance row {row.get('id')!r} references devices outside "
                f"topology and active Manifests {sorted(unknown_devices)}"
            )
    return errors


def _local_artifact_reference_errors(
    values: list[Any], label: str, field: str
) -> list[str]:
    errors: list[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str):
            continue
        normalized = value.replace("\\", "/").casefold()
        if normalized.startswith(".local/") or "/.local/" in normalized:
            errors.append(
                f"{label}:{field}[{index}] must summarize local-only evidence instead of "
                f"referencing .local artifacts"
            )
    return errors


def _task_local_artifact_reference_errors(document: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    classification = document.get("classification", {})
    if isinstance(classification, dict):
        evidence = classification.get("evidence", [])
        if isinstance(evidence, list):
            errors.extend(_local_artifact_reference_errors(evidence, label, "classification.evidence"))

    for collection in ("capabilities_before", "capabilities_after"):
        for item_index, item in enumerate(document.get(collection, [])):
            if not isinstance(item, dict):
                continue
            verification = item.get("verification", {})
            if not isinstance(verification, dict):
                continue
            sources = verification.get("sources", [])
            if isinstance(sources, list):
                errors.extend(
                    _local_artifact_reference_errors(
                        sources,
                        label,
                        f"{collection}.{item_index}.verification.sources",
                    )
                )

    for item_index, item in enumerate(document.get("known_facts", [])):
        if isinstance(item, dict):
            errors.extend(
                _local_artifact_reference_errors(
                    [item.get("source")], label, f"known_facts.{item_index}.source"
                )
            )
    for item_index, item in enumerate(document.get("missing_information", [])):
        if isinstance(item, dict) and isinstance(item.get("evidence"), list):
            errors.extend(
                _local_artifact_reference_errors(
                    item["evidence"], label, f"missing_information.{item_index}.evidence"
                )
            )

    cloud_plan = document.get("cloud_model_plan", {})
    if isinstance(cloud_plan, dict):
        for item_index, item in enumerate(cloud_plan.get("products", [])):
            if isinstance(item, dict) and isinstance(item.get("evidence"), list):
                errors.extend(
                    _local_artifact_reference_errors(
                        item["evidence"], label, f"cloud_model_plan.products.{item_index}.evidence"
                    )
                )
        exact_apply = cloud_plan.get("exact_apply", {})
        if isinstance(exact_apply, dict) and isinstance(exact_apply.get("evidence"), list):
            errors.extend(
                _local_artifact_reference_errors(
                    exact_apply["evidence"], label, "cloud_model_plan.exact_apply.evidence"
                )
            )

    for item_index, item in enumerate(document.get("acceptance_matrix", [])):
        if isinstance(item, dict) and isinstance(item.get("evidence"), list):
            errors.extend(
                _local_artifact_reference_errors(
                    item["evidence"], label, f"acceptance_matrix.{item_index}.evidence"
                )
            )
    return errors


def _task_semantic_self_test() -> list[str]:
    current_capability = {
        "capability_id": "selftest.current",
        "lifecycle": "CURRENT",
        "provider": "synthetic_existing_device",
        "definition": {"semantics": "synthetic current capability"},
        "verification": {"status": "VERIFIED", "evidence_level": "E1", "sources": ["self-test"]},
    }
    target_capability = {
        "capability_id": "selftest.target",
        "lifecycle": "TARGET",
        "provider": None,
        "definition": {"semantics": "synthetic target capability"},
        "verification": {"status": "UNKNOWN", "evidence_level": "E0", "sources": ["self-test"]},
    }
    valid = {
        "type": "EVOLVE_DEVICE",
        "target_device": "synthetic_existing_device",
        "requested_capabilities": ["selftest.target"],
        "classification": {
            "registry_manifest_path": "engineering/registry/devices/synthetic_existing_device.yaml",
            "draft_manifest_path": None,
        },
        "capabilities_before": [current_capability],
        "capabilities_after": [copy.deepcopy(current_capability), target_capability],
        "plan": [{"id": "P0"}],
        "known_facts": [{"id": "F0"}],
        "source_consistency": [{"id": "S0"}],
        "topology_decision": {
            "status": "RESOLVED",
            "selected": "DIRECT_IOTDA",
            "nodes": [
                {
                    "logical_device_id": "synthetic_existing_device",
                    "role": "DIRECT_NODE",
                    "change_kind": "EVOLVE_DEVICE",
                    "manifest_path": "engineering/registry/devices/synthetic_existing_device.yaml",
                }
            ],
            "links": [],
        },
        "acceptance_matrix": [
            {
                "id": "A0",
                "subject_devices": ["synthetic_existing_device"],
                "unaffected_devices": [],
            }
        ],
    }
    active_ids = {"synthetic_existing_device", "synthetic_bridge_device"}
    errors: list[str] = []
    if _task_semantic_errors(valid, "task-positive-control", active_ids):
        errors.append("EngineeringTask semantic self-test: positive control was rejected")

    negative_cases: dict[str, dict[str, Any]] = {}
    unchanged = copy.deepcopy(valid)
    unchanged["capabilities_after"] = copy.deepcopy(unchanged["capabilities_before"])
    negative_cases["before-after-identical"] = unchanged

    duplicate_capability = copy.deepcopy(valid)
    duplicate_item = copy.deepcopy(duplicate_capability["capabilities_after"][1])
    duplicate_item["definition"]["semantics"] = "different payload with duplicate id"
    duplicate_capability["capabilities_after"].append(duplicate_item)
    negative_cases["duplicate-capability-id"] = duplicate_capability

    target_unknown_provider = copy.deepcopy(valid)
    target_unknown_provider["capabilities_after"][1]["provider"] = "synthetic_candidate"
    negative_cases["target-unknown-provider"] = target_unknown_provider

    wrong_registry_path = copy.deepcopy(valid)
    wrong_registry_path["classification"]["registry_manifest_path"] = (
        "engineering/registry/devices/different_device.yaml"
    )
    negative_cases["wrong-evolve-registry-path"] = wrong_registry_path

    wrong_change_kind = copy.deepcopy(valid)
    wrong_change_kind["topology_decision"]["nodes"][0]["change_kind"] = "CREATE_DEVICE"
    negative_cases["wrong-target-change-kind"] = wrong_change_kind

    for collection in ("plan", "known_facts", "source_consistency", "acceptance_matrix"):
        duplicate_id = copy.deepcopy(valid)
        duplicate_id[collection].append(copy.deepcopy(duplicate_id[collection][0]))
        negative_cases[f"duplicate-{collection}-id"] = duplicate_id

    unknown_acceptance_device = copy.deepcopy(valid)
    unknown_acceptance_device["acceptance_matrix"][0]["unaffected_devices"] = [
        "synthetic_unlisted_device"
    ]
    negative_cases["unknown-acceptance-device"] = unknown_acceptance_device

    create_valid = copy.deepcopy(valid)
    create_valid["type"] = "CREATE_DEVICE"
    create_valid["target_device"] = "synthetic_new_device"
    create_valid["classification"] = {
        "registry_manifest_path": None,
        "draft_manifest_path": "engineering/examples/synthetic_new_device.manifest.yaml",
    }
    create_valid.pop("capabilities_before")
    create_valid["topology_decision"]["nodes"] = [
        {
            "logical_device_id": "synthetic_new_device",
            "role": "DIRECT_NODE",
            "change_kind": "CREATE_DEVICE",
            "manifest_path": "engineering/examples/synthetic_new_device.manifest.yaml",
        }
    ]
    create_valid["acceptance_matrix"][0]["subject_devices"] = ["synthetic_new_device"]
    if _task_semantic_errors(create_valid, "task-create-positive-control", active_ids):
        errors.append("EngineeringTask semantic self-test: CREATE positive control was rejected")
    wrong_draft_path = copy.deepcopy(create_valid)
    wrong_draft_path["classification"]["draft_manifest_path"] = (
        "engineering/examples/different_device.manifest.yaml"
    )
    negative_cases["wrong-create-draft-path"] = wrong_draft_path

    sle_valid = copy.deepcopy(valid)
    sle_valid["topology_decision"]["selected"] = "SLE_BRIDGE"
    sle_valid["topology_decision"]["nodes"][0]["role"] = "SLE_T_NODE"
    sle_valid["topology_decision"]["nodes"].append(
        {
            "logical_device_id": "synthetic_bridge_device",
            "role": "SLE_G_BRIDGE",
            "change_kind": "UNCHANGED",
            "manifest_path": "engineering/registry/devices/synthetic_bridge_device.yaml",
        }
    )
    sle_valid["topology_decision"]["links"] = [
        {"from": "synthetic_existing_device", "to": "synthetic_bridge_device", "transport": "SLE"}
    ]
    if _task_semantic_errors(sle_valid, "task-sle-positive-control", active_ids):
        errors.append("EngineeringTask semantic self-test: SLE positive control was rejected")

    missing_endpoint = copy.deepcopy(sle_valid)
    missing_endpoint["topology_decision"]["links"][0]["to"] = "synthetic_missing_device"
    negative_cases["sle-missing-endpoint"] = missing_endpoint

    self_loop = copy.deepcopy(sle_valid)
    self_loop["topology_decision"]["links"][0]["to"] = "synthetic_existing_device"
    negative_cases["sle-self-loop"] = self_loop

    not_tg = copy.deepcopy(sle_valid)
    not_tg["topology_decision"]["nodes"].append(
        {
            "logical_device_id": "synthetic_peer_device",
            "role": "EXISTING_PEER",
            "change_kind": "UNCHANGED",
            "manifest_path": None,
        }
    )
    not_tg["topology_decision"]["links"][0]["to"] = "synthetic_peer_device"
    negative_cases["sle-not-tg"] = not_tg

    for name, document in negative_cases.items():
        if not _task_semantic_errors(document, name, active_ids):
            errors.append(f"EngineeringTask semantic self-test {name!r}: accepted negative case")
    return errors


def _example_fixture_binding_self_test() -> list[str]:
    errors: list[str] = []
    if _example_fixture_binding_errors({"active_task": None}, [], {}, "positive-control"):
        errors.append("Inactive-task fixture self-test: empty fixture set was rejected")
    if not _example_fixture_binding_errors(
        {"active_task": None},
        ["engineering/examples/nested/future-device.txt"],
        {},
        "negative-control",
    ):
        errors.append("Inactive-task fixture self-test: nested pre-seeded file was accepted")
    active_path = "engineering/examples/synthetic_current_device.task.yaml"
    active_project = {
        "active_task": {"task_id": "synthetic-current-task", "task_path": active_path}
    }
    if _example_fixture_binding_errors(
        active_project,
        [
            active_path,
            "engineering/examples/synthetic_current_device.manifest.yaml",
            "engineering/examples/synthetic_current_device.cloud-change-plan.json",
            "engineering/examples/synthetic_current_device.device-deployment-preflight.json",
            "engineering/examples/archive/synthetic_old_device.task.yaml",
        ],
        {active_path: "synthetic-current-task"},
        "active-control",
    ):
        errors.append("Inactive-task fixture self-test: active task fixture with archived history was rejected")
    if not _example_fixture_binding_errors(
        {"active_task": {"task_id": "different-task", "task_path": active_path}},
        [active_path],
        {active_path: "synthetic-current-task"},
        "mismatch-control",
    ):
        errors.append("Inactive-task fixture self-test: mismatched active task was accepted")
    return errors


def _git_head() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def _git_expanded_dirty_paths() -> tuple[set[str], str | None]:
    completed = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "status",
            "--porcelain=v1",
            "-z",
            "-uall",
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
    )
    if completed.returncode != 0:
        stderr = completed.stderr.decode("utf-8", errors="replace").strip()
        return set(), f"expanded git status failed with exit {completed.returncode}: {stderr}"

    fields = completed.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    paths: set[str] = set()
    index = 0
    while index < len(fields):
        record = fields[index]
        index += 1
        if not record:
            continue
        if len(record) < 4 or record[2] != " ":
            return set(), f"malformed porcelain -z record: {record!r}"
        status = record[:2]
        path = record[3:].replace("\\", "/")
        if not path:
            return set(), f"empty path in porcelain -z record: {record!r}"
        paths.add(path)
        if "R" in status or "C" in status:
            if index >= len(fields) or not fields[index]:
                return set(), f"rename/copy record is missing its source path: {record!r}"
            index += 1
    return paths, None


def _files_changed_inventory_errors(
    declared_paths: list[str], actual_paths: set[str], label: str
) -> list[str]:
    declared = set(declared_paths)
    missing = sorted(actual_paths - declared)
    extra = sorted(declared - actual_paths)
    if not missing and not extra and len(declared_paths) == len(declared):
        return []
    return [
        f"{label}: files_changed must equal expanded current Git-visible paths "
        f"(declared={len(declared)} actual={len(actual_paths)} "
        f"missing={missing} extra={extra})"
    ]


def _result_files_changed_inventory_self_test() -> list[str]:
    errors: list[str] = []
    actual = {"tracked.txt", "nested/one.txt", "nested/two.txt"}
    if _files_changed_inventory_errors(sorted(actual), actual, "positive-control"):
        errors.append("EngineeringResult files_changed inventory self-test rejected exact equality")
    if not _files_changed_inventory_errors(
        ["tracked.txt", "nested/one.txt"], actual, "missing-control"
    ):
        errors.append("EngineeringResult files_changed inventory self-test accepted a missing path")
    if not _files_changed_inventory_errors(
        sorted(actual | {"stale.txt"}), actual, "extra-control"
    ):
        errors.append("EngineeringResult files_changed inventory self-test accepted an extra path")
    return errors


def _memory_source_path_errors(source: str, label: str) -> tuple[list[str], Path | None]:
    errors: list[str] = []
    if not source:
        return [f"{label}: evidence source is required"], None
    if "\\" in source:
        errors.append(f"{label}: evidence source must use repository-relative POSIX separators")
    if ABSOLUTE_PATH_RE.search(source) or source.startswith("//"):
        errors.append(f"{label}: absolute evidence source is forbidden")
    if ":" in source or "#" in source:
        errors.append(f"{label}: source and locator must be stored separately")
    raw_parts = source.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        errors.append(f"{label}: evidence source must be canonical and must not contain traversal")
    canonical = PurePosixPath(source).as_posix()
    if canonical != source:
        errors.append(f"{label}: evidence source is not canonical: {source!r}")

    lowered = source.lower()
    if any(lowered.startswith(prefix.lower()) for prefix in MEMORY_FORBIDDEN_SOURCE_PREFIXES):
        errors.append(f"{label}: source {source!r} is not an allowed durable memory source")
    if lowered in {item.lower() for item in MEMORY_FORBIDDEN_SOURCE_FILES}:
        errors.append(f"{label}: current-state file {source!r} cannot be Engineering Memory evidence")
    if MEMORY_CHAT_OR_ATTACHMENT_RE.search(source):
        errors.append(f"{label}: chat, transcript and attachment sources are forbidden")
    if PurePosixPath(source).suffix.lower() in MEMORY_RAW_LOG_SUFFIXES:
        errors.append(f"{label}: raw log sources are forbidden")

    if errors:
        return errors, None
    candidate = (REPO_ROOT / Path(*PurePosixPath(source).parts)).resolve()
    repository_root = REPO_ROOT.resolve()
    if not candidate.is_relative_to(repository_root):
        return [f"{label}: resolved evidence source escapes the repository"], None
    if not candidate.is_file():
        return [f"{label}: evidence source is missing or is not a file: {source}"], None
    return [], candidate


def _git_revision_exists(commit: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return False
    completed = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
    )
    return completed.returncode == 0


def _git_source_at_revision(commit: str, source: str) -> bytes | None:
    completed = subprocess.run(
        ["git", "show", f"{commit}:{source}"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
    )
    return completed.stdout if completed.returncode == 0 else None


def _memory_semantic_errors(document: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    memories = document.get("memories", [])
    memory_ids = [str(item.get("memory_id", "")) for item in memories]
    if len(memory_ids) != len(set(memory_ids)):
        errors.append(f"{label}: memory_id values must be unique")
    memories_by_id = {str(item.get("memory_id", "")): item for item in memories}

    for memory in memories:
        memory_id = str(memory.get("memory_id", ""))
        memory_label = f"{label}:{memory_id}"
        status = str(memory.get("status", ""))
        root_cause = memory.get("root_cause")
        evidence_items = memory.get("evidence", [])
        supersedes = [str(item) for item in memory.get("supersedes", [])]
        superseded_by = memory.get("superseded_by")

        if status == "ACTIVE":
            if not isinstance(root_cause, str) or not root_cause.strip():
                errors.append(f"{memory_label}: ACTIVE memory requires a supported root_cause")
            qualifying = [
                item
                for item in evidence_items
                if item.get("level") in {"E1", "E2", "E3", "E4", "E5"}
                and item.get("result") in {"PASS", "OBSERVED"}
            ]
            if not qualifying:
                errors.append(f"{memory_label}: ACTIVE memory requires passing or observed E1+ evidence")
            if any(item.get("result") not in {"PASS", "OBSERVED"} for item in evidence_items):
                errors.append(f"{memory_label}: ACTIVE memory cannot retain PARTIAL or FAIL evidence")
        if status == "CANDIDATE" and supersedes:
            errors.append(f"{memory_label}: CANDIDATE cannot supersede an existing memory")

        if memory_id in supersedes or superseded_by == memory_id:
            errors.append(f"{memory_label}: self supersession is forbidden")
        if status == "SUPERSEDED":
            if not isinstance(superseded_by, str) or superseded_by not in memories_by_id:
                errors.append(f"{memory_label}: SUPERSEDED memory requires an existing superseded_by target")
            elif memory_id not in memories_by_id[superseded_by].get("supersedes", []):
                errors.append(f"{memory_label}: superseded_by relationship must be reciprocal")
        elif superseded_by is not None:
            errors.append(f"{memory_label}: only SUPERSEDED memory may set superseded_by")
        for related_id in supersedes:
            related = memories_by_id.get(related_id)
            if related is None:
                errors.append(f"{memory_label}: unknown supersedes id {related_id!r}")
                continue
            if related.get("status") != "SUPERSEDED" or related.get("superseded_by") != memory_id:
                errors.append(f"{memory_label}: supersedes relationship with {related_id!r} must be reciprocal")

        serialized = json.dumps(memory, ensure_ascii=False)
        if re.search(
            r"(?i)(?:[A-Z]:[\\/]|\\\\[^\\\s]+[\\/]|(?:^|[\"'\s])/(?:Users|home|tmp)/)",
            serialized,
        ):
            errors.append(f"{memory_label}: local absolute paths are forbidden")

        for index, evidence in enumerate(evidence_items):
            evidence_label = f"{memory_label}:evidence[{index}]"
            source = str(evidence.get("source", ""))
            locator = str(evidence.get("locator", ""))
            source_errors, source_path = _memory_source_path_errors(source, evidence_label)
            errors.extend(source_errors)
            if source_path is None:
                continue
            try:
                source_bytes = source_path.read_bytes()
                source_text = source_bytes.decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{evidence_label}: evidence source must be readable UTF-8 text: {exc}")
                continue
            if locator not in source_text:
                errors.append(f"{evidence_label}: locator is absent from current source")

            revision = evidence.get("repository_revision", {})
            revision_kind = str(revision.get("kind", ""))
            commit = str(revision.get("commit", ""))
            if not _git_revision_exists(commit):
                errors.append(f"{evidence_label}: repository revision is not an existing commit")
                committed_text = ""
            elif revision_kind == "GIT_COMMIT":
                committed_bytes = _git_source_at_revision(commit, source)
                if committed_bytes is None:
                    errors.append(f"{evidence_label}: source does not exist at repository revision {commit}")
                    committed_text = ""
                else:
                    try:
                        committed_text = committed_bytes.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        errors.append(f"{evidence_label}: committed source is not UTF-8 text: {exc}")
                        committed_text = ""
                    if locator not in committed_text:
                        errors.append(f"{evidence_label}: locator is absent at repository revision {commit}")
            elif revision_kind == "WORKTREE":
                committed_text = source_text
                expected_hash = str(revision.get("content_sha256", ""))
                actual_hash = hashlib.sha256(source_bytes).hexdigest()
                if expected_hash != actual_hash:
                    errors.append(
                        f"{evidence_label}: WORKTREE content_sha256 mismatch; evidence must be reverified"
                    )
            else:
                committed_text = ""
                errors.append(f"{evidence_label}: unknown repository revision kind {revision_kind!r}")

            artifact = evidence.get("artifact")
            if evidence.get("level") in MEMORY_EVIDENCE_LEVELS_REQUIRING_ARTIFACT and not artifact:
                errors.append(f"{evidence_label}: E2+ evidence requires a firmware hash or evidence ID")
            if isinstance(artifact, dict):
                evidence_id = artifact.get("evidence_id")
                firmware_hash = artifact.get("firmware_sha256")
                if evidence_id is not None:
                    evidence_id = str(evidence_id)
                    if (
                        ABSOLUTE_PATH_RE.search(evidence_id)
                        or "\\" in evidence_id
                        or ".." in evidence_id.split("/")
                        or evidence_id.lower().startswith(".local/")
                    ):
                        errors.append(f"{evidence_label}: artifact evidence_id must be a sanitized identifier")
                    elif evidence_id not in source_text or (
                        committed_text and evidence_id not in committed_text
                    ):
                        errors.append(f"{evidence_label}: artifact evidence_id is not anchored by its source")
                if firmware_hash is not None:
                    firmware_hash = str(firmware_hash)
                    if firmware_hash not in source_text or (
                        committed_text and firmware_hash not in committed_text
                    ):
                        errors.append(f"{evidence_label}: firmware hash is not anchored by its source")

    for memory_id in memory_ids:
        seen: set[str] = set()
        current = memory_id
        while current:
            if current in seen:
                errors.append(f"{label}:{memory_id}: superseded_by cycle detected")
                break
            seen.add(current)
            next_id = memories_by_id.get(current, {}).get("superseded_by")
            current = str(next_id) if next_id is not None else ""
    return errors


def _memory_active_count_errors(
    memory_document: dict[str, Any], project_document: dict[str, Any], label: str
) -> list[str]:
    actual = sum(item.get("status") == "ACTIVE" for item in memory_document.get("memories", []))
    configured = (
        project_document.get("modules", {})
        .get("engineering_harness", {})
        .get("engineering_memory", {})
        .get("active_records")
    )
    if configured != actual:
        return [f"{label}: book/project.json active_records={configured!r}, actual ACTIVE={actual}"]
    return []


def _memory_semantic_self_test() -> list[str]:
    head = _git_head()
    errors: list[str] = []
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        return ["EngineeringMemory semantic self-test: cannot resolve git HEAD"]
    evidence = {
        "kind": "TEST",
        "level": "E1",
        "source": "gateway/tests/test_command.py",
        "locator": "def test_ack_without_shadow_readback_is_unknown",
        "assertion": "synthetic evidence anchor",
        "result": "PASS",
        "verified_at": "2026-08-23T20:33:58+08:00",
        "repository_revision": {
            "kind": "GIT_COMMIT",
            "commit": head,
            "content_sha256": None,
        },
        "artifact": None,
    }
    memory = {
        "memory_id": "selftest.active",
        "title": "synthetic active memory",
        "status": "ACTIVE",
        "status_reason": "synthetic positive control",
        "category": "FAILURE_PATTERN",
        "scope": {
            "layers": ["TEST"],
            "modules": ["gateway"],
            "environments": [],
            "keywords": ["synthetic"],
        },
        "problem": {"symptoms": ["synthetic symptom"], "context": "synthetic context"},
        "root_cause": "synthetic supported cause",
        "resolution": {"actions": ["synthetic action"], "stop_conditions": []},
        "applicability": {"when": ["synthetic condition"], "not_when": []},
        "evidence": [evidence],
        "limitations": [],
        "supersedes": [],
        "superseded_by": None,
        "created_at": "2026-08-23T21:00:00+08:00",
        "updated_at": "2026-08-23T21:00:00+08:00",
    }
    valid = {"schema_version": "1.0", "memories": [memory]}
    schema = _load(SCHEMA_ROOT / "engineering-memory.schema.json")
    schema_validator = Draft202012Validator(schema)
    if list(schema_validator.iter_errors(valid)) or _memory_semantic_errors(
        valid, "memory-positive-control"
    ):
        errors.append("EngineeringMemory semantic self-test: ACTIVE positive control was rejected")

    candidate = copy.deepcopy(memory)
    candidate["memory_id"] = "selftest.candidate"
    candidate["status"] = "CANDIDATE"
    candidate["status_reason"] = "cause not yet proven"
    candidate["root_cause"] = None
    candidate["evidence"][0]["level"] = "E0"
    candidate["evidence"][0]["result"] = "OBSERVED"
    candidate_document = {"schema_version": "1.0", "memories": [candidate]}
    if list(schema_validator.iter_errors(candidate_document)) or _memory_semantic_errors(
        candidate_document, "memory-candidate-positive-control"
    ):
        errors.append("EngineeringMemory semantic self-test: isolated CANDIDATE was rejected")

    old = copy.deepcopy(memory)
    old["memory_id"] = "selftest.old"
    old["status"] = "SUPERSEDED"
    old["status_reason"] = "replaced by selftest.new"
    old["superseded_by"] = "selftest.new"
    new = copy.deepcopy(memory)
    new["memory_id"] = "selftest.new"
    new["supersedes"] = ["selftest.old"]
    supersession_valid = {"schema_version": "1.0", "memories": [old, new]}
    if list(schema_validator.iter_errors(supersession_valid)) or _memory_semantic_errors(
        supersession_valid, "memory-supersession-positive-control"
    ):
        errors.append("EngineeringMemory semantic self-test: reciprocal supersession was rejected")

    negative_cases: dict[str, dict[str, Any]] = {}
    active_e0 = copy.deepcopy(valid)
    active_e0["memories"][0]["evidence"][0]["level"] = "E0"
    negative_cases["active-e0"] = active_e0
    active_partial = copy.deepcopy(valid)
    active_partial["memories"][0]["evidence"][0]["result"] = "PARTIAL"
    negative_cases["active-partial"] = active_partial
    active_null_cause = copy.deepcopy(valid)
    active_null_cause["memories"][0]["root_cause"] = None
    negative_cases["active-null-root-cause"] = active_null_cause
    traversal = copy.deepcopy(candidate_document)
    traversal["memories"][0]["evidence"][0]["source"] = "../README.md"
    negative_cases["source-traversal"] = traversal
    backslash = copy.deepcopy(candidate_document)
    backslash["memories"][0]["evidence"][0]["source"] = "gateway\\tests\\test_command.py"
    negative_cases["source-backslash"] = backslash
    runtime_memory = copy.deepcopy(candidate_document)
    runtime_memory["memories"][0]["evidence"][0]["source"] = "agent/src/memory/event_memory.cj"
    negative_cases["runtime-memory-source"] = runtime_memory
    future_example = copy.deepcopy(candidate_document)
    future_example["memories"][0]["evidence"][0]["source"] = (
        "engineering/examples/future-device.task.yaml"
    )
    negative_cases["future-example-source"] = future_example
    chat_source = copy.deepcopy(candidate_document)
    chat_source["memories"][0]["evidence"][0]["source"] = "book/future-chat-transcript.md"
    negative_cases["chat-source"] = chat_source
    missing_locator = copy.deepcopy(candidate_document)
    missing_locator["memories"][0]["evidence"][0]["locator"] = "missing synthetic locator"
    negative_cases["missing-locator"] = missing_locator
    bad_hash = copy.deepcopy(candidate_document)
    bad_hash["memories"][0]["evidence"][0]["repository_revision"] = {
        "kind": "WORKTREE",
        "commit": head,
        "content_sha256": "0" * 64,
    }
    negative_cases["worktree-hash-mismatch"] = bad_hash
    nonreciprocal = copy.deepcopy(supersession_valid)
    nonreciprocal["memories"][1]["supersedes"] = []
    negative_cases["nonreciprocal-supersession"] = nonreciprocal
    candidate_supersession = copy.deepcopy(supersession_valid)
    candidate_supersession["memories"][1]["status"] = "CANDIDATE"
    candidate_supersession["memories"][1]["status_reason"] = "replacement not yet proven"
    negative_cases["candidate-supersession"] = candidate_supersession

    for name, document in negative_cases.items():
        schema_errors = list(schema_validator.iter_errors(document))
        semantic_errors = _memory_semantic_errors(document, name)
        if not schema_errors and not semantic_errors:
            errors.append(f"EngineeringMemory semantic self-test {name!r}: accepted negative case")

    project_positive = {
        "modules": {"engineering_harness": {"engineering_memory": {"active_records": 1}}}
    }
    if _memory_active_count_errors(valid, project_positive, "memory-count-positive-control"):
        errors.append("EngineeringMemory semantic self-test: active count positive control was rejected")
    project_negative = copy.deepcopy(project_positive)
    project_negative["modules"]["engineering_harness"]["engineering_memory"]["active_records"] = 0
    if not _memory_active_count_errors(valid, project_negative, "memory-count-negative-control"):
        errors.append("EngineeringMemory semantic self-test: active count drift was accepted")
    return errors


def _custom_checks() -> tuple[list[str], list[str]]:
    errors: list[str] = []
    checked: list[str] = []

    def record(path: Path) -> bool:
        relative = str(path.relative_to(REPO_ROOT))
        if not path.is_file():
            errors.append(f"missing required file: {relative}")
            return False
        if relative not in checked:
            checked.append(relative)
        return True

    for required_path in (
        SCHEMA_ROOT / "cloud-change-plan.schema.json",
        SCHEMA_ROOT / "device-deployment-preflight.schema.json",
        ENGINEERING_ROOT / "scripts" / "plan_cloud_change.py",
        ENGINEERING_ROOT / "scripts" / "prepare_device_preflight.py",
        REPO_ROOT / "references" / "ws63" / "README.md",
        REPO_ROOT / "references" / "ws63" / "1-3-时空气候窗实验手册.docx",
        REPO_ROOT / "tools" / "extract_docx_text.py",
    ):
        record(required_path)

    example_root = ENGINEERING_ROOT / "examples"
    all_example_paths = sorted(path for path in example_root.rglob("*") if path.is_file())
    task_fixture_paths = [
        path
        for path in all_example_paths
        if path.name.endswith(".task.yaml") and _schema_valid(path, "engineering-task.schema.json")
    ]
    manifest_fixture_paths = [
        path for path in all_example_paths if path.name.endswith(".manifest.yaml")
        and _schema_valid(path, "device-manifest.schema.json")
    ]
    result_fixture_paths = [
        path
        for path in all_example_paths
        if path.name.endswith(".result.yaml") and _schema_valid(path, "engineering-result.schema.json")
    ]
    cloud_plan_fixture_paths = [
        path for path in all_example_paths if path.name.endswith(".cloud-change-plan.json")
        and _schema_valid(path, "cloud-change-plan.schema.json")
    ]
    preflight_fixture_paths = [
        path
        for path in all_example_paths
        if path.name.endswith(".device-deployment-preflight.json")
        and _schema_valid(path, "device-deployment-preflight.schema.json")
    ]
    all_example_relative = [str(path.relative_to(REPO_ROOT)).replace("\\", "/") for path in all_example_paths]
    task_documents_by_path = {
        str(path.relative_to(REPO_ROOT)).replace("\\", "/"): _load(path)
        for path in task_fixture_paths
    }
    active_task_ids_by_path = {
        path: str(document.get("task_id", ""))
        for path, document in task_documents_by_path.items()
        if _is_active_task_fixture_path(REPO_ROOT / path)
    }
    project_path = REPO_ROOT / "book" / "project.json"
    active_task_document: dict[str, Any] | None = None
    active_task_fixture_path: str | None = None
    if record(project_path):
        project_document = _load(project_path)
        errors.extend(
            _example_fixture_binding_errors(
                project_document, all_example_relative, active_task_ids_by_path, "book/project.json"
            )
        )
        active_task = project_document.get("active_task")
        if isinstance(active_task, dict):
            active_task_path = active_task.get("task_path")
            if isinstance(active_task_path, str) and active_task_path in active_task_ids_by_path:
                candidate = task_documents_by_path.get(active_task_path)
                if isinstance(candidate, dict):
                    active_task_document = candidate
                    active_task_fixture_path = active_task_path

    manifest_paths = sorted((ENGINEERING_ROOT / "registry" / "devices").glob("*.yaml"))
    manifests = {path.stem: _load(path) for path in manifest_paths}
    logical_ids: dict[str, str] = {}
    asset_ids: set[str] = set()
    for stem, document in manifests.items():
        identity = document["identity"]
        logical_id_value = _known_value(identity, "logical_device_id")
        asset_id_value = _known_value(identity, "asset_id")
        logical_id = str(logical_id_value or "")
        asset_id = str(asset_id_value or "")
        if not logical_id or _known_status(identity, "logical_device_id") != "VERIFIED":
            errors.append(
                f"engineering/registry/devices/{stem}.yaml: active logical_device_id must be VERIFIED"
            )
        # PARTIAL manifests document planned devices but must remain unbound
        # until physical PnP/identity evidence exists. Only VERIFIED manifests
        # are active physical baselines and therefore require BOUND.
        if document.get("status") == "VERIFIED" and identity.get("binding_status") != "BOUND":
            errors.append(
                f"engineering/registry/devices/{stem}.yaml: VERIFIED Manifest must have binding_status BOUND"
            )
        if stem != logical_id:
            errors.append(
                f"engineering/registry/devices/{stem}.yaml: filename must equal logical_device_id {logical_id!r}"
            )
        if logical_id in logical_ids:
            errors.append(f"duplicate logical_device_id: {logical_id}")
        logical_ids[logical_id] = stem
        if asset_id:
            if asset_id in asset_ids:
                errors.append(f"duplicate asset_id: {asset_id}")
            asset_ids.add(asset_id)

    for path in manifest_fixture_paths:
        document = _load(path)
        logical_id = str(_known_value(document["identity"], "logical_device_id") or "")
        expected_name = f"{logical_id}.manifest.yaml"
        if path.name != expected_name:
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: filename must equal {expected_name!r}"
            )

    all_manifest_paths = manifest_paths + manifest_fixture_paths
    for path in all_manifest_paths:
        document = _load(path)
        identity = document["identity"]
        topology = document["topology"]
        cloud = document["cloud"]
        logical_id = str(_known_value(identity, "logical_device_id") or "")
        topology_mode = _known_value(topology, "mode")
        topology_role = _known_value(topology, "role")
        representation = _known_value(cloud, "representation")
        bridge_id = _known_value(cloud, "bridge_logical_device_id")
        if topology_mode == "DIRECT_IOTDA":
            if topology_role != "DIRECT_NODE":
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: DIRECT_IOTDA requires role DIRECT_NODE"
                )
            if representation != "DIRECT_DEVICE":
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: DIRECT_IOTDA requires cloud representation DIRECT_DEVICE"
                )
            if bridge_id is not None:
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: direct node must not declare bridge_logical_device_id"
                )
        if topology_mode == "SLE_BRIDGE":
            if topology_role not in {"SLE_T_NODE", "SLE_G_BRIDGE"}:
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: SLE_BRIDGE requires a T or G role"
                )
            if not topology["links"]:
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: resolved SLE topology requires a peer link"
                )
            if topology_role == "SLE_T_NODE":
                if representation not in {"BRIDGE_AGGREGATED", "BRIDGE_SUBDEVICE"}:
                    errors.append(
                        f"{path.relative_to(REPO_ROOT)}: SLE T node requires an explicit bridge cloud representation"
                    )
                if not bridge_id:
                    errors.append(
                        f"{path.relative_to(REPO_ROOT)}: SLE T node requires bridge_logical_device_id"
                    )
        for link in topology["links"]:
            if link["peer_logical_device_id"] == logical_id:
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}: topology link must not point to the same logical_device_id"
                )

    capability_document = _load(ENGINEERING_ROOT / "registry" / "capabilities.yaml")
    capability_ids: set[str] = set()
    infrastructure_providers = {"agent", "gateway", "harmony"}
    for item in capability_document["capabilities"]:
        capability_id = str(item["capability_id"])
        if capability_id in capability_ids:
            errors.append(f"duplicate capability_id: {capability_id}")
        capability_ids.add(capability_id)
        provider_value = item.get("provider")
        provider = str(provider_value) if provider_value is not None else ""
        if (
            item["lifecycle"] == "CURRENT"
            and provider not in logical_ids
            and provider not in infrastructure_providers
        ):
            errors.append(
                f"capability {capability_id}: CURRENT provider {provider!r} has no Device Manifest"
            )
        if item["lifecycle"] == "ABSENT" and provider_value is not None:
            errors.append(
                f"capability {capability_id}: ABSENT provider must be null; a candidate id does not create a device"
            )
        source_manifest = item.get("source_manifest")
        if source_manifest and not (REPO_ROOT / str(source_manifest)).is_file():
            errors.append(f"capability {capability_id}: missing source_manifest {source_manifest}")

    for path in sorted((ENGINEERING_ROOT / "templates").glob("*.yaml")):
        document = _load(path)
        actual_layers = [str(item["layer"]) for item in document["impact"]]
        if set(actual_layers) != EXPECTED_LAYERS or len(actual_layers) != len(EXPECTED_LAYERS):
            errors.append(
                f"{path.relative_to(REPO_ROOT)}: impact must contain every canonical layer exactly once"
            )
    for path in task_fixture_paths:
        document = _load(path)
        relative = path.relative_to(REPO_ROOT)
        errors.extend(_task_semantic_errors(document, str(relative), set(logical_ids)))
        actual_layers = [str(item["layer"]) for item in document["impact"]]
        if set(actual_layers) != EXPECTED_LAYERS or len(actual_layers) != len(EXPECTED_LAYERS):
            errors.append(
                f"{relative}: impact must contain every canonical layer exactly once"
            )

        target_device = str(document["target_device"])
        classification = document["classification"]
        if classification["status"] != "RESOLVED":
            errors.append(f"{relative}: saved task classification must be RESOLVED")
        if document["type"] == "CREATE_DEVICE":
            if target_device in logical_ids:
                errors.append(
                    f"{relative}: CREATE_DEVICE target {target_device!r} already has an active Manifest"
                )
            if classification["registry_manifest_state"] != "ABSENT":
                errors.append(f"{relative}: CREATE_DEVICE classification must record active Manifest ABSENT")
        else:
            if target_device not in logical_ids:
                errors.append(
                    f"{relative}: EVOLVE_DEVICE target {target_device!r} has no active Manifest"
                )
            if classification["registry_manifest_state"] != "PRESENT":
                errors.append(f"{relative}: EVOLVE_DEVICE classification must record active Manifest PRESENT")

            capabilities_before = document.get("capabilities_before", [])
            capabilities_after = document.get("capabilities_after", [])
            before_ids = [str(item.get("capability_id", "")) for item in capabilities_before]
            after_ids = [str(item.get("capability_id", "")) for item in capabilities_after]
            if len(before_ids) != len(set(before_ids)):
                errors.append(f"{relative}: capabilities_before capability_id values must be unique")
            if len(after_ids) != len(set(after_ids)):
                errors.append(f"{relative}: capabilities_after capability_id values must be unique")
            before_by_id = {str(item.get("capability_id", "")): item for item in capabilities_before}
            after_by_id = {str(item.get("capability_id", "")): item for item in capabilities_after}
            requested = set(str(item) for item in document.get("requested_capabilities", []))
            missing_requested = requested - set(after_by_id)
            if missing_requested:
                errors.append(
                    f"{relative}: capabilities_after missing requested capabilities {sorted(missing_requested)}"
                )
            changed_requested = {
                capability_id
                for capability_id in requested
                if before_by_id.get(capability_id) != after_by_id.get(capability_id)
            }
            if not changed_requested:
                errors.append(
                    f"{relative}: EVOLVE_DEVICE must record an observable requested capability change"
                )
            for item in capabilities_after:
                capability_id = str(item.get("capability_id", ""))
                verification = item.get("verification", {})
                if (
                    item.get("lifecycle") == "TARGET"
                    and item.get("provider") is not None
                    and (
                        verification.get("status") == "UNKNOWN"
                        or verification.get("evidence_level") == "E0"
                        or not verification.get("sources")
                    )
                ):
                    errors.append(
                        f"{relative}: TARGET capability {capability_id!r} cannot assign a provider "
                        "without non-E0 implementation evidence"
                    )

        registry_manifest_path = classification.get("registry_manifest_path")
        if registry_manifest_path and not (REPO_ROOT / str(registry_manifest_path)).is_file():
            errors.append(f"{relative}: classification registry_manifest_path does not exist")
        draft_manifest_path = classification.get("draft_manifest_path")
        if draft_manifest_path and not (REPO_ROOT / str(draft_manifest_path)).is_file():
            errors.append(f"{relative}: classification draft_manifest_path does not exist")

        baseline = document["repository_baseline"]
        dirty_paths = set(str(item) for item in baseline["dirty_paths"])
        scope_overlap = set(str(item) for item in baseline["scope_overlap"])
        if not scope_overlap.issubset(dirty_paths):
            errors.append(f"{relative}: repository_baseline.scope_overlap must be a subset of dirty_paths")
        for baseline_path in dirty_paths | scope_overlap:
            if ABSOLUTE_PATH_RE.search(baseline_path):
                errors.append(f"{relative}: repository baseline must not contain absolute path {baseline_path!r}")

        missing_id_list = [str(item["id"]) for item in document["missing_information"]]
        missing_ids = set(missing_id_list)
        if len(missing_id_list) != len(missing_ids):
            errors.append(f"{relative}: missing_information id values must be unique")
        for check in document["source_consistency"]:
            if check["status"] in {"DRIFT", "UNKNOWN"} and check["id"] not in missing_ids:
                errors.append(
                    f"{relative}: source consistency {check['id']!r} requires matching missing_information"
                )
            if (
                document["execution_mode"] == "APPLY"
                and check["severity"] == "BLOCKING"
                and check["status"] != "MATCH"
            ):
                errors.append(f"{relative}: APPLY task has unresolved blocking source drift {check['id']!r}")

        topology = document["topology_decision"]
        topology_nodes = topology["nodes"]
        topology_ids = [str(item["logical_device_id"]) for item in topology_nodes]
        if len(topology_ids) != len(set(topology_ids)):
            errors.append(f"{relative}: topology node logical_device_id values must be unique")
        if target_device not in topology_ids:
            errors.append(f"{relative}: topology must include target_device {target_device!r}")
        for node in topology_nodes:
            manifest_path = node.get("manifest_path")
            if manifest_path and not (REPO_ROOT / str(manifest_path)).is_file():
                errors.append(f"{relative}: topology node manifest_path does not exist: {manifest_path}")
            node_id = str(node["logical_device_id"])
            if node["change_kind"] == "CREATE_DEVICE" and node_id in logical_ids:
                errors.append(f"{relative}: topology marks active device {node_id!r} as CREATE_DEVICE")
            if node["change_kind"] == "EVOLVE_DEVICE" and node_id not in logical_ids:
                errors.append(f"{relative}: topology marks absent device {node_id!r} as EVOLVE_DEVICE")
        if topology["status"] == "RESOLVED" and topology["selected"] == "SLE_BRIDGE":
            roles = [str(item["role"]) for item in topology_nodes]
            if roles.count("SLE_T_NODE") != 1 or roles.count("SLE_G_BRIDGE") != 1:
                errors.append(f"{relative}: SLE_BRIDGE requires exactly one SLE_T_NODE and one SLE_G_BRIDGE")
            sle_links = [item for item in topology["links"] if item["transport"] == "SLE"]
            if not sle_links:
                errors.append(f"{relative}: SLE_BRIDGE requires an explicit SLE T/G link")
        if topology["status"] == "RESOLVED" and topology["selected"] == "DIRECT_IOTDA":
            target_nodes = [item for item in topology_nodes if item["logical_device_id"] == target_device]
            if not target_nodes or target_nodes[0]["role"] != "DIRECT_NODE":
                errors.append(f"{relative}: DIRECT_IOTDA target must have role DIRECT_NODE")

        cloud_plan = document["cloud_model_plan"]
        r3_steps = [item for item in document["plan"] if item["risk"] == "R3_CLOUD_MUTATION"]
        if any(item["status"] in {"READY", "COMPLETED"} for item in r3_steps):
            exact_apply = cloud_plan["exact_apply"]
            if cloud_plan["status"] != "RESOLVED":
                errors.append(f"{relative}: ready/completed R3 step requires resolved cloud_model_plan")
            if exact_apply["mode"] == "EXACT_REPLACE":
                if not exact_apply["affected_devices"] or not exact_apply["model_manifest"]:
                    errors.append(f"{relative}: EXACT_REPLACE requires model_manifest and affected_devices")
                if exact_apply["compatibility_status"] != "VERIFIED":
                    errors.append(f"{relative}: EXACT_REPLACE requires VERIFIED compatibility")
        errors.extend(_cloud_product_semantic_errors(cloud_plan, str(relative)))

        matrix = document["acceptance_matrix"]
        dimensions = [str(item["dimension"]) for item in matrix]
        if document["type"] == "CREATE_DEVICE" and logical_ids:
            missing_dimensions = REQUIRED_MULTI_DEVICE_DIMENSIONS - set(dimensions)
            if missing_dimensions:
                errors.append(
                    f"{relative}: multi-device CREATE acceptance matrix missing {sorted(missing_dimensions)}"
                )
        if topology["status"] == "RESOLVED" and topology["selected"] == "SLE_BRIDGE":
            missing_dimensions = SLE_ACCEPTANCE_DIMENSIONS - set(dimensions)
            if missing_dimensions:
                errors.append(f"{relative}: SLE acceptance matrix missing {sorted(missing_dimensions)}")
        for row in matrix:
            overlap = set(row["subject_devices"]) & set(row["unaffected_devices"])
            if overlap:
                errors.append(f"{relative}: acceptance row {row['id']} has overlapping devices {sorted(overlap)}")
            if document["execution_mode"] == "PLAN_ONLY" and row["status"] in {"PASS", "FAIL"}:
                errors.append(f"{relative}: PLAN_ONLY acceptance row {row['id']} must not claim {row['status']}")

        if document["execution_mode"] == "PLAN_ONLY":
            for step in document["plan"]:
                if step["risk"] != "R0_READ_ONLY" and step["status"] in {"READY", "COMPLETED"}:
                    errors.append(
                        f"{relative}: PLAN_ONLY step {step['id']} "
                        f"must not be {step['status']} for {step['risk']}"
                    )
            if document["type"] == "CREATE_DEVICE":
                draft_path = ENGINEERING_ROOT / "examples" / f"{document['target_device']}.manifest.yaml"
                if not draft_path.is_file():
                    errors.append(
                        f"{relative}: missing Manifest draft "
                        f"{draft_path.relative_to(REPO_ROOT)}"
                    )

    for path in result_fixture_paths:
        document = _load(path)
        relative = str(path.relative_to(REPO_ROOT))
        errors.extend(_result_semantic_errors(document, relative))
        baseline = document.get("repository_baseline", {})
        if (
            active_task_document is not None
            and document.get("task_id") == active_task_document.get("task_id")
            and isinstance(baseline, dict)
            and baseline.get("status") == "VERIFIED"
            and baseline.get("dirty") is False
            and baseline.get("commit") == _git_head()
        ):
            actual_paths, inventory_error = _git_expanded_dirty_paths()
            if inventory_error:
                errors.append(f"{relative}: {inventory_error}")
            else:
                errors.extend(
                    _files_changed_inventory_errors(
                        [str(item) for item in document.get("files_changed", [])],
                        actual_paths,
                        relative,
                    )
                )

    for path in cloud_plan_fixture_paths:
        document = _load(path)
        errors.extend(
            _cloud_change_plan_semantic_errors(
                document, path, active_task_document, active_task_fixture_path
            )
        )

    for path in preflight_fixture_paths:
        document = _load(path)
        errors.extend(
            _device_preflight_semantic_errors(
                document, path, active_task_document, active_task_fixture_path
            )
        )

    memory_path = ENGINEERING_ROOT / "memory" / "records.yaml"
    if record(memory_path):
        memory_document = _load(memory_path)
        errors.extend(_memory_semantic_errors(memory_document, "engineering/memory/records.yaml"))
        project_memory_path = REPO_ROOT / "book" / "project.json"
        if project_memory_path.is_file():
            errors.extend(
                _memory_active_count_errors(
                    memory_document,
                    _load(project_memory_path),
                    "engineering/memory/records.yaml",
                )
            )

    environment_document = _load(ENGINEERING_ROOT / "registry" / "environments.yaml")
    environment_ids = {str(item.get("id", "")) for item in environment_document["dependencies"]}
    missing_environment_ids = REQUIRED_ENVIRONMENT_DEPENDENCY_IDS - environment_ids
    if missing_environment_ids:
        errors.append(
            "engineering/registry/environments.yaml: missing required dependency ids "
            f"{sorted(missing_environment_ids)}"
        )

    interface_document = _load(ENGINEERING_ROOT / "registry" / "interfaces.yaml")
    interfaces_by_id = {str(item.get("id", "")): item for item in interface_document["interfaces"]}
    missing_interface_ids = REQUIRED_INTERFACE_IDS - set(interfaces_by_id)
    if missing_interface_ids:
        errors.append(
            "engineering/registry/interfaces.yaml: missing required interface ids "
            f"{sorted(missing_interface_ids)}"
        )
    for interface_id, required_fact in REQUIRED_INTERFACE_FACTS.items():
        interface = interfaces_by_id.get(interface_id)
        if interface is None or required_fact not in interface.get("facts", {}):
            errors.append(
                f"engineering/registry/interfaces.yaml: {interface_id}.{required_fact} is required"
            )
    harness_interface = interfaces_by_id.get("codearts_engineering_harness", {})
    if "engineering_memory" not in harness_interface.get("facts", {}):
        errors.append(
            "engineering/registry/interfaces.yaml: codearts_engineering_harness.engineering_memory is required"
        )
    for required_fact in (
        "public_runner",
        "runner_status",
        "supported_modes",
        "runner_evidence_policy",
        "runner_secret_policy",
        "runner_result_semantics",
        "runner_remaining_gaps",
    ):
        if required_fact not in harness_interface.get("facts", {}):
            errors.append(
                "engineering/registry/interfaces.yaml: "
                f"codearts_engineering_harness.{required_fact} is required"
            )
    for entry in interface_document["interfaces"]:
        for source in entry["sources"]:
            source_path = str(source).split("#", 1)[0]
            if source_path and not ABSOLUTE_PATH_RE.search(source_path):
                candidate = REPO_ROOT / source_path
                if not candidate.exists():
                    errors.append(
                        f"engineering/registry/interfaces.yaml:{entry['id']}: missing source {source_path}"
                    )

    conflict_ids = {str(item["id"]) for item in interface_document["fact_conflicts"]}
    adapter_interface_path = REPO_ROOT / "agent" / "src" / "adapter" / "device_adapter.cj"
    if adapter_interface_path.is_file():
        adapter_interface = adapter_interface_path.read_text(encoding="utf-8")
        pure_device_event = bool(
            re.search(r"callback\s*:\s*\(DeviceEvent\)\s*->\s*Unit", adapter_interface)
        )
        if pure_device_event and "adapter_subscription_drift" in conflict_ids:
            errors.append(
                "engineering/registry/interfaces.yaml: adapter_subscription_drift is stale; "
                "DeviceAdapter already exposes pure DeviceEvent callbacks"
            )
        if not pure_device_event and "adapter_subscription_drift" not in conflict_ids:
            errors.append(
                "engineering/registry/interfaces.yaml: subscription signature is not pure DeviceEvent "
                "but no adapter_subscription_drift is recorded"
            )

    real_adapter_path = REPO_ROOT / "agent" / "src" / "adapter" / "real_gateway_adapter.cj"
    real_adapter_test_path = REPO_ROOT / "agent" / "tests" / "test_real_adapter.cj"
    if real_adapter_path.is_file() and real_adapter_test_path.is_file():
        project_path = REPO_ROOT / "book" / "project.json"
        current_state_path = REPO_ROOT / "book" / "CURRENT_STATE.md"
        if project_path.is_file():
            project = _load(project_path)
            agent_module = project.get("modules", {}).get("agent", {})
            agent_status = str(agent_module.get("status", ""))
            agent_note = str(agent_module.get("note", ""))
            if agent_status == "MOCK_VERIFIED" or "real Gateway adapter is pending" in agent_note:
                errors.append(
                    "book/project.json: Agent state is stale relative to RealGatewayAdapter source and tests"
                )
        if current_state_path.is_file():
            current_state = current_state_path.read_text(encoding="utf-8")
            for stale_text in (
                "尚未完成的是 Agent `RealGatewayAdapter`",
                "Agent 当前只连接 MockDeviceAdapter",
                "Agent `RealGatewayAdapter` 接入真实 Gateway",
            ):
                if stale_text in current_state:
                    errors.append(
                        f"book/CURRENT_STATE.md: stale RealGatewayAdapter statement {stale_text!r}"
                    )

    agents_path = REPO_ROOT / "AGENTS.md"
    if record(agents_path):
        agents_text = agents_path.read_text(encoding="utf-8")
        for token in (
            "CREATE_DEVICE",
            "EVOLVE_DEVICE",
            "PLAN_ONLY",
            "asset_id",
            "logical_device_id",
            "R0_READ_ONLY",
            "R4_FLASH_OR_PHYSICAL",
            "validate_engineering.py",
            "book/ROADMAP.md",
            "engineering/memory/records.yaml",
            "record-engineering-memory",
        ):
            if token not in agents_text:
                errors.append(f"AGENTS.md: missing required engineering rule token {token!r}")

    root_readme_path = REPO_ROOT / "README.md"
    if record(root_readme_path):
        root_readme_text = root_readme_path.read_text(encoding="utf-8")
        launcher_validation_command = "codearts-env-launcher.ps1 -ValidateOnly"
        launcher_execute_command = "codearts-env-launcher.ps1 -Execute"
        if launcher_validation_command not in root_readme_text:
            errors.append("README.md: CodeArts Launcher validation command is missing")
        if launcher_execute_command not in root_readme_text:
            errors.append("README.md: CodeArts Launcher execute command is missing")
        elif root_readme_text.find(launcher_validation_command) > root_readme_text.find(launcher_execute_command):
            errors.append("README.md: CodeArts Launcher validation must appear before execution")

    engineering_readme_path = ENGINEERING_ROOT / "README.md"
    if record(engineering_readme_path):
        engineering_readme_text = engineering_readme_path.read_text(encoding="utf-8")
        for token in (
            "Python 3.10+",
            "Cangjie SDK/stdx",
            "PowerShell 7",
            "ProjectSkillStatus.txt",
            "CRLF",
            "长度至少为 8",
            "不回退 PATH",
        ):
            if token not in engineering_readme_text:
                errors.append(f"engineering/README.md: missing fresh-clone readiness token {token!r}")

    doctor_path = ENGINEERING_ROOT / "scripts" / "project_doctor.py"
    if record(doctor_path):
        doctor_text = doctor_path.read_text(encoding="utf-8")
        if "book/ROADMAP.md" not in doctor_text:
            errors.append("engineering/scripts/project_doctor.py: must require book/ROADMAP.md")
        for token in (
            "engineering/memory/records.yaml",
            "engineering/schemas/engineering-memory.schema.json",
            ".codeartsdoer/skills/record-engineering-memory/SKILL.md",
            "engineering/tools/codearts-runner.ps1",
            "CODEARTS_CLI_PATH",
            "credentials_present",
            "pwsh_ready",
            "project_skill_status",
            "--codearts-runner",
            "MINIMUM_PYTHON_VERSION",
            "MINIMUM_PWSH_MAJOR",
            "MINIMUM_CODEARTS_SECRET_LENGTH",
            "_sanitized_child_environment",
            "CODEARTS_CLI_PATH_INVALID",
            "format_compatible",
            "_exact_codearts_version",
        ):
            if token not in doctor_text:
                errors.append(f"engineering/scripts/project_doctor.py: must require {token}")

    rule_path = REPO_ROOT / ".codeartsdoer" / "rule" / "aiot-engineering.mdc"
    metadata_path = REPO_ROOT / ".codeartsdoer" / "rule" / "metadata.properties"
    rule_text = ""
    if record(rule_path):
        rule_text = rule_path.read_text(encoding="utf-8")
        for token in (
            "CREATE_DEVICE",
            "EVOLVE_DEVICE",
            "PLAN_ONLY",
            "R3",
            "R4",
            "Engineering Memory",
            "engineering/memory/records.yaml",
        ):
            if token not in rule_text:
                errors.append(f"{rule_path.relative_to(REPO_ROOT)}: missing rule token {token!r}")
        if "book/ROADMAP.md" not in rule_text:
            errors.append(
                f"{rule_path.relative_to(REPO_ROOT)}: must reference book/ROADMAP.md as evidence authority"
            )
        missing_evidence_levels = {
            level for level in EVIDENCE_LEVELS if not re.search(rf"\b{level}\b", rule_text)
        }
        if missing_evidence_levels:
            errors.append(
                f"{rule_path.relative_to(REPO_ROOT)}: missing evidence levels "
                f"{sorted(missing_evidence_levels)}"
            )
        if re.search(r"(?i)\b[A-Z]:[\\/]", rule_text):
            errors.append(f"{rule_path.relative_to(REPO_ROOT)}: must not contain a local absolute path")
    if record(metadata_path):
        metadata_text = metadata_path.read_text(encoding="utf-8").strip()
        prefix = "projectExpert="
        if not metadata_text.startswith(prefix):
            errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: expected projectExpert JSON")
        else:
            try:
                entries = json.loads(metadata_text[len(prefix) :])
            except json.JSONDecodeError as exc:
                errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: invalid JSON: {exc}")
            else:
                if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
                    errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: expected exactly one rule entry")
                else:
                    entry = entries[0]
                    expected_metadata = {
                        "filePath": "aiot-engineering.mdc",
                        "triggerType": "always",
                        "source": "project",
                    }
                    for key, expected in expected_metadata.items():
                        if entry.get(key) != expected:
                            errors.append(
                                f"{metadata_path.relative_to(REPO_ROOT)}: {key} must equal {expected!r}"
                            )
                    if not str(entry.get("name", "")).strip():
                        errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: rule name is required")
                    if not str(entry.get("description", "")).strip():
                        errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: rule description is required")
                    embedded = str(entry.get("content", "")).replace("\r\n", "\n").strip()
                    canonical = rule_text.replace("\r\n", "\n").strip()
                    if canonical and embedded != canonical:
                        errors.append(
                            f"{metadata_path.relative_to(REPO_ROOT)}: embedded content differs from aiot-engineering.mdc"
                        )
        if re.search(r"(?i)\b[A-Z]:[\\/]", metadata_text):
            errors.append(f"{metadata_path.relative_to(REPO_ROOT)}: must not contain a local absolute path")

    skills_root = REPO_ROOT / ".codeartsdoer" / "skills"
    for skill_name in sorted(EXPECTED_PROJECT_SKILLS):
        skill_path = skills_root / skill_name / "SKILL.md"
        if not record(skill_path):
            continue
        text = skill_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        if not lines or lines[0].strip() != "---":
            errors.append(f"{skill_path.relative_to(REPO_ROOT)}: missing YAML frontmatter")
            continue
        try:
            closing = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
        except StopIteration:
            errors.append(f"{skill_path.relative_to(REPO_ROOT)}: unterminated YAML frontmatter")
            continue
        frontmatter = yaml.safe_load("\n".join(lines[1:closing]))
        if not isinstance(frontmatter, dict):
            errors.append(f"{skill_path.relative_to(REPO_ROOT)}: frontmatter must be a mapping")
            continue
        if frontmatter.get("name") != skill_name:
            errors.append(
                f"{skill_path.relative_to(REPO_ROOT)}: name must match directory {skill_name!r}"
            )
        if not str(frontmatter.get("description", "")).strip():
            errors.append(f"{skill_path.relative_to(REPO_ROOT)}: description is required")
        if skill_name == "verify-engineering-change" and "book/ROADMAP.md" not in text:
            errors.append(
                f"{skill_path.relative_to(REPO_ROOT)}: must use book/ROADMAP.md for E0-E5 definitions"
            )
        if skill_name == "verify-engineering-change":
            for token in (
                "MODE=HARNESS_AUDIT",
                "same command",
                "--sandbox",
                "--auto",
                "isolated worktree copy",
                "AUDIT_ENVIRONMENT_LIMITATION",
                "raw JSONL",
                "-Encoding UTF8",
                "Windows PowerShell 5",
                "$LASTEXITCODE",
            ):
                if token not in text:
                    errors.append(
                        f"{skill_path.relative_to(REPO_ROOT)}: missing CodeArts audit runner token {token!r}"
                    )
        if skill_name == "record-engineering-memory":
            for token in (
                "engineering-memory.schema.json",
                "engineering/memory/records.yaml",
                "CANDIDATE",
                "ACTIVE",
                "SUPERSEDED",
                "INVALIDATED",
            ):
                if token not in text:
                    errors.append(
                        f"{skill_path.relative_to(REPO_ROOT)}: missing memory workflow token {token!r}"
                    )

    runner_paths = [
        REPO_ROOT / "engineering" / "tools" / "codearts-runner.ps1",
        REPO_ROOT / "engineering" / "tools" / "codearts-runner" / "internal" / "Harness.Common.ps1",
        REPO_ROOT / "engineering" / "tools" / "codearts-runner" / "internal" / "Invoke-CodeArtsWorker.ps1",
        REPO_ROOT / "engineering" / "tools" / "codearts-runner" / "internal" / "Test-CodeArtsAuditEvidence.ps1",
        REPO_ROOT / "engineering" / "tools" / "codearts-runner" / "internal" / "Test-CodeArtsAuditEvidenceUnit.ps1",
        REPO_ROOT / "engineering" / "templates" / "codearts-readonly-audit-prompt.md",
        REPO_ROOT / "engineering" / "templates" / "codearts-readonly-allowed-bash.txt",
        REPO_ROOT / "engineering" / "tests" / "test_codearts_runner.py",
        REPO_ROOT / "engineering" / "tools" / "codearts-env-launcher.ps1",
        REPO_ROOT / "engineering" / "tests" / "test_codearts_env_launcher.py",
        REPO_ROOT / ".env.example",
        REPO_ROOT / "engineering" / "scripts" / "prepare_codearts_r1r2.py",
        REPO_ROOT / "engineering" / "tools" / "codearts-r1r2-launcher.ps1",
        REPO_ROOT / "tools" / "run_with_huawei_env.py",
        REPO_ROOT / "engineering" / "tests" / "test_prepare_codearts_r1r2.py",
        REPO_ROOT / "engineering" / "tests" / "test_huawei_env_redaction.py",
    ]
    runner_texts: dict[Path, str] = {}
    for runner_path in runner_paths:
        if record(runner_path):
            runner_texts[runner_path] = runner_path.read_text(encoding="utf-8")

    public_runner = runner_texts.get(runner_paths[0], "")
    for token in (
        "Explicit -Execute is required",
        "AllowIsolatedAuto",
        "CODEARTS_CLI_PATH",
        "CODEARTS_CLI_AK",
        "CODEARTS_CLI_SK",
        "READ_ONLY_AUDIT",
        "RUN_NONCE",
        "RunnerManifestFile",
        "POST_RUN_DETECTION_ONLY_NOT_A_SECURITY_BOUNDARY",
        "integrity-map.json",
        "EVIDENCE_INPUT_ONLY_NO_AUTOMATIC_TASK_COMPLETION",
        "'todowrite'",
        "Join-Path $runDirectory 'ws'",
    ):
        if public_runner and token not in public_runner:
            errors.append(f"engineering/tools/codearts-runner.ps1: missing portability token {token!r}")
    if public_runner and re.search(r"(?i)\b[A-Z]:[\\/]Users[\\/]", public_runner):
        errors.append("engineering/tools/codearts-runner.ps1: local user absolute path is forbidden")
    if public_runner:
        param_block_match = re.search(
            r"(?s)\A\[CmdletBinding\(\)\]\s*param\((.*?)\)\s*\$ErrorActionPreference",
            public_runner,
        )
        if not param_block_match:
            errors.append("engineering/tools/codearts-runner.ps1: public parameter block was not recognized")
        else:
            param_block = param_block_match.group(1)
            for forbidden_parameter in (
                "$PromptFile",
                "$AllowedBashFile",
                "$Attachment",
                "$Message",
                "$Title",
            ):
                if forbidden_parameter in param_block:
                    errors.append(
                        "engineering/tools/codearts-runner.ps1: "
                        f"caller-controlled parameter is forbidden: {forbidden_parameter}"
                    )

    common_runner = runner_texts.get(runner_paths[1], "")
    for token in ("--porcelain=v1", "-uall", "ls-files", "--exclude-standard", "diff", "--binary"):
        if common_runner and token not in common_runner:
            errors.append(f"engineering/tools/codearts-runner/internal/Harness.Common.ps1: missing Git inventory token {token!r}")

    worker_runner = runner_texts.get(runner_paths[2], "")
    for token in ("'run'", "$Message", "'-f'", "export $sessionId", "CODEARTS_CLI_AK", "CODEARTS_CLI_SK"):
        if worker_runner and token not in worker_runner:
            errors.append(f"engineering/tools/codearts-runner/internal/Invoke-CodeArtsWorker.ps1: missing worker boundary token {token!r}")

    checker_runner = runner_texts.get(runner_paths[3], "")
    for token in (
        "task_message_received",
        "cli_version",
        "workspace_binding",
        "canonical_attachments",
        "RunnerManifestFile",
        "POST_RUN_DETECTION_ONLY_NOT_A_SECURITY_BOUNDARY",
        "skills_completed",
        "bash_allowlist",
        "read_completion",
        "final_sentinel",
        "credential_value_scan",
        "git_visible_integrity",
        "$_ -ne 'todowrite'",
        "'todowrite'",
    ):
        if checker_runner and token not in checker_runner:
            errors.append(f"engineering/tools/codearts-runner/internal/Test-CodeArtsAuditEvidence.ps1: missing checker token {token!r}")

    audit_evidence_unit_test = runner_texts.get(runner_paths[4], "")
    for token in (
        "extra-tool",
        "extra-command",
        "outside-read",
        "wrong-skill",
        "failed-read",
        "truncated-read",
        "prompt-mismatch",
        "session-mismatch",
        "attachment-name-mismatch",
        "attachment-hash-mismatch",
        "tree-drift",
        "credential-marker",
        "tool = 'todowrite'",
        "optional-todowrite-absent",
        "directory-read-1",
        "CODEARTS_AUDIT_EVIDENCE_UNIT_TEST_PASS",
    ):
        if audit_evidence_unit_test and token not in audit_evidence_unit_test:
            errors.append(f"engineering/tools/codearts-runner/internal/Test-CodeArtsAuditEvidenceUnit.ps1: missing checker unit case {token!r}")

    python_runner_test = runner_texts.get(runner_paths[7], "")
    for token in (
        "test_skill_status_requires_crlf_and_all_six_true",
        "test_runtime_versions_credentials_and_child_environment_fail_closed",
        "test_invalid_explicit_cli_path_never_falls_back_to_path",
        "test_public_runner_rejects_credential_surrounding_whitespace",
    ):
        if python_runner_test and token not in python_runner_test:
            errors.append(f"engineering/tests/test_codearts_runner.py: missing Doctor regression {token!r}")

    credential_launcher = runner_texts.get(runner_paths[8], "")
    for token in (
        "Assert-CodeArtsPathIsGitIgnored",
        "Assert-CodeArtsCurrentUserOnlyAcl",
        "New-CodeArtsSanitizedChildEnvironment",
        "$psi.Environment.Clear()",
        "ConvertTo-CodeArtsRedactedText",
        "Clear-CodeArtsProcessEnvironment",
        "parent_environment_inherited = $false",
        "strict_doctor_completed",
        "runner_completed",
        ".Substring(0, 12)",
    ):
        if credential_launcher and token not in credential_launcher:
            errors.append(
                "engineering/tools/codearts-env-launcher.ps1: "
                f"missing credential boundary token {token!r}"
            )
    if credential_launcher and re.search(r"(?i)\b[A-Z]:[\\/]Users[\\/]", credential_launcher):
        errors.append("engineering/tools/codearts-env-launcher.ps1: local user absolute path is forbidden")

    launcher_test = runner_texts.get(runner_paths[9], "")
    for token in (
        "test_initialize_validate_acl_and_refuse_overwrite_without_executing_cli",
        "test_validation_rejects_acl_with_another_reader",
        "test_unrelated_secret_sentinels_do_not_reach_a_sanitized_child",
        "test_execute_stops_before_doctor_when_secret_is_invalid_and_writes_receipt",
        'receipt["credentials_cleared"]',
    ):
        if launcher_test and token not in launcher_test:
            errors.append(
                "engineering/tests/test_codearts_env_launcher.py: "
                f"missing credential boundary regression {token!r}"
            )

    environment_template = runner_texts.get(runner_paths[10], "")
    expected_environment_template = (
        "CODEARTS_CLI_PATH=\n"
        "CODEARTS_CLI_AK=\n"
        "CODEARTS_CLI_SK=\n"
    )
    if environment_template and environment_template.replace("\r\n", "\n") != expected_environment_template:
        errors.append(".env.example: must contain only the three empty CodeArts launcher keys")

    r1r2_prepare = runner_texts.get(REPO_ROOT / "engineering" / "scripts" / "prepare_codearts_r1r2.py", "")
    for token in (
        "cloud-gateway",
        "HUAWEI_CREDENTIAL_DIR",
        "PHASE_DONE <phase> <evidence>",
        "RESTART_RECOMMENDED <reason>",
        "Get-Command codearts.cmd",
        "不得用 `echo $env:...`",
        "run_with_huawei_env.py",
    ):
        if r1r2_prepare and token not in r1r2_prepare:
            errors.append(f"engineering/scripts/prepare_codearts_r1r2.py: missing write-run token {token!r}")

    r1r2_launcher = runner_texts.get(REPO_ROOT / "engineering" / "tools" / "codearts-r1r2-launcher.ps1", "")
    for token in (
        "prepare_codearts_r1r2.py",
        "PrepareOnly",
        "CredentialDir",
        "AllowR3Cloud",
        "HUAWEI_CREDENTIAL_DIR",
        "commands=",
        "powershell -NoProfile -ExecutionPolicy Bypass",
    ):
        if r1r2_launcher and token not in r1r2_launcher:
            errors.append(f"engineering/tools/codearts-r1r2-launcher.ps1: missing write-launcher token {token!r}")
    if r1r2_launcher and re.search(r"(?i)\b[A-Z]:[\\/]Users[\\/]", r1r2_launcher):
        errors.append("engineering/tools/codearts-r1r2-launcher.ps1: local user absolute path is forbidden")

    huawei_env_wrapper = runner_texts.get(REPO_ROOT / "tools" / "run_with_huawei_env.py", "")
    for token in (
        "secret_markers",
        "def redact",
        "subprocess.Popen",
        "stderr=subprocess.STDOUT",
        "configure_stdout",
        "errors=\"replace\"",
        "PYTHONIOENCODING",
        "ACCESS_CODE",
        "CODEARTS_CLI_SK",
    ):
        if huawei_env_wrapper and token not in huawei_env_wrapper:
            errors.append(f"tools/run_with_huawei_env.py: missing redaction token {token!r}")

    r1r2_prepare_test = runner_texts.get(REPO_ROOT / "engineering" / "tests" / "test_prepare_codearts_r1r2.py", "")
    for token in (
        "test_r1r2_launcher_script_parses_in_windows_powershell",
        "test_cloud_gateway_prompt_contains_bounded_phase_guardrails",
        "PHASE_DONE <phase> <evidence>",
        "不得用 `echo $env:...`",
    ):
        if r1r2_prepare_test and token not in r1r2_prepare_test:
            errors.append(f"engineering/tests/test_prepare_codearts_r1r2.py: missing write-run regression {token!r}")

    huawei_env_test = runner_texts.get(REPO_ROOT / "engineering" / "tests" / "test_huawei_env_redaction.py", "")
    for token in (
        "test_secret_markers_cover_huawei_and_codearts_values",
        "test_wrapper_redacts_streamed_unicode_child_output",
        "IOTDA_APP_ACCESS_KEY",
        "CODEARTS_CLI_SK",
        "visible-sk",
    ):
        if huawei_env_test and token not in huawei_env_test:
            errors.append(f"engineering/tests/test_huawei_env_redaction.py: missing redaction regression {token!r}")

    prompt_text = runner_texts.get(runner_paths[5], "")
    for token in (
        "MODE=HARNESS_AUDIT",
        "inspect-aiot-project",
        "verify-engineering-change",
        "metadata.truncated=true",
        "READ_ONLY_AUDIT_NO_GIT_VISIBLE_CHANGE",
        "codearts-env-launcher.ps1",
        ".env.example",
        "`todowrite`",
    ):
        if prompt_text and token not in prompt_text:
            errors.append(f"engineering/templates/codearts-readonly-audit-prompt.md: missing audit token {token!r}")
    if prompt_text and re.search(r"(?i)(?:env_node|sensor|fan\.control|COM\d+|cloud_device_id)", prompt_text):
        errors.append("engineering/templates/codearts-readonly-audit-prompt.md: task-specific device facts are forbidden")

    allowed_bash_text = runner_texts.get(runner_paths[6], "")
    if allowed_bash_text:
        allowed_lines = [
            line
            for line in allowed_bash_text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if not allowed_lines or len(allowed_lines) != len(set(allowed_lines)):
            errors.append("engineering/templates/codearts-readonly-allowed-bash.txt: commands must be non-empty and unique")
        if any("\\n" in line for line in allowed_lines):
            errors.append("engineering/templates/codearts-readonly-allowed-bash.txt: literal \\n is forbidden")
        forbidden_command = re.compile(r"(?i)(?:curl|web|cloud|iotda|COM\d+|flash|burn|reset|checkout|push|commit)")
        if any(forbidden_command.search(line) for line in allowed_lines):
            errors.append("engineering/templates/codearts-readonly-allowed-bash.txt: external or mutating command is forbidden")

    project_path = REPO_ROOT / "book" / "project.json"
    device_config_path = REPO_ROOT / "hardware" / "ws63" / "config" / "device.json"
    if record(project_path) and record(device_config_path):
        project = _load(project_path)
        device_config = _load(device_config_path)
        config_logical_id = str(device_config.get("logical_device_id", ""))
        config_asset_id = str(device_config.get("asset_id", ""))
        manifest_stem = logical_ids.get(config_logical_id)
        if not manifest_stem:
            errors.append(
                f"hardware/ws63/config/device.json: logical_device_id {config_logical_id!r} "
                "has no registry Device Manifest"
            )
        else:
            manifest_identity = manifests[manifest_stem]["identity"]
            if str(_known_value(manifest_identity, "asset_id") or "") != config_asset_id:
                errors.append("book/config/Manifest asset_id values are inconsistent")
            matching_devices = [
                item
                for item in project.get("physical_devices", [])
                if str(item.get("logical_device_id", "")) == config_logical_id
            ]
            if len(matching_devices) != 1:
                errors.append(
                    f"book/project.json: expected one physical device for {config_logical_id!r}"
                )
            else:
                book_device = matching_devices[0]
                if str(book_device.get("asset_id", "")) != config_asset_id:
                    errors.append("book/config/Manifest asset_id values are inconsistent")
                if str(book_device.get("device_id", "")) != config_logical_id:
                    errors.append(
                        "book/project.json: device_id compatibility field must equal logical_device_id"
                    )
            if str(device_config.get("device_id", "")) != config_asset_id:
                errors.append(
                    "hardware/ws63/config/device.json: device_id compatibility field must equal asset_id"
                )

    ws63_readme_path = REPO_ROOT / "hardware" / "ws63" / "README.md"
    if record(ws63_readme_path):
        ws63_readme = ws63_readme_path.read_text(encoding="utf-8")
        if re.search(r"set_light\s*\{[^}\n]*brightness", ws63_readme, flags=re.IGNORECASE):
            errors.append(
                "hardware/ws63/README.md: stale set_light brightness command must not be documented"
            )

    return checked, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Engineering Harness schemas and cross references")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable summary")
    args = parser.parse_args()

    targets: list[tuple[Path, str]] = []
    targets.extend(
        (path, "device-manifest.schema.json")
        for path in sorted((ENGINEERING_ROOT / "registry" / "devices").glob("*.yaml"))
    )
    targets.extend(
        [
            (ENGINEERING_ROOT / "registry" / "capabilities.yaml", "capability-registry.schema.json"),
            (ENGINEERING_ROOT / "registry" / "interfaces.yaml", "interface-catalog.schema.json"),
            (ENGINEERING_ROOT / "registry" / "environments.yaml", "environment-registry.schema.json"),
            (ENGINEERING_ROOT / "memory" / "records.yaml", "engineering-memory.schema.json"),
        ]
    )
    targets.extend(
        (path, "engineering-task.schema.json")
        for path in sorted((ENGINEERING_ROOT / "templates").glob("*.yaml"))
    )
    targets.extend(
        (path, "engineering-task.schema.json")
        for path in sorted((ENGINEERING_ROOT / "examples").rglob("*.task.yaml"))
    )
    targets.extend(
        (path, "device-manifest.schema.json")
        for path in sorted((ENGINEERING_ROOT / "examples").rglob("*.manifest.yaml"))
    )
    targets.extend(
        (path, "engineering-result.schema.json")
        for path in sorted((ENGINEERING_ROOT / "examples").rglob("*.result.yaml"))
    )
    targets.extend(
        (path, "cloud-change-plan.schema.json")
        for path in sorted((ENGINEERING_ROOT / "examples").rglob("*.cloud-change-plan.json"))
    )
    targets.extend(
        (path, "device-deployment-preflight.schema.json")
        for path in sorted(
            (ENGINEERING_ROOT / "examples").rglob("*.device-deployment-preflight.json")
        )
    )

    errors: list[str] = []
    checked: list[str] = []
    for path, schema in targets:
        if not path.is_file():
            errors.append(f"missing required file: {path.relative_to(REPO_ROOT)}")
            continue
        checked.append(str(path.relative_to(REPO_ROOT)))
        errors.extend(_validate(path, schema))
    custom_checked, custom_errors = _custom_checks()
    for path in custom_checked:
        if path not in checked:
            checked.append(path)
    errors.extend(custom_errors)
    checked.append("engineering/schemas/engineering-result.schema.json#completion-negative-self-test")
    errors.extend(_result_completion_self_test())
    checked.append("engineering/schemas/engineering-task.schema.json#semantic-negative-self-test")
    errors.extend(_task_semantic_self_test())
    checked.append("book/project.json#active-task-fixture-binding-self-test")
    errors.extend(_example_fixture_binding_self_test())
    checked.append("engineering/schemas/engineering-memory.schema.json#semantic-negative-self-test")
    errors.extend(_memory_semantic_self_test())
    checked.append("engineering/schemas/engineering-result.schema.json#files-changed-inventory-self-test")
    errors.extend(_result_files_changed_inventory_self_test())

    result = {"ok": not errors, "checked": checked, "errors": errors}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for path in checked:
            print(f"[PASS] checked: {path}")
        for error in errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        print(f"ENGINEERING_VALIDATION_{'OK' if not errors else 'FAILED'} checked={len(checked)} errors={len(errors)}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
