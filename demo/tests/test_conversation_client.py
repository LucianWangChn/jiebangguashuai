from __future__ import annotations

import unittest

from voice.conversation import ConversationClient


class FakeConversation(ConversationClient):
    def __init__(self) -> None:
        super().__init__("http://example.invalid", "token", principal="tester", device_id="room_node_01")
        self.calls: list[tuple[str, dict]] = []

    def _http(self, path: str, body: dict) -> dict:
        self.calls.append((path, body))
        if path.endswith("requests"):
            return {
                "request_id": body["request_id"],
                "status": "PENDING_AUTHORIZATION",
                "speech": "这个操作需要确认，要执行吗？",
                "speech_preset": "confirm",
            }
        return {
            "request_id": body["request_id"],
            "status": "SUCCESS" if body["approved"] else "DENIED",
            "speech": "已经处理好了。" if body["approved"] else "已取消。",
            "speech_preset": None,
        }


class ConversationClientTests(unittest.TestCase):
    def test_submit_preserves_principal_and_returns_confirmation_turn(self) -> None:
        client = FakeConversation()
        turn = client.submit("帮我开灯", request_id="voice-1")
        self.assertTrue(turn.needs_authorization)
        self.assertEqual(turn.speech_preset, "confirm")
        path, body = client.calls[0]
        self.assertEqual(path, "/api/v1/requests")
        self.assertEqual(body["principal"], "tester")
        self.assertEqual(body["text"], "帮我开灯")

    def test_authorization_reuses_same_request_id(self) -> None:
        client = FakeConversation()
        approved = client.authorize("voice-2", True)
        self.assertEqual(approved.status, "SUCCESS")
        self.assertEqual(client.calls[-1][1]["request_id"], "voice-2")
        self.assertTrue(client.calls[-1][1]["approved"])

    def test_empty_text_and_request_id_fail_closed(self) -> None:
        client = FakeConversation()
        with self.assertRaises(ValueError):
            client.submit("  ")
        with self.assertRaises(ValueError):
            client.authorize("", True)


if __name__ == "__main__":
    unittest.main()