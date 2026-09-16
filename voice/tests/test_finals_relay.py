from __future__ import annotations

import unittest

from voice.finals_relay import HOME_REPLY, _fixed_reply


class FinalsRelayReplyTests(unittest.TestCase):
    def test_open_light_reply_is_exact(self) -> None:
        self.assertEqual(_fixed_reply("把灯打开。", "ignored"), "已开灯。")

    def test_homecoming_reply_is_exact(self) -> None:
        self.assertEqual(_fixed_reply("我马上回家。", "ignored"), HOME_REPLY)
        self.assertIn("灯光自动", HOME_REPLY)
        self.assertIn("亮度65%", HOME_REPLY)
        self.assertIn("空调26度", HOME_REPLY)
        self.assertIn("窗帘打开", HOME_REPLY)

    def test_codearts_reply_is_exact(self) -> None:
        command = "小星，我有一个新的空气质量传感器，帮我接进系统。"
        self.assertEqual(_fixed_reply(command, "ignored"), "正在启动码道。")

    def test_dynamic_room_status_is_not_overwritten(self) -> None:
        requested = "现在屋里温度24.6度，湿度55%，环境偏暗。"
        self.assertEqual(_fixed_reply("现在屋里什么状态", requested), requested)


if __name__ == "__main__":
    unittest.main()
