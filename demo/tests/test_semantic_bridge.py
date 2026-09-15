from __future__ import annotations

import unittest

from demo.semantic_bridge import BridgeKind, submit_natural_language
from demo.plan_only import render_plan_only_prompt


class SemanticBridgeRegressionTests(unittest.TestCase):
    def test_fixed_fifteen_sentence_regression(self) -> None:
        cases = [
            ("开灯", BridgeKind.AGENT_REQUEST, "开灯"),
            ("打开灯。", BridgeKind.AGENT_REQUEST, "开灯"),
            ("帮我开灯", BridgeKind.AGENT_REQUEST, "开灯"),
            ("把灯打开", BridgeKind.AGENT_REQUEST, "开灯"),
            ("关灯", BridgeKind.AGENT_REQUEST, "关灯"),
            ("关闭灯。", BridgeKind.AGENT_REQUEST, "关灯"),
            ("自动模式", BridgeKind.AGENT_REQUEST, "将灯光控制模式切换为 AUTO"),
            ("切换到远程模式", BridgeKind.AGENT_REQUEST, "将灯光控制模式切换为 REMOTE"),
            ("灯开了吗？", BridgeKind.AGENT_REQUEST, "灯开了吗"),
            ("不要开灯", BridgeKind.CLARIFICATION, None),
            ("取消刚才的开灯", BridgeKind.CLARIFICATION, None),
            ("屋里有点暗", BridgeKind.CLARIFICATION, None),
            ("记住我喜欢 26 度", BridgeKind.PREFERENCE, None),
            ("按我的习惯来", BridgeKind.PREFERENCE, None),
            ("我想增加一个空气质量传感器", BridgeKind.CODEARTS_PLAN, None),
        ]
        for text, expected_kind, expected_canonical in cases:
            with self.subTest(text=text):
                result = submit_natural_language(text)
                self.assertEqual(result.kind, expected_kind)
                self.assertEqual(result.canonical_text, expected_canonical)

    def test_empty_and_unknown_text_fail_closed(self) -> None:
        for text in ("", "   ", "帮我把房间调成我平时晚上的状态"):
            with self.subTest(text=text):
                result = submit_natural_language(text)
                self.assertEqual(result.kind, BridgeKind.CLARIFICATION)
                self.assertIsNone(result.canonical_text)

    def test_plan_only_prompt_cannot_be_rendered_for_a_device_command(self) -> None:
        prompt = render_plan_only_prompt("我想增加一个空气质量传感器")
        self.assertIn("严格禁止", prompt)
        self.assertIn("不编辑、创建、删除", prompt)
        self.assertIn("CREATE_DEVICE、EVOLVE_DEVICE", prompt)
        with self.assertRaises(ValueError):
            render_plan_only_prompt("开灯")


if __name__ == "__main__":
    unittest.main()
