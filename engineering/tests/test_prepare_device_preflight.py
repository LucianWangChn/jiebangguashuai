from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from engineering.scripts.prepare_device_preflight import build_device_preflight


REPO_ROOT = Path(__file__).resolve().parents[2]
FIRMWARE_SHA256 = "1" * 64


class DeviceDeploymentPreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        schema = json.loads(
            (
                REPO_ROOT
                / "engineering/schemas/device-deployment-preflight.schema.json"
            ).read_text(encoding="utf-8")
        )
        cls.validator = Draft202012Validator(schema)

    def assert_schema_valid(self, document: dict) -> None:
        errors = sorted(self.validator.iter_errors(document), key=lambda item: list(item.path))
        self.assertEqual([], [f"{list(item.path)}: {item.message}" for item in errors])

    def test_current_env_preflight_preserves_unknown_identity_and_blocks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-blocked-") as directory:
            root = Path(directory)
            verified = lambda value: {"value": value, "status": "VERIFIED", "source": "synthetic"}
            task = {"task_id": "synthetic-blocked", "target_device": "env_node_01"}
            manifest = {
                "identity": {
                    "logical_device_id": verified("env_node_01"),
                    "asset_id": {"value": None, "status": "UNKNOWN", "source": "synthetic"},
                    "binding_status": "UNBOUND",
                    "board_family": verified("WS63"),
                    "board_model": {"value": None, "status": "UNKNOWN", "source": "synthetic"},
                    "hardware_revision": {"value": None, "status": "UNKNOWN", "source": "synthetic"},
                },
                "firmware": {
                    "build_profile": verified("ENV_NODE"),
                    "expected_boot_marker": {
                        "value": "ENV_NODE_BOOT",
                        "status": "PARTIAL",
                        "source": "synthetic source marker",
                    },
                },
                "topology": {
                    "mode": {
                        "value": "SLE_BRIDGE",
                        "status": "PARTIAL",
                        "source": "synthetic",
                    },
                    "links": [{"peer_logical_device_id": "room_node_01", "transport": "SLE"}],
                },
            }
            peer = {
                "identity": {
                    "logical_device_id": verified("room_node_01"),
                    "binding_status": "BOUND",
                }
            }
            task_path = root / "task.yaml"
            manifest_path = root / "manifest.yaml"
            peer_path = root / "peer.yaml"
            task_path.write_text(yaml.safe_dump(task), encoding="utf-8")
            manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
            peer_path.write_text(yaml.safe_dump(peer, sort_keys=False), encoding="utf-8")

            preflight = build_device_preflight(task_path, manifest_path, peer_manifest_path=peer_path)
            self.assert_schema_valid(preflight)
            self.assertEqual("BLOCKED", preflight["status"])
            self.assertIsNone(preflight["target"]["asset_id"]["value"])
            self.assertEqual("UNKNOWN", preflight["target"]["asset_id"]["status"])
            self.assertEqual("PARTIAL", preflight["peer_binding"]["status"])
            self.assertFalse(preflight["apply"])
            self.assertTrue(all(value is False for value in preflight["external_actions"].values()))
            codes = {item["code"] for item in preflight["blockers"]}
            self.assertIn("DEVICE_UNBOUND", codes)
            self.assertIn("SERIAL_PORT_UNKNOWN", codes)
            self.assertIn("BUILD_MAP_EVIDENCE_MISSING", codes)
            self.assertIn("SLE_PEER_RUNTIME_UNVERIFIED", codes)

    def _write_ready_inputs(self, root: Path) -> dict[str, Path]:
        verified = lambda value: {"value": value, "status": "VERIFIED", "source": "synthetic"}
        task = {"task_id": "synthetic-r4", "target_device": "env_node_01"}
        manifest = {
            "identity": {
                "logical_device_id": verified("env_node_01"),
                "asset_id": verified("A02"),
                "binding_status": "BOUND",
                "board_family": verified("WS63"),
                "board_model": verified("Synthetic WS63 board"),
                "hardware_revision": verified("rev-a"),
            },
            "hardware": {
                "sensors": [
                    {"id": "temperature", "status": "VERIFIED"},
                    {"id": "humidity", "status": "VERIFIED"},
                ],
                "actuators": [],
                "displays": [],
                "buses": [{"id": "env_sensor_bus", "status": "VERIFIED"}],
                "pins": [
                    {"id": "env_sensor_signal_0", "status": "VERIFIED"},
                    {"id": "env_sensor_signal_1", "status": "VERIFIED"},
                ],
            },
            "firmware": {
                "build_profile": verified("ENV_NODE"),
                "expected_boot_marker": {
                    "value": "ENV_NODE_BOOT",
                    "status": "PARTIAL",
                    "source": "synthetic source marker",
                },
                "last_verified_artifact": {
                    "build_id": "synthetic-build",
                    "sha256": FIRMWARE_SHA256,
                    "flashed": False,
                },
            },
            "topology": {
                "mode": {"value": "DIRECT_IOTDA", "status": "VERIFIED", "source": "synthetic"},
                "links": [],
            },
        }
        build_result = {
            "run_id": "synthetic-build",
            "result": "BUILD_SUCCESS",
            "profile": "ENV_NODE",
            "firmware_sha256": FIRMWARE_SHA256,
            "map_validation": {"valid": True},
        }
        config = {
            "logical_device_id": "env_node_01",
            "asset_id": "A02",
            "serial": {
                "port": "COM_TEST_ENV",
                "expected_pnp_id_regex": "^SYNTHETIC$",
            },
        }
        peer = {
            "identity": {
                "logical_device_id": verified("room_node_01"),
                "binding_status": "BOUND",
            }
        }
        paths: dict[str, Path] = {}
        for name, value in {
            "task.yaml": task,
            "manifest.yaml": manifest,
            "build.json": build_result,
            "device.json": config,
            "peer.yaml": peer,
        }.items():
            path = root / name
            path.write_text(
                json.dumps(value) if path.suffix == ".json" else yaml.safe_dump(value),
                encoding="utf-8",
            )
            paths[name] = path
        return paths

    def test_ready_preflight_is_deterministic_and_still_performs_no_live_check(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-test-") as directory:
            paths = self._write_ready_inputs(Path(directory))
            args = (
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["build.json"],
                paths["device.json"],
                None,
            )
            first = build_device_preflight(*args)
            second = build_device_preflight(*args)
            self.assert_schema_valid(first)
            self.assertEqual(first, second)
            self.assertEqual("READY_FOR_AUTHORIZATION", first["status"])
            self.assertEqual([], first["blockers"])
            self.assertEqual("VERIFIED_BUILD_E1", first["firmware"]["build_status"])
            self.assertEqual("COM_TEST_ENV", first["physical_binding"]["serial_port"]["value"])
            self.assertIn("PNP_IDENTITY", first["live_checks_required"])
            self.assertTrue(all(value is False for value in first["external_actions"].values()))

    def test_mismatched_device_config_is_not_adopted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-mismatch-") as directory:
            paths = self._write_ready_inputs(Path(directory))
            config = json.loads(paths["device.json"].read_text(encoding="utf-8"))
            config["logical_device_id"] = "room_node_01"
            paths["device.json"].write_text(json.dumps(config), encoding="utf-8")
            preflight = build_device_preflight(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["build.json"],
                paths["device.json"],
                None,
            )
            self.assert_schema_valid(preflight)
            self.assertEqual("BLOCKED", preflight["status"])
            self.assertIsNone(preflight["physical_binding"]["serial_port"]["value"])
            self.assertIn(
                "DEVICE_CONFIG_TARGET_MISMATCH",
                {item["code"] for item in preflight["blockers"]},
            )

    def test_string_false_map_validation_cannot_become_ready(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-map-type-") as directory:
            paths = self._write_ready_inputs(Path(directory))
            build_result = json.loads(paths["build.json"].read_text(encoding="utf-8"))
            build_result["map_validation"]["valid"] = "false"
            paths["build.json"].write_text(json.dumps(build_result), encoding="utf-8")
            preflight = build_device_preflight(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["build.json"],
                paths["device.json"],
                None,
            )
            self.assert_schema_valid(preflight)
            self.assertEqual("BLOCKED", preflight["status"])
            self.assertIsNone(preflight["firmware"]["map_valid"])
            self.assertIn(
                "BUILD_MAP_EVIDENCE_MISSING",
                {item["code"] for item in preflight["blockers"]},
            )

    def test_unverified_board_family_cannot_become_ready(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-board-family-") as directory:
            paths = self._write_ready_inputs(Path(directory))
            manifest = yaml.safe_load(paths["manifest.yaml"].read_text(encoding="utf-8"))
            manifest["identity"]["board_family"] = {
                "value": None,
                "status": "UNKNOWN",
                "source": "synthetic",
            }
            paths["manifest.yaml"].write_text(
                yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
            )
            preflight = build_device_preflight(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["build.json"],
                paths["device.json"],
                None,
            )
            self.assert_schema_valid(preflight)
            self.assertEqual("BLOCKED", preflight["status"])
            self.assertIn(
                "BOARD_FAMILY_UNVERIFIED",
                {item["code"] for item in preflight["blockers"]},
            )

    def test_bound_sle_peer_identity_alone_is_only_partial(self) -> None:
        with tempfile.TemporaryDirectory(prefix="device-preflight-sle-peer-") as directory:
            paths = self._write_ready_inputs(Path(directory))
            manifest = yaml.safe_load(paths["manifest.yaml"].read_text(encoding="utf-8"))
            manifest["topology"] = {
                "mode": {
                    "value": "SLE_BRIDGE",
                    "status": "PARTIAL",
                    "source": "synthetic",
                },
                "links": [
                    {
                        "peer_logical_device_id": "room_node_01",
                        "transport": "SLE",
                    }
                ],
            }
            paths["manifest.yaml"].write_text(
                yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
            )
            preflight = build_device_preflight(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["build.json"],
                paths["device.json"],
                paths["peer.yaml"],
            )
            self.assert_schema_valid(preflight)
            self.assertEqual("BLOCKED", preflight["status"])
            self.assertEqual("PARTIAL", preflight["peer_binding"]["status"])
            self.assertIn(
                "SLE_PEER_RUNTIME_UNVERIFIED",
                {item["code"] for item in preflight["blockers"]},
            )


if __name__ == "__main__":
    unittest.main()
