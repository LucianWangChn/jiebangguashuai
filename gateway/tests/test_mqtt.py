from __future__ import annotations

import unittest

from iot_gateway.mqtt import build_username


class MqttTests(unittest.TestCase):
    def test_application_username_matches_iotda_format(self) -> None:
        self.assertEqual(
            build_username("ak", "instance", 123),
            "accessKey=ak|timestamp=123|instanceId=instance",
        )
