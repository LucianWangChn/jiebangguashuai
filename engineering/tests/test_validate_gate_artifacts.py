from __future__ import annotations

import copy
import unittest
from pathlib import Path

from engineering.scripts.validate_engineering import (
    _canonical_artifact_id,
    _cloud_change_plan_semantic_errors,
    _device_preflight_semantic_errors,
    _gate_artifact_common_errors,
    _load,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "engineering" / "examples"
ACTIVE_TASK_PATH = "engineering/examples/env_node_01.task.yaml"


@unittest.skip("env_node_01 gate-artifact fixtures were retired with the historical task")
class GateArtifactValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task = _load(EXAMPLES / "env_node_01.task.yaml")
        cls.cloud_path = EXAMPLES / "env_node_01.cloud-change-plan.json"
        cls.preflight_path = EXAMPLES / "env_node_01.device-deployment-preflight.json"
        cls.cloud = _load(cls.cloud_path)
        cls.preflight = _load(cls.preflight_path)

    @staticmethod
    def refresh_id(document: dict, id_field: str) -> None:
        document[id_field] = _canonical_artifact_id(document, id_field)

    def test_current_saved_gate_artifacts_pass_semantic_checks(self) -> None:
        self.assertEqual(
            [],
            _cloud_change_plan_semantic_errors(
                self.cloud, self.cloud_path, self.task, ACTIVE_TASK_PATH
            ),
        )
        self.assertEqual(
            [],
            _device_preflight_semantic_errors(
                self.preflight, self.preflight_path, self.task, ACTIVE_TASK_PATH
            ),
        )

    def test_unresolved_cloud_task_cannot_be_promoted_to_ready(self) -> None:
        document = copy.deepcopy(self.cloud)
        document["observed"]["selected_strategy"] = "BRIDGE_SUBDEVICE"
        document["decision"] = "RESOLVED"
        document["status"] = "READY_FOR_AUTHORIZATION"
        document["exact_apply"]["mode"] = "NONE"
        document["model_diff"] = {
            "status": "NOT_APPLICABLE",
            "current_sha256": None,
            "desired_sha256": None,
            "operations": [],
        }
        document["blockers"] = []
        self.refresh_id(document, "plan_id")
        errors = _cloud_change_plan_semantic_errors(
            document, self.cloud_path, self.task, ACTIVE_TASK_PATH
        )
        self.assertTrue(any("must not be auto-selected" in item for item in errors))
        self.assertTrue(any("NEEDS_DECISION/BLOCKED" in item for item in errors))

    def test_blocked_physical_identity_cannot_be_promoted_to_ready(self) -> None:
        document = copy.deepcopy(self.preflight)
        document["status"] = "READY_FOR_AUTHORIZATION"
        document["blockers"] = []
        self.refresh_id(document, "preflight_id")
        errors = _device_preflight_semantic_errors(
            document, self.preflight_path, self.task, ACTIVE_TASK_PATH
        )
        self.assertTrue(any("VERIFIED target.asset_id" in item for item in errors))
        self.assertTrue(any("binding_status BOUND" in item for item in errors))
        self.assertTrue(any("target-specific serial_port" in item for item in errors))

    def test_present_input_hash_drift_is_rejected(self) -> None:
        document = copy.deepcopy(self.cloud)
        document["inputs"]["task"]["sha256"] = "0" * 64
        self.refresh_id(document, "plan_id")
        errors = _gate_artifact_common_errors(
            document, "synthetic-cloud-plan", "plan_id"
        )
        self.assertTrue(any("sha256 mismatch" in item for item in errors))


if __name__ == "__main__":
    unittest.main()
