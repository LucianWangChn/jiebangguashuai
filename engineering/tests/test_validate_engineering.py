from __future__ import annotations

import copy
import unittest

from engineering.scripts import validate_engineering as validator


class EngineeringValidatorRobustnessTests(unittest.TestCase):
    def test_bad_cloud_product_shape_reports_error_without_keyerror(self) -> None:
        task_path = (
            validator.REPO_ROOT
            / "engineering"
            / "examples"
            / "cloud-gateway-registration-r1-r3-20260825-0315.task.yaml"
        )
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


if __name__ == "__main__":
    unittest.main()
