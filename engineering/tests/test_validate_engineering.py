from __future__ import annotations

import copy
import json
import unittest

from engineering.scripts import validate_engineering as validator


class EngineeringValidatorRobustnessTests(unittest.TestCase):
    def test_active_task_binding_ignores_archived_task_fixtures(self) -> None:
        active_path = "engineering/examples/current.task.yaml"
        archived_path = "engineering/examples/archive/old.task.yaml"

        errors = validator._example_fixture_binding_errors(
            {"active_task": {"task_id": "current", "task_path": active_path}},
            [active_path, archived_path],
            {active_path: "current"},
            "synthetic-project",
        )

        self.assertEqual(errors, [])

    def test_active_task_null_allows_only_archived_task_fixtures(self) -> None:
        errors = validator._example_fixture_binding_errors(
            {"active_task": None},
            ["engineering/examples/archive/old.task.yaml"],
            {},
            "synthetic-project",
        )

        self.assertEqual(errors, [])

    def test_bad_cloud_product_shape_reports_error_without_keyerror(self) -> None:
        project = json.loads((validator.REPO_ROOT / "book" / "project.json").read_text(encoding="utf-8"))
        task_path = validator.REPO_ROOT / project["active_task"]["task_path"]
        task = copy.deepcopy(validator._load(task_path))
        task["cloud_model_plan"]["products"] = [
            {
                "product_id": "synthetic-product",
                "manifest_path": "gateway/cloud/smarthome-capabilities.json",
            }
        ]

        errors = validator._task_semantic_errors(task, "synthetic-task", {"room_node_01"})

        self.assertTrue(
            any("cloud_model_plan.products[0] is missing schema-required fields" in item for item in errors),
            errors,
        )

    def test_task_rejects_local_only_artifact_references(self) -> None:
        project = json.loads((validator.REPO_ROOT / "book" / "project.json").read_text(encoding="utf-8"))
        task_path = validator.REPO_ROOT / project["active_task"]["task_path"]
        task = copy.deepcopy(validator._load(task_path))
        task["capabilities_after"][0]["verification"]["sources"].append(
            ".local/gateway/checks/synthetic/gateway-doctor.log"
        )

        errors = validator._task_semantic_errors(task, "synthetic-task", {"room_node_01"})

        self.assertTrue(
            any("must summarize local-only evidence" in item for item in errors),
            errors,
        )


if __name__ == "__main__":
    unittest.main()
