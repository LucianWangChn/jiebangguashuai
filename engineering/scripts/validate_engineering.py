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
REQUIRED_REFERENCE_ASSET_IDS = {
    "ws63_sdk_reference_policy",
}
REQUIRED_REFERENCE_POLICY_FACTS = {
    "allowed",
    "forbidden",
    "attribution",
    "repository_boundary",
}
REQUIRED_INTERFACE_FACTS = {
    "firmware_iotda": "command_result",
}
REQUIRED_INTERFACE_IDS = {
    "codearts_engineering_harness",
}
REQUIRED_BLIND_SUPERVISION_README_TOKENS = (
    "CodeArts 盲测监督启动清单",
    "EngineeringTask",
    "active_task: null",
    "prepare_codearts_r1r2.py",
    ".local/",
    "旧答案",
    "dummy runtime",
    "Supervisor-provided",
    "CodeArts-discovered",
    "R3",
    "R4",
)
REQUIRED_BLIND_SUPERVISION_RULE_TOKENS = (
    "CodeArts 盲测监督",
    "EngineeringTask",
    "prepare_codearts_r1r2.py",
    ".local/",
    "旧答案",
    "dummy runtime",
    "CodeArts-discovered",
    "Supervisor-provided",
    "Repository-existing",
    "Reference-extracted",
)
REQUIRED_BLIND_SUPERVISION_SKILL_TOKENS = {
    "inspect-aiot-project": (
        "blind-test supervision",
        "ws63_sdk_reference_policy",
        "prepare_codearts_r1r2.py",
        ".local/",
        "old answer worktrees",
        "CodeArts-discovered",
        "Supervisor-provided",
        "Repository-existing",
        "Reference-extracted",
    ),
    "evolve-device": (
        "blind-test supervision",
        "ws63_sdk_reference_policy",
        "prepare_codearts_r1r2.py",
        ".local/",
        "old answer worktrees",
        "known solution code",
        "CodeArts-discovered",
        "Supervisor-provided",
        "Repository-existing",
        "Reference-extracted",
    ),
    "verify-engineering-change": (
        "blind-test supervision",
        "prepare_codearts_r1r2.py",
        ".local/",
        "old answer worktrees",
        "known solution code",
        "CodeArts-discovered",
        "Supervisor-provided",
        "Repository-existing",
        "Reference-extracted",
        "Physical `PASS` requires",
    ),
}
REQUIRED_BLIND_FACT_ATTRIBUTIONS = (
    "CodeArts-discovered:",
    "Supervisor-provided:",
    "Repository-existing:",
    "Reference-extracted",
)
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
    """Bind every saved example fixture to one explicit current EngineeringTask."""
    errors: list[str] = []
    supported_paths = {
        path
        for path in fixture_paths
        if path.endswith((".task.yaml", ".manifest.yaml", ".result.yaml"))
    }
    unsupported_paths = sorted(set(fixture_paths) - supported_paths)
    if unsupported_paths:
        errors.append(
            f"{label}: engineering/examples contains unsupported files: {unsupported_paths}"
        )

    active_task = project_document.get("active_task")
    if active_task is None:
        if fixture_paths:
            errors.append(
                f"{label}: active_task is null, so engineering/examples must be empty: "
                f"{sorted(fixture_paths)}"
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


def _evidence_contains(result: dict[str, Any], pattern: str) -> bool:
    return any(re.search(pattern, str(item)) for item in result.get("evidence", []))


def _result_evidence_semantic_errors(
    document: dict[str, Any], side_effects: set[str], label: str
) -> list[str]:
    errors: list[str] = []
    build_result = document.get("build_result", {})
    test_result = document.get("test_result", {})

    if "BUILD_TEST" in side_effects:
        if build_result.get("status") != "PASS":
            errors.append(f"{label}: BUILD_TEST side effect requires build_result PASS")
        if test_result.get("status") != "PASS":
            errors.append(f"{label}: BUILD_TEST side effect requires test_result PASS")
    if build_result.get("status") == "PASS":
        for description, pattern in (
            ("exit-code evidence", r"\bexited 0\b"),
            ("build artifact evidence directory", r"\.local/(ws63|cloud_gateway)/evidence/build/"),
            ("build log path", r"\.log\b"),
        ):
            if not _evidence_contains(build_result, pattern):
                errors.append(f"{label}: build_result PASS missing {description}")
    if test_result.get("status") == "PASS" and not _evidence_contains(test_result, r"\bexited 0\b"):
        errors.append(f"{label}: test_result PASS missing exit-code evidence")
    return errors


def _result_path_and_attribution_errors(document: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    changed = [str(item) for item in document.get("files_changed", [])]
    if len(changed) != len(set(changed)):
        errors.append(f"{label}: files_changed values must be unique")
    for path in changed:
        if ABSOLUTE_PATH_RE.search(path):
            errors.append(f"{label}: files_changed must not contain absolute path {path!r}")
        if "\\" in path:
            errors.append(f"{label}: files_changed must use repository-relative '/' path {path!r}")
        if path.startswith(".local/"):
            errors.append(f"{label}: files_changed must not include local evidence path {path!r}")

    facts_used = [str(item) for item in document.get("facts_used", [])]
    fact_text = "\n".join(facts_used)
    if "CodeArts-discovered:" in fact_text or "Supervisor-provided:" in fact_text:
        missing = [token for token in REQUIRED_BLIND_FACT_ATTRIBUTIONS if token not in fact_text]
        if missing:
            errors.append(f"{label}: blind-result facts_used missing attribution categories {missing}")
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
    elif verification.get("physical", {}).get("status") == "PASS":
        errors.append(
            f"{label}: physical verification PASS requires FLASH or PHYSICAL_INTERACTION side effect"
        )

    errors.extend(_result_evidence_semantic_errors(document, side_effects, label))
    errors.extend(_result_path_and_attribution_errors(document, label))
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
        "build_result": {
            "status": "PASS",
            "evidence": [
                "validator synthetic build exited 0",
                ".local/ws63/evidence/build/self-test",
                ".local/validator/self-test-build.log",
            ],
        },
        "test_result": {"status": "PASS", "evidence": ["validator synthetic test exited 0"]},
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

    build_test_without_build_pass = copy.deepcopy(completed)
    build_test_without_build_pass["build_result"] = {
        "status": "NOT_APPLICABLE",
        "evidence": [],
    }
    negative_cases["build-test-without-build-pass"] = (build_test_without_build_pass, False, True)

    build_pass_without_log = copy.deepcopy(completed)
    build_pass_without_log["build_result"]["evidence"] = [
        "validator synthetic build exited 0",
        ".local/ws63/evidence/build/self-test",
    ]
    negative_cases["build-pass-without-log"] = (build_pass_without_log, False, True)

    test_pass_without_exit = copy.deepcopy(completed)
    test_pass_without_exit["test_result"]["evidence"] = ["validator synthetic test passed"]
    negative_cases["test-pass-without-exit"] = (test_pass_without_exit, False, True)

    absolute_changed_file = copy.deepcopy(completed)
    absolute_changed_file["files_changed"] = ["C:/repo/secret.c"]
    negative_cases["absolute-files-changed"] = (absolute_changed_file, False, True)

    local_changed_file = copy.deepcopy(completed)
    local_changed_file["files_changed"] = [".local/evidence/build.log"]
    negative_cases["local-files-changed"] = (local_changed_file, False, True)

    blind_attribution_missing = copy.deepcopy(completed)
    blind_attribution_missing["facts_used"] = [
        "CodeArts-discovered: synthetic SDK fact",
        "Supervisor-provided: synthetic hint",
    ]
    negative_cases["blind-attribution-missing-categories"] = (
        blind_attribution_missing,
        False,
        True,
    )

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

    physical_pass_without_r4_side_effect = copy.deepcopy(completed)
    physical_pass_without_r4_side_effect["verification"]["physical"] = {
        "status": "PASS",
        "evidence": ["validator synthetic physical check"],
    }
    negative_cases["physical-pass-without-r4-side-effect"] = (
        physical_pass_without_r4_side_effect,
        False,
        True,
    )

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
        [active_path, "engineering/examples/synthetic_current_device.manifest.yaml"],
        {active_path: "synthetic-current-task"},
        "active-control",
    ):
        errors.append("Inactive-task fixture self-test: active task fixture was rejected")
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


def _engineering_readme_guardrail_errors(text: str, label: str) -> list[str]:
    missing = [token for token in REQUIRED_BLIND_SUPERVISION_README_TOKENS if token not in text]
    if missing:
        return [f"{label}: blind supervision checklist missing tokens {missing}"]
    return []


def _required_text_tokens_errors(text: str, tokens: tuple[str, ...], label: str) -> list[str]:
    missing = [token for token in tokens if token not in text]
    if missing:
        return [f"{label}: missing required blind supervision tokens {missing}"]
    return []


def _engineering_readme_guardrail_self_test() -> list[str]:
    positive = "\n".join(REQUIRED_BLIND_SUPERVISION_README_TOKENS)
    errors: list[str] = []
    if _engineering_readme_guardrail_errors(positive, "readme-guardrail-positive-control"):
        errors.append("Engineering README guardrail self-test: positive control was rejected")
    negative = positive.replace(".local/", "")
    if not _engineering_readme_guardrail_errors(negative, "readme-guardrail-negative-control"):
        errors.append("Engineering README guardrail self-test: missing search-scope token was accepted")
    skill_positive = "\n".join(REQUIRED_BLIND_SUPERVISION_SKILL_TOKENS["evolve-device"])
    if _required_text_tokens_errors(
        skill_positive,
        REQUIRED_BLIND_SUPERVISION_SKILL_TOKENS["evolve-device"],
        "skill-token-positive-control",
    ):
        errors.append("Engineering README guardrail self-test: skill token positive control was rejected")
    skill_negative = skill_positive.replace("known solution code", "")
    if not _required_text_tokens_errors(
        skill_negative,
        REQUIRED_BLIND_SUPERVISION_SKILL_TOKENS["evolve-device"],
        "skill-token-negative-control",
    ):
        errors.append("Engineering README guardrail self-test: missing skill token was accepted")
    return errors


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

    example_root = ENGINEERING_ROOT / "examples"
    all_example_paths = sorted(path for path in example_root.rglob("*") if path.is_file())
    task_fixture_paths = [path for path in all_example_paths if path.name.endswith(".task.yaml")]
    manifest_fixture_paths = [
        path for path in all_example_paths if path.name.endswith(".manifest.yaml")
    ]
    result_fixture_paths = [path for path in all_example_paths if path.name.endswith(".result.yaml")]
    all_example_relative = [str(path.relative_to(REPO_ROOT)).replace("\\", "/") for path in all_example_paths]
    task_ids_by_path = {
        str(path.relative_to(REPO_ROOT)).replace("\\", "/"): str(_load(path).get("task_id", ""))
        for path in task_fixture_paths
    }
    project_path = REPO_ROOT / "book" / "project.json"
    if record(project_path):
        errors.extend(
            _example_fixture_binding_errors(
                _load(project_path), all_example_relative, task_ids_by_path, "book/project.json"
            )
        )

    engineering_readme_path = ENGINEERING_ROOT / "README.md"
    if record(engineering_readme_path):
        errors.extend(
            _engineering_readme_guardrail_errors(
                engineering_readme_path.read_text(encoding="utf-8"),
                "engineering/README.md",
            )
        )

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
        if identity.get("binding_status") != "BOUND":
            errors.append(
                f"engineering/registry/devices/{stem}.yaml: active Manifest must have binding_status BOUND"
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
        for product in cloud_plan["products"]:
            if product["disposition"] == "REUSE_EXISTING" and product["apply_mode"] == "EXACT_REPLACE":
                if product["compatibility_status"] != "VERIFIED" or not product["evidence"]:
                    errors.append(
                        f"{relative}: reused product EXACT_REPLACE requires verified compatibility evidence"
                    )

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
    reference_assets = {
        str(item.get("id", "")): item for item in environment_document.get("reference_assets", [])
    }
    missing_reference_ids = REQUIRED_REFERENCE_ASSET_IDS - set(reference_assets)
    if missing_reference_ids:
        errors.append(
            "engineering/registry/environments.yaml: missing required reference asset ids "
            f"{sorted(missing_reference_ids)}"
        )
    reference_policy = reference_assets.get("ws63_sdk_reference_policy", {})
    if reference_policy:
        facts = reference_policy.get("facts", {})
        missing_reference_facts = REQUIRED_REFERENCE_POLICY_FACTS - set(facts)
        if missing_reference_facts:
            errors.append(
                "engineering/registry/environments.yaml: ws63_sdk_reference_policy missing facts "
                f"{sorted(missing_reference_facts)}"
            )
        policy_text = json.dumps(reference_policy, ensure_ascii=False)
        for token in (
            "previous answer worktrees",
            "known solution code",
            ".local",
            "Reference-extracted",
        ):
            if token not in policy_text:
                errors.append(
                    "engineering/registry/environments.yaml: "
                    f"ws63_sdk_reference_policy missing token {token!r}"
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

    doctor_path = ENGINEERING_ROOT / "scripts" / "project_doctor.py"
    if record(doctor_path):
        doctor_text = doctor_path.read_text(encoding="utf-8")
        if "book/ROADMAP.md" not in doctor_text:
            errors.append("engineering/scripts/project_doctor.py: must require book/ROADMAP.md")
        for token in (
            "engineering/memory/records.yaml",
            "engineering/schemas/engineering-memory.schema.json",
            ".codeartsdoer/skills/record-engineering-memory/SKILL.md",
            "engineering/scripts/prepare_codearts_r1r2.py",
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
        errors.extend(
            _required_text_tokens_errors(
                rule_text,
                REQUIRED_BLIND_SUPERVISION_RULE_TOKENS,
                str(rule_path.relative_to(REPO_ROOT)),
            )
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
        blind_tokens = REQUIRED_BLIND_SUPERVISION_SKILL_TOKENS.get(skill_name)
        if blind_tokens is not None:
            errors.extend(
                _required_text_tokens_errors(
                    text,
                    blind_tokens,
                    str(skill_path.relative_to(REPO_ROOT)),
                )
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
    checked.append("engineering/README.md#blind-supervision-guardrail-self-test")
    errors.extend(_engineering_readme_guardrail_self_test())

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
