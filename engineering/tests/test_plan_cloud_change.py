from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from engineering.scripts.plan_cloud_change import build_cloud_change_plan


REPO_ROOT = Path(__file__).resolve().parents[2]


class CloudChangePlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        schema = json.loads(
            (REPO_ROOT / "engineering/schemas/cloud-change-plan.schema.json").read_text(
                encoding="utf-8"
            )
        )
        cls.validator = Draft202012Validator(schema)

    def assert_schema_valid(self, document: dict) -> None:
        errors = sorted(self.validator.iter_errors(document), key=lambda item: list(item.path))
        self.assertEqual([], [f"{list(item.path)}: {item.message}" for item in errors])

    def build_exact_plan(
        self,
        task_affected: list[str],
        manifest_affected: list[str],
        inventory_devices: list[str],
    ) -> dict:
        with tempfile.TemporaryDirectory(prefix="cloud-plan-gate-") as directory:
            root = Path(directory)
            task = {
                "task_id": "synthetic-exact-gate",
                "target_device": "node_a",
                "cloud_model_plan": {
                    "status": "RESOLVED",
                    "strategy": "REUSE_EXISTING_PRODUCT",
                    "exact_apply": {
                        "mode": "EXACT_REPLACE",
                        "affected_devices": task_affected,
                        "compatibility_status": "VERIFIED",
                        "evidence": ["compatibility"],
                    },
                },
            }
            manifest = {
                "identity": {
                    "logical_device_id": {
                        "value": "node_a",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    }
                },
                "cloud": {
                    "representation": {
                        "value": "DIRECT_DEVICE",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    },
                    "exact_model": {
                        "affected_devices": manifest_affected,
                        "compatibility_status": "VERIFIED",
                        "evidence": ["compatibility"],
                    },
                },
            }
            values = {
                "task.yaml": task,
                "manifest.yaml": manifest,
                "current.json": {"model": 1},
                "desired.json": {"model": 2},
                "inventory.yaml": {"logical_devices": inventory_devices},
            }
            paths: dict[str, Path] = {}
            for name, value in values.items():
                path = root / name
                path.write_text(
                    json.dumps(value) if path.suffix == ".json" else yaml.safe_dump(value),
                    encoding="utf-8",
                )
                paths[name] = path
            return build_cloud_change_plan(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["current.json"],
                paths["desired.json"],
                paths["inventory.yaml"],
            )

    def test_current_env_plan_blocks_without_choosing_bridge_representation(self) -> None:
        plan = build_cloud_change_plan(
            "engineering/examples/env_node_01.task.yaml",
            "engineering/examples/env_node_01.manifest.yaml",
        )
        self.assert_schema_valid(plan)
        self.assertEqual("BLOCKED", plan["status"])
        self.assertEqual("NEEDS_DECISION", plan["decision"])
        self.assertIsNone(plan["observed"]["selected_strategy"])
        self.assertEqual("BRIDGE_SUBDEVICE", plan["observed"]["manifest_representation"]["value"])
        self.assertEqual("PARTIAL", plan["observed"]["manifest_representation"]["status"])
        self.assertIn(
            "CLOUD_REPRESENTATION_NEEDS_DECISION",
            {item["code"] for item in plan["blockers"]},
        )
        self.assertFalse(plan["apply"])
        self.assertTrue(all(value is False for value in plan["external_actions"].values()))

    def test_exact_replace_plan_is_deterministic_and_covers_full_inventory(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cloud-plan-test-") as directory:
            root = Path(directory)
            task = {
                "task_id": "synthetic-cloud-plan",
                "target_device": "node_a",
                "cloud_model_plan": {
                    "status": "RESOLVED",
                    "strategy": "REUSE_EXISTING_PRODUCT",
                    "exact_apply": {
                        "mode": "EXACT_REPLACE",
                        "affected_devices": ["node_b", "node_a"],
                        "compatibility_status": "VERIFIED",
                        "evidence": ["synthetic compatibility matrix"],
                    },
                },
            }
            manifest = {
                "identity": {
                    "logical_device_id": {
                        "value": "node_a",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    }
                },
                "cloud": {
                    "representation": {
                        "value": "DIRECT_DEVICE",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    },
                    "exact_model": {
                        "affected_devices": ["node_a", "node_b"],
                        "compatibility_status": "VERIFIED",
                        "evidence": ["synthetic compatibility matrix"],
                    },
                },
            }
            current = {"service": {"properties": {"temperature": "int"}}}
            desired = {
                "service": {
                    "properties": {"temperature": "number", "humidity": "number"}
                }
            }
            inventory = {"logical_devices": ["node_b", "node_a"]}
            paths = {}
            for name, value in {
                "task.yaml": task,
                "manifest.yaml": manifest,
                "current.json": current,
                "desired.json": desired,
                "inventory.yaml": inventory,
            }.items():
                path = root / name
                if path.suffix == ".json":
                    path.write_text(json.dumps(value), encoding="utf-8")
                else:
                    path.write_text(yaml.safe_dump(value, sort_keys=False), encoding="utf-8")
                paths[name] = path

            args = (
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["current.json"],
                paths["desired.json"],
                paths["inventory.yaml"],
            )
            first = build_cloud_change_plan(*args)
            second = build_cloud_change_plan(*args)
            self.assert_schema_valid(first)
            self.assertEqual(first, second)
            self.assertEqual("READY_FOR_AUTHORIZATION", first["status"])
            self.assertEqual(["node_a", "node_b"], first["exact_apply"]["inventory_devices"])
            self.assertEqual([], first["blockers"])
            self.assertEqual(
                [
                    "/service/properties/humidity",
                    "/service/properties/temperature",
                ],
                [item["path"] for item in first["model_diff"]["operations"]],
            )

    def test_inventory_mismatch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cloud-plan-mismatch-") as directory:
            root = Path(directory)
            task = {
                "task_id": "synthetic-mismatch",
                "target_device": "node_a",
                "cloud_model_plan": {
                    "status": "RESOLVED",
                    "strategy": "REUSE_EXISTING_PRODUCT",
                    "exact_apply": {
                        "mode": "EXACT_REPLACE",
                        "affected_devices": ["node_a"],
                        "compatibility_status": "VERIFIED",
                        "evidence": ["compatibility"],
                    },
                },
            }
            manifest = {
                "identity": {
                    "logical_device_id": {
                        "value": "node_a",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    }
                },
                "cloud": {
                    "representation": {
                        "value": "DIRECT_DEVICE",
                        "status": "VERIFIED",
                        "source": "synthetic",
                    },
                    "exact_model": {
                        "affected_devices": ["node_a"],
                        "compatibility_status": "VERIFIED",
                        "evidence": ["compatibility"],
                    },
                },
            }
            files = {
                "task.yaml": task,
                "manifest.yaml": manifest,
                "current.json": {"model": 1},
                "desired.json": {"model": 2},
                "inventory.yaml": {"logical_devices": ["node_a", "node_b"]},
            }
            paths = {}
            for name, value in files.items():
                path = root / name
                path.write_text(
                    json.dumps(value) if path.suffix == ".json" else yaml.safe_dump(value),
                    encoding="utf-8",
                )
                paths[name] = path
            plan = build_cloud_change_plan(
                paths["task.yaml"],
                paths["manifest.yaml"],
                paths["current.json"],
                paths["desired.json"],
                paths["inventory.yaml"],
            )
            self.assert_schema_valid(plan)
            self.assertEqual("BLOCKED", plan["status"])
            self.assertIn(
                "AFFECTED_DEVICE_SET_MISMATCH",
                {item["code"] for item in plan["blockers"]},
            )

    def test_empty_exact_replace_inventory_fails_closed(self) -> None:
        plan = self.build_exact_plan([], [], [])
        self.assert_schema_valid(plan)
        self.assertEqual("BLOCKED", plan["status"])
        codes = {item["code"] for item in plan["blockers"]}
        self.assertIn("AFFECTED_DEVICE_SET_MISSING", codes)
        self.assertIn("AFFECTED_DEVICE_INVENTORY_EMPTY", codes)

    def test_conflicting_affected_device_sources_fail_closed(self) -> None:
        plan = self.build_exact_plan(["node_a"], ["node_b"], ["node_a", "node_b"])
        self.assert_schema_valid(plan)
        self.assertEqual("BLOCKED", plan["status"])
        self.assertIn(
            "AFFECTED_DEVICE_DECLARATION_CONFLICT",
            {item["code"] for item in plan["blockers"]},
        )


if __name__ == "__main__":
    unittest.main()
