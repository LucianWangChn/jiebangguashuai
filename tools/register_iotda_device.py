from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GATEWAY_ROOT = REPO_ROOT / "gateway"
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))

from iot_gateway.cloud import ensure_device_registration
from iot_gateway.config import GatewayConfig
from iot_gateway.iotda import IoTDAClient


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Plan or apply IoTDA device registration for the Gateway primary device."
    )
    parser.add_argument("--config", default="", help="optional gateway JSON config path")
    parser.add_argument("--device-name", default="", help="IoTDA device_name; defaults to logical id")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="create/update the device and read it back; without this flag the command is read-only",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = GatewayConfig.from_sources(args.config or None)
    config.require_device()
    device_name = args.device_name.strip() or config.logical_device_id
    client = IoTDAClient(config)
    result = ensure_device_registration(client, config, device_name, apply=args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
