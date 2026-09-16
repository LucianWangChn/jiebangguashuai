from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
from pathlib import Path


def load_environment(root: Path) -> dict[str, str]:
    env = dict(os.environ)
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
    iam_password = ""
    for k, v in user_keys.items():
        if ("密码" in k or "password" in k.lower()) and v and v.strip():
            iam_password = v.strip()
            break
    if not iam_password:
        iam_password = _first(http, "IAM密码")
    values = {
        "HUAWEICLOUD_IOTDA_ENDPOINT": endpoint,
        "HUAWEICLOUD_PROJECT_ID": project_id,
        "HUAWEICLOUD_IAM_DOMAIN": _first(http, "IAM账号名"),
        "HUAWEICLOUD_IAM_USER": _first(http, "IAM用户名"),
        "HUAWEICLOUD_IAM_PASSWORD": iam_password,
        "IOTDA_INSTANCE_ID": _first(mqtt, "iInstanceId"),
        "IOTDA_APP_ACCESS_KEY": _first(mqtt, "access_key"),
        "IOTDA_APP_ACCESS_CODE": _first(mqtt, "access_code"),
        "HUAWEICLOUD_ACCESS_KEY_ID": user_keys.get("Access Key Id", ""),
        "HUAWEICLOUD_SECRET_ACCESS_KEY": user_keys.get("Secret Access Key", ""),
    }
    for name, value in values.items():
        if value:
            env[name] = value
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
    return env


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
    project_names = values.get("项目名称", [])
    regions = values.get("所属区域", []) or values.get("区域", [])
    for index, item in enumerate(project_names):
        if item.strip() == region and index < len(project_ids):
            return project_ids[index].strip()
    for index, item in enumerate(regions):
        if region in item.strip() and index < len(project_ids):
            return project_ids[index].strip()
    return project_ids[0].strip() if project_ids else ""


def main() -> int:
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
    return int(subprocess.run(command, env=env).returncode)


if __name__ == "__main__":
    raise SystemExit(main())
