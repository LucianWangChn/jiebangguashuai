from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
STDX_REQUIRED = ("stdx.net.http.cjo", "libstdx.net.http.dll")
EXPECTED_CODEARTS_VERSION = "26.8.8"
MINIMUM_PYTHON_VERSION = (3, 10)
MINIMUM_PWSH_MAJOR = 7
MINIMUM_CODEARTS_SECRET_LENGTH = 8
CODEARTS_SECRET_ENVIRONMENT_NAMES = ("CODEARTS_CLI_AK", "CODEARTS_CLI_SK")
EXPECTED_PROJECT_SKILLS = (
    "create-device",
    "evolve-device",
    "inspect-aiot-project",
    "propagate-interface-change",
    "record-engineering-memory",
    "verify-engineering-change",
)


def _sanitized_child_environment(source: dict[str, str] | None = None) -> dict[str, str]:
    environment = dict(os.environ if source is None else source)
    for name in CODEARTS_SECRET_ENVIRONMENT_NAMES:
        environment.pop(name, None)
    return environment


def _run(command: list[str], timeout: int = 30) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            command,
            cwd=REPO_ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            env=_sanitized_child_environment(),
        )
        output = completed.stdout.strip()
        return {
            "ok": completed.returncode == 0,
            "exit_code": completed.returncode,
            "summary": output.splitlines()[-1] if output else "",
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "exit_code": None, "summary": str(exc)}


def _discover_stdx() -> tuple[Path | None, str]:
    configured = os.getenv("CANGJIE_STDX_PATH", "").strip()
    candidates: list[tuple[Path, str]] = []
    if configured:
        candidates.append((Path(configured), "CANGJIE_STDX_PATH"))

    workspace_libs = REPO_ROOT.parent / "tools" / "CangjieMagic" / "libs"
    if workspace_libs.is_dir():
        for anchor in sorted(workspace_libs.rglob(STDX_REQUIRED[0])):
            candidates.append((anchor.parent, "WORKSPACE_CANGJIEMAGIC"))

    seen: set[Path] = set()
    for candidate, source in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if all((resolved / name).is_file() for name in STDX_REQUIRED):
            return resolved, source
    return None, "NONE"


def _discover_codearts_cli() -> tuple[Path | None, str]:
    configured = os.getenv("CODEARTS_CLI_PATH", "").strip()
    if configured:
        try:
            configured_path = Path(configured).resolve()
        except OSError:
            return None, "CODEARTS_CLI_PATH_INVALID"
        if configured_path.is_file():
            return configured_path, "CODEARTS_CLI_PATH"
        return None, "CODEARTS_CLI_PATH_INVALID"

    candidates: list[tuple[Path, str]] = []

    discovered = shutil.which("codearts")
    if discovered:
        candidates.append((Path(discovered), "PATH"))

    user_profile = os.getenv("USERPROFILE", "").strip()
    if user_profile:
        candidates.append(
            (
                Path(user_profile) / ".codeartsdoer" / "installers" / "codearts.cmd",
                "USER_PROFILE_INSTALLER",
            )
        )

    for candidate, source in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved, source
    return None, "NONE"


def _codearts_version_command(path: Path) -> list[str]:
    if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
        return ["cmd", "/d", "/c", str(path), "--version"]
    return [str(path), "--version"]


def _exact_codearts_version(summary: str) -> bool:
    return summary.strip() == EXPECTED_CODEARTS_VERSION


def _version_major(summary: str) -> int | None:
    match = re.fullmatch(r"PowerShell\s+(\d+)\.\d+(?:\.\d+){0,2}", summary.strip())
    return int(match.group(1)) if match else None


def _credential_environment_status(source: dict[str, str] | None = None) -> dict[str, bool]:
    environment = os.environ if source is None else source
    values = [str(environment.get(name, "")) for name in CODEARTS_SECRET_ENVIRONMENT_NAMES]
    present = all(bool(value.strip()) for value in values)
    no_surrounding_whitespace = present and all(value == value.strip() for value in values)
    minimum_length = no_surrounding_whitespace and all(
        len(value) >= MINIMUM_CODEARTS_SECRET_LENGTH for value in values
    )
    return {
        "present": present,
        "no_surrounding_whitespace": no_surrounding_whitespace,
        "minimum_length": minimum_length,
        "ok": minimum_length,
    }


def _parse_project_skill_status(raw: bytes) -> dict[str, Any]:
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {
            "ok": False,
            "format_compatible": False,
            "line_endings": "INVALID_UTF8",
            "missing": list(EXPECTED_PROJECT_SKILLS),
            "not_loaded": [],
            "duplicates": [],
            "malformed": [],
            "unexpected": [],
            "record_count": 0,
            "has_bom": has_bom,
        }

    without_crlf = text.replace("\r\n", "")
    format_compatible = (
        text.count("\r\n") >= len(EXPECTED_PROJECT_SKILLS) - 1
        and "\n" not in without_crlf
        and "\r" not in without_crlf
    )
    line_endings = "CRLF" if format_compatible else "LF_OR_MIXED_OR_INCOMPLETE"
    values: dict[str, bool] = {}
    duplicates: list[str] = []
    malformed: list[str] = []
    unexpected: list[str] = []
    records = text.split("\r\n")
    if records and records[-1] == "":
        records = records[:-1]
    for index, raw_line in enumerate(records, start=1):
        if not raw_line:
            malformed.append(str(index))
            continue
        name, separator, raw_value = raw_line.partition("=")
        if not separator:
            malformed.append(str(index))
            continue
        normalized_name = name.strip()
        if name != normalized_name or raw_value != raw_value.strip():
            malformed.append(str(index))
        if normalized_name not in EXPECTED_PROJECT_SKILLS:
            unexpected.append(normalized_name or str(index))
            continue
        if normalized_name in values:
            duplicates.append(normalized_name)
        values[normalized_name] = raw_value == "true"

    missing = [name for name in EXPECTED_PROJECT_SKILLS if name not in values]
    not_loaded = [name for name in EXPECTED_PROJECT_SKILLS if values.get(name) is False]
    return {
        "ok": (
            format_compatible
            and not missing
            and not not_loaded
            and not duplicates
            and not malformed
            and not unexpected
            and not has_bom
            and len(records) == len(EXPECTED_PROJECT_SKILLS)
        ),
        "format_compatible": format_compatible,
        "line_endings": line_endings,
        "missing": missing,
        "not_loaded": not_loaded,
        "duplicates": sorted(set(duplicates)),
        "malformed": malformed,
        "unexpected": sorted(set(unexpected)),
        "record_count": len(records),
        "has_bom": has_bom,
    }


def _project_skill_status() -> dict[str, Any]:
    status_path = REPO_ROOT / ".codeartsdoer" / "skills" / "ProjectSkillStatus.txt"
    if not status_path.is_file():
        parsed = _parse_project_skill_status(b"")
    else:
        try:
            parsed = _parse_project_skill_status(status_path.read_bytes())
        except OSError as exc:
            parsed = _parse_project_skill_status(b"")
            parsed["read_error"] = type(exc).__name__
    parsed["path"] = status_path.relative_to(REPO_ROOT).as_posix()
    loaded = len(EXPECTED_PROJECT_SKILLS) - len(parsed["missing"]) - len(parsed["not_loaded"])
    parsed["summary"] = (
        f"loaded={loaded}/{len(EXPECTED_PROJECT_SKILLS)} "
        f"format={parsed['line_endings']} missing={len(parsed['missing'])} "
        f"not_loaded={len(parsed['not_loaded'])} duplicates={len(parsed['duplicates'])} "
        f"malformed={len(parsed['malformed'])} unexpected={len(parsed['unexpected'])}"
    )
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Engineering Harness environment doctor")
    parser.add_argument("--hardware", action="store_true", help="also run WS63 workflow Doctor")
    parser.add_argument(
        "--codearts-runner",
        action="store_true",
        help="require pwsh, CodeArts 26.8.8, process-local credentials and all six loaded project Skills",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args()

    checks: dict[str, Any] = {}
    required_files = [
        ".env.example",
        ".gitignore",
        "AGENTS.md",
        "README.md",
        "book/CURRENT_STATE.md",
        "book/AGENTS.md",
        "book/project.json",
        "book/ROADMAP.md",
        "book/contracts/DEVICE_CONTRACT.md",
        "book/contracts/device-contract.schema.json",
        "hardware/ws63/workflow.ps1",
        "gateway/run.ps1",
        "agent/build.ps1",
        "agent/run.ps1",
        ".codeartsdoer/rule/aiot-engineering.mdc",
        ".codeartsdoer/rule/metadata.properties",
        ".codeartsdoer/skills/inspect-aiot-project/SKILL.md",
        ".codeartsdoer/skills/create-device/SKILL.md",
        ".codeartsdoer/skills/evolve-device/SKILL.md",
        ".codeartsdoer/skills/propagate-interface-change/SKILL.md",
        ".codeartsdoer/skills/record-engineering-memory/SKILL.md",
        ".codeartsdoer/skills/verify-engineering-change/SKILL.md",
        "engineering/README.md",
        "engineering/registry/capabilities.yaml",
        "engineering/registry/interfaces.yaml",
        "engineering/registry/environments.yaml",
        "engineering/registry/devices/room_node_01.yaml",
        "engineering/memory/records.yaml",
        "engineering/templates/create-device.yaml",
        "engineering/templates/evolve-device.yaml",
        "engineering/templates/codearts-readonly-audit-prompt.md",
        "engineering/templates/codearts-readonly-allowed-bash.txt",
        "engineering/schemas/capability-registry.schema.json",
        "engineering/schemas/device-manifest.schema.json",
        "engineering/schemas/engineering-result.schema.json",
        "engineering/schemas/engineering-task.schema.json",
        "engineering/schemas/engineering-memory.schema.json",
        "engineering/schemas/environment-registry.schema.json",
        "engineering/schemas/interface-catalog.schema.json",
        "engineering/scripts/validate_engineering.py",
        "engineering/tools/codearts-runner.ps1",
        "engineering/tools/codearts-env-launcher.ps1",
        "engineering/tools/codearts-runner/internal/Harness.Common.ps1",
        "engineering/tools/codearts-runner/internal/Invoke-CodeArtsWorker.ps1",
        "engineering/tools/codearts-runner/internal/Test-CodeArtsAuditEvidence.ps1",
        "engineering/tools/codearts-runner/internal/Test-CodeArtsAuditEvidenceUnit.ps1",
        "engineering/tests/test_codearts_runner.py",
        "engineering/tests/test_codearts_env_launcher.py",
        "references/ws63/README.md",
        "references/ws63/1-3-时空气候窗实验手册.docx",
        "tools/extract_docx_text.py",
    ]
    missing = [path for path in required_files if not (REPO_ROOT / path).is_file()]
    checks["repository_files"] = {"ok": not missing, "missing": missing}

    checks["python"] = {
        "ok": sys.version_info >= MINIMUM_PYTHON_VERSION,
        "minimum_version": ".".join(str(part) for part in MINIMUM_PYTHON_VERSION),
        "summary": f"Python {platform.python_version()}",
    }
    commands = {"cjc": ["cjc", "--version"], "git": ["git", "--version"]}
    for name, command in commands.items():
        checks[name] = (
            _run(command) if shutil.which(command[0]) else {"ok": False, "summary": "not found"}
        )
    curl_check = (
        _run(["curl", "--version"])
        if shutil.which("curl")
        else {"ok": False, "summary": "not found"}
    )
    curl_check["required"] = False
    checks["curl"] = curl_check

    pwsh_check = (
        _run(["pwsh", "--version"])
        if shutil.which("pwsh")
        else {"ok": False, "summary": "not found"}
    )
    pwsh_major = _version_major(str(pwsh_check.get("summary", "")))
    pwsh_check["version_major"] = pwsh_major
    pwsh_check["ok"] = bool(pwsh_check.get("ok")) and pwsh_major is not None and pwsh_major >= MINIMUM_PWSH_MAJOR
    pwsh_check["required"] = args.codearts_runner
    checks["pwsh"] = pwsh_check

    project_skill_status = _project_skill_status()
    project_skill_status["required"] = args.codearts_runner
    checks["project_skill_status"] = project_skill_status

    codearts_path, codearts_source = _discover_codearts_cli()
    codearts_version = (
        _run(_codearts_version_command(codearts_path), timeout=30)
        if codearts_path is not None
        else {"ok": False, "exit_code": None, "summary": "not found"}
    )
    version_match = _exact_codearts_version(str(codearts_version.get("summary", "")))
    credential_status = _credential_environment_status()
    checks["codearts_runtime"] = {
        "ok": (
            bool(codearts_version.get("ok"))
            and version_match
            and credential_status["ok"]
            and bool(pwsh_check.get("ok"))
        ),
        "required": args.codearts_runner,
        "discovered": codearts_path is not None,
        "source": codearts_source,
        "expected_version": EXPECTED_CODEARTS_VERSION,
        "version_match": version_match,
        "credentials_present": credential_status["present"],
        "credential_whitespace_ok": credential_status["no_surrounding_whitespace"],
        "credential_shape_ok": credential_status["minimum_length"],
        "pwsh_ready": bool(pwsh_check.get("ok")),
        "summary": (
            f"source={codearts_source} version_match={version_match} "
            f"auth_env={'present' if credential_status['present'] else 'missing'} "
            f"auth_shape={credential_status['minimum_length']} "
            f"pwsh_ready={bool(pwsh_check.get('ok'))}"
        ),
    }

    stdx_path, stdx_source = _discover_stdx()
    stdx_missing = [name for name in STDX_REQUIRED if stdx_path is None or not (stdx_path / name).is_file()]
    checks["cangjie_stdx"] = {
        "ok": stdx_path is not None and not stdx_missing,
        "configured": bool(os.getenv("CANGJIE_STDX_PATH", "").strip()),
        "discovered": stdx_path is not None,
        "source": stdx_source,
        "missing": stdx_missing,
    }

    checks["engineering_validation"] = _run(
        [sys.executable, "engineering/scripts/validate_engineering.py"], timeout=30
    )
    if args.hardware:
        shell = shutil.which("pwsh") or shutil.which("powershell")
        checks["ws63_doctor"] = (
            _run([shell, "-NoProfile", "-File", "hardware/ws63/workflow.ps1", "-Action", "Doctor"], timeout=60)
            if shell
            else {"ok": False, "summary": "PowerShell not found"}
        )

    ok = all(
        bool(value.get("ok"))
        for value in checks.values()
        if value.get("required", True)
    )
    result = {"ok": ok, "checks": checks, "side_effects": "READ_ONLY"}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for name, value in checks.items():
            marker = "PASS" if value.get("ok") else ("WARN" if not value.get("required", True) else "FAIL")
            print(f"[{marker}] {name}: {value.get('summary', value)}")
        print("PROJECT_DOCTOR_OK" if ok else "PROJECT_DOCTOR_FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
