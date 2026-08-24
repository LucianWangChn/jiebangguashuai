from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
from pathlib import Path


GENERIC_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[REDACTED:GENERIC_SK]"),
    (
        re.compile(
            r"(?i)\b((?:api[_-]?key|access[_-]?key|secret[_-]?key|token|password)\s*[:=]\s*)[^\s,;'\"`]+"
        ),
        r"\1[REDACTED:GENERIC_SECRET]",
    ),
)

PASSTHROUGH_ENV_NAMES = (
    "ALLUSERSPROFILE",
    "APPDATA",
    "CODEARTS_CLI_AK",
    "CODEARTS_CLI_PATH",
    "CODEARTS_CLI_SK",
    "CODEARTS_HOME",
    "CODEARTS_MODEL",
    "COMSPEC",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS",
    "OS",
    "PATH",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PSMODULEPATH",
    "PUBLIC",
    "PYTHONHOME",
    "PYTHONIOENCODING",
    "PYTHONPATH",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERDOMAIN",
    "USERNAME",
    "USERPROFILE",
    "WINDIR",
)


def load_environment(root: Path) -> dict[str, str]:
    env = {
        name: os.environ[name]
        for name in PASSTHROUGH_ENV_NAMES
        if os.environ.get(name)
    }
    env["HUAWEI_CREDENTIALS_INJECTED"] = "1"
    http = _read_kv(root / "HTTP连接信息.txt")
    mqtt = _read_kv(root / "MQTT连接信息.txt")
    projects = _read_kv(root / "项目ID.txt")
    user_keys = _read_csv(root / "用户key.csv")
    endpoint = _first(http, "接入地址")
    if endpoint and not endpoint.lower().startswith(("http://", "https://")):
        endpoint = "https://" + endpoint
    region_match = re.search(r"(cn-[a-z]+-\d+|ap-[a-z]+-\d+|[a-z]+-[a-z]+-\d+)", endpoint)
    region = region_match.group(1) if region_match else ""
    project_id = _project_for_region(projects, region)
    values = {
        "HUAWEICLOUD_IOTDA_ENDPOINT": endpoint,
        "HUAWEICLOUD_PROJECT_ID": project_id,
        "HUAWEICLOUD_IAM_DOMAIN": _first(http, "IAM账号名"),
        "HUAWEICLOUD_IAM_USER": _first(http, "IAM用户名"),
        "HUAWEICLOUD_IAM_PASSWORD": _first(http, "IAM密码"),
        "IOTDA_INSTANCE_ID": _first(mqtt, "iInstanceId"),
        "IOTDA_APP_ACCESS_KEY": _first(mqtt, "access_key"),
        "IOTDA_APP_ACCESS_CODE": _first(mqtt, "access_code"),
        "HUAWEICLOUD_ACCESS_KEY_ID": user_keys.get("Access Key Id", ""),
        "HUAWEICLOUD_SECRET_ACCESS_KEY": user_keys.get("Secret Access Key", ""),
    }
    for name, value in values.items():
        if value:
            env[name] = value
    if not env.get("CODEARTS_CLI_AK") and user_keys.get("Access Key Id"):
        env["CODEARTS_CLI_AK"] = user_keys["Access Key Id"]
    if not env.get("CODEARTS_CLI_SK") and user_keys.get("Secret Access Key"):
        env["CODEARTS_CLI_SK"] = user_keys["Secret Access Key"]
    required = (
        "HUAWEICLOUD_IOTDA_ENDPOINT",
        "HUAWEICLOUD_PROJECT_ID",
        "HUAWEICLOUD_IAM_DOMAIN",
        "HUAWEICLOUD_IAM_USER",
        "HUAWEICLOUD_IAM_PASSWORD",
        "IOTDA_INSTANCE_ID",
    )
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise ValueError("credential directory is missing: " + ", ".join(missing))
    env.setdefault("PYTHONIOENCODING", "utf-8:replace")
    return env


def secret_markers(env: dict[str, str]) -> dict[str, str]:
    markers: dict[str, str] = {}
    for name, value in env.items():
        if not value or len(value) < 4:
            continue
        if not _is_secret_name(name):
            continue
        markers[value] = name
    return dict(sorted(markers.items(), key=lambda item: len(item[0]), reverse=True))


def redact(text: str, markers: dict[str, str]) -> str:
    redacted = text
    for value, name in markers.items():
        redacted = redacted.replace(value, f"[REDACTED:{name}]")
    for pattern, replacement in GENERIC_SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def configure_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="replace")


def _is_secret_name(name: str) -> bool:
    upper = name.upper()
    if upper in {"CODEARTS_CLI_AK", "CODEARTS_CLI_SK"}:
        return True
    if upper.endswith(("_AK", "_SK")):
        return True
    return any(
        marker in upper
        for marker in (
            "ACCESS_CODE",
            "ACCESS_KEY",
            "APP_ACCESS_CODE",
            "APP_ACCESS_KEY",
            "IAM_PASSWORD",
            "PASSWORD",
            "SECRET",
            "TOKEN",
        )
    )


def _read_kv(path: Path) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^([^:=：]+)[:=：](.*)$", line.strip())
        if match:
            result.setdefault(match.group(1).strip(), []).append(match.group(2).strip())
    return result


def _read_csv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle), None)
    return {str(key): str(value) for key, value in (row or {}).items() if value is not None}


def _first(values: dict[str, list[str]], name: str) -> str:
    return values.get(name, [""])[0].strip()


def _project_for_region(values: dict[str, list[str]], region: str) -> str:
    project_ids = values.get("项目ID", [])
    regions = values.get("所属区域", [])
    for index, item in enumerate(regions):
        if item.strip() == region and index < len(project_ids):
            return project_ids[index].strip()
    return project_ids[0].strip() if project_ids else ""


def main() -> int:
    configure_stdout()
    parser = argparse.ArgumentParser(description="Inject Huawei credentials into one child process")
    parser.add_argument("--cred-dir", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("command is required")
    try:
        env = load_environment(Path(args.cred_dir))
    except ValueError as exc:
        print(str(exc))
        return 2
    markers = secret_markers(env)
    process = subprocess.Popen(
        command,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert process.stdout is not None
    for line in process.stdout:
        sys.stdout.write(redact(line, markers))
        sys.stdout.flush()
    return int(process.wait())


if __name__ == "__main__":
    raise SystemExit(main())
