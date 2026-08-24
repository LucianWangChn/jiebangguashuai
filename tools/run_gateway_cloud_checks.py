from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def _configure_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="replace")


def _run(
    name: str,
    command: list[str],
    log_dir: Path,
    env: dict[str, str],
) -> dict[str, object]:
    _configure_stdout()
    started_at = datetime.now(timezone.utc).isoformat()
    completed = subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    log_path = log_dir / f"{name}.log"
    log_path.write_text(completed.stdout, encoding="utf-8")
    print(f"== {name} exit={completed.returncode} log={log_path.relative_to(REPO_ROOT).as_posix()}")
    print(completed.stdout, end="" if completed.stdout.endswith("\n") else "\n")
    return {
        "name": name,
        "command": command,
        "exit_code": completed.returncode,
        "started_at": started_at,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "log": log_path.relative_to(REPO_ROOT).as_posix(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the canonical Gateway R2/R3 software and cloud readback checks."
    )
    parser.add_argument("--target-device", default="room_node_01")
    parser.add_argument(
        "--skip-cloud",
        action="store_true",
        help="Run only R2 software checks when R3 cloud credentials are not authorized.",
    )
    args = parser.parse_args()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    log_dir = REPO_ROOT / ".local" / "gateway" / "checks" / timestamp
    log_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    python_path = str(REPO_ROOT / "gateway")
    if env.get("PYTHONPATH"):
        python_path = python_path + os.pathsep + env["PYTHONPATH"]
    env["PYTHONPATH"] = python_path

    steps: list[tuple[str, list[str]]] = [
        ("engineering-validation", [sys.executable, "engineering/scripts/validate_engineering.py"]),
        (
            "gateway-tests",
            [sys.executable, "-m", "unittest", "discover", "-s", "gateway/tests", "-v"],
        ),
        ("gateway-compileall", [sys.executable, "-m", "compileall", "-q", "gateway/iot_gateway"]),
    ]
    if not args.skip_cloud:
        steps = [
            (
                "write-gateway-config",
                [
                    sys.executable,
                    "./tools/write_gateway_config_from_env.py",
                    "--target-device",
                    args.target_device,
                ],
            ),
            *steps,
            *[
                ("gateway-doctor", [sys.executable, "-m", "iot_gateway.cli", "doctor"]),
                ("gateway-sync-cloud", [sys.executable, "-m", "iot_gateway.cli", "sync-cloud"]),
            ],
        ]

    results = [_run(name, command, log_dir, env) for name, command in steps]
    ok = all(int(result["exit_code"]) == 0 for result in results)
    summary = {
        "ok": ok,
        "target_device": args.target_device,
        "skip_cloud": args.skip_cloud,
        "log_dir": log_dir.relative_to(REPO_ROOT).as_posix(),
        "results": results,
    }
    (log_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
