from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
STDX_REQUIRED = ("stdx.net.http.cjo", "libstdx.net.http.dll")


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


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Engineering Harness environment doctor")
    parser.add_argument("--hardware", action="store_true", help="also run WS63 workflow Doctor")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args()

    checks: dict[str, Any] = {}
    required_files = [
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
        "engineering/schemas/capability-registry.schema.json",
        "engineering/schemas/device-manifest.schema.json",
        "engineering/schemas/engineering-result.schema.json",
        "engineering/schemas/engineering-task.schema.json",
        "engineering/schemas/engineering-memory.schema.json",
        "engineering/schemas/environment-registry.schema.json",
        "engineering/schemas/interface-catalog.schema.json",
        "engineering/scripts/validate_engineering.py",
        "engineering/scripts/prepare_codearts_r1r2.py",
    ]
    missing = [path for path in required_files if not (REPO_ROOT / path).is_file()]
    checks["repository_files"] = {"ok": not missing, "missing": missing}

    commands = {
        "python": ["python", "--version"],
        "cjc": ["cjc", "--version"],
        "git": ["git", "--version"],
    }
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
