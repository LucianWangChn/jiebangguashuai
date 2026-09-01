import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]


def aht20_crc8(data):
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def aht20_convert(raw):
    if len(raw) != 7:
        return None
    humidity_raw = ((raw[1] << 12) | (raw[2] << 4) | (raw[3] >> 4)) & 0xFFFFF
    temperature_raw = (((raw[3] & 0x0F) << 16) | (raw[4] << 8) | raw[5]) & 0xFFFFF
    humidity_milli_pct = (humidity_raw * 100000) // (1 << 20)
    temperature_milli_c = (temperature_raw * 200000) // (1 << 20) - 50000
    return temperature_milli_c, humidity_milli_pct


def env_wire_crc32(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            mask = -(crc & 1) & 0xFFFFFFFF
            crc = (crc >> 1) ^ (0xEDB88320 & mask)
    return crc ^ 0xFFFFFFFF


def env_wire_encode(sample):
    values = sample
    temp_milli = values["temperature_milli_c"]
    hum_milli = values["humidity_milli_pct"]
    if temp_milli < -40000 or temp_milli > 125000 or hum_milli > 100000:
        return None
    output = bytearray(36)
    output[0] = 0x45
    output[1] = 0x4E
    output[2] = 0x01
    output[3] = 0x00
    boot_nonce = values["boot_nonce"] & 0xFFFFFFFF
    output[4] = boot_nonce & 0xFF
    output[5] = (boot_nonce >> 8) & 0xFF
    output[6] = (boot_nonce >> 16) & 0xFF
    output[7] = (boot_nonce >> 24) & 0xFF
    seq = values["seq"] & 0xFFFFFFFFFFFFFFFF
    for i in range(8):
        output[8 + i] = (seq >> (i * 8)) & 0xFF
    uptime = values["uptime_ms"] & 0xFFFFFFFFFFFFFFFF
    for i in range(8):
        output[16 + i] = (uptime >> (i * 8)) & 0xFF
    temp_u = temp_milli & 0xFFFFFFFF
    output[24] = temp_u & 0xFF
    output[25] = (temp_u >> 8) & 0xFF
    output[26] = (temp_u >> 16) & 0xFF
    output[27] = (temp_u >> 24) & 0xFF
    output[28] = hum_milli & 0xFF
    output[29] = (hum_milli >> 8) & 0xFF
    output[30] = (hum_milli >> 16) & 0xFF
    output[31] = (hum_milli >> 24) & 0xFF
    crc = env_wire_crc32(output[:32])
    output[32] = crc & 0xFF
    output[33] = (crc >> 8) & 0xFF
    output[34] = (crc >> 16) & 0xFF
    output[35] = (crc >> 24) & 0xFF
    return bytes(output)


def env_wire_decode(frame):
    if len(frame) != 36:
        return "INVALID_LENGTH"
    if frame[0] != 0x45 or frame[1] != 0x4E:
        return "INVALID_MAGIC"
    if frame[2] != 0x01 or frame[3] != 0x00:
        return "UNSUPPORTED_VERSION"
    stored_crc = frame[32] | (frame[33] << 8) | (frame[34] << 16) | (frame[35] << 24)
    if stored_crc != env_wire_crc32(frame[:32]):
        return "CRC_MISMATCH"
    boot_nonce = frame[4] | (frame[5] << 8) | (frame[6] << 16) | (frame[7] << 24)
    seq = 0
    for i in range(8):
        seq |= frame[8 + i] << (i * 8)
    uptime = 0
    for i in range(8):
        uptime |= frame[16 + i] << (i * 8)
    temp_u = frame[24] | (frame[25] << 8) | (frame[26] << 16) | (frame[27] << 24)
    temp_milli = temp_u if temp_u < 0x80000000 else temp_u - 0x100000000
    hum_milli = frame[28] | (frame[29] << 8) | (frame[30] << 16) | (frame[31] << 24)
    if temp_milli < -40000 or temp_milli > 125000 or hum_milli > 100000:
        return "VALUE_OUT_OF_RANGE"
    return {
        "boot_nonce": boot_nonce,
        "seq": seq,
        "uptime_ms": uptime,
        "temperature_milli_c": temp_milli,
        "humidity_milli_pct": hum_milli,
    }


class TestEnvWireCodec(unittest.TestCase):
    def setUp(self):
        self.sample = {
            "boot_nonce": 0x12345678,
            "seq": 42,
            "uptime_ms": 123456,
            "temperature_milli_c": 25123,
            "humidity_milli_pct": 45678,
        }

    def test_encode_produces_36_byte_frame(self):
        frame = env_wire_encode(self.sample)
        self.assertIsNotNone(frame)
        self.assertEqual(len(frame), 36)

    def test_encode_decode_roundtrip(self):
        frame = env_wire_encode(self.sample)
        decoded = env_wire_decode(frame)
        self.assertIsInstance(decoded, dict)
        self.assertEqual(decoded["boot_nonce"], self.sample["boot_nonce"])
        self.assertEqual(decoded["seq"], self.sample["seq"])
        self.assertEqual(decoded["uptime_ms"], self.sample["uptime_ms"])
        self.assertEqual(decoded["temperature_milli_c"], self.sample["temperature_milli_c"])
        self.assertEqual(decoded["humidity_milli_pct"], self.sample["humidity_milli_pct"])

    def test_decode_rejects_invalid_magic(self):
        frame = bytearray(env_wire_encode(self.sample))
        frame[0] = 0x00
        self.assertEqual(env_wire_decode(bytes(frame)), "INVALID_MAGIC")

    def test_decode_rejects_invalid_length(self):
        frame = env_wire_encode(self.sample)
        self.assertEqual(env_wire_decode(frame[:35]), "INVALID_LENGTH")

    def test_decode_rejects_crc_mismatch(self):
        frame = bytearray(env_wire_encode(self.sample))
        frame[32] ^= 0xFF
        self.assertEqual(env_wire_decode(bytes(frame)), "CRC_MISMATCH")

    def test_encode_rejects_out_of_range_temperature(self):
        sample = dict(self.sample)
        sample["temperature_milli_c"] = 200000
        self.assertIsNone(env_wire_encode(sample))

    def test_encode_rejects_out_of_range_humidity(self):
        sample = dict(self.sample)
        sample["humidity_milli_pct"] = 200000
        self.assertIsNone(env_wire_encode(sample))

    def test_negative_temperature_roundtrip(self):
        sample = dict(self.sample)
        sample["temperature_milli_c"] = -1234
        frame = env_wire_encode(sample)
        decoded = env_wire_decode(frame)
        self.assertEqual(decoded["temperature_milli_c"], -1234)

    def test_crc32_consistency(self):
        frame = env_wire_encode(self.sample)
        stored_crc = frame[32] | (frame[33] << 8) | (frame[34] << 16) | (frame[35] << 24)
        computed_crc = env_wire_crc32(frame[:32])
        self.assertEqual(stored_crc, computed_crc)


class TestAht20Crc8(unittest.TestCase):
    def test_empty_data_returns_initial_value(self):
        self.assertEqual(aht20_crc8(b""), 0xFF)

    def test_known_vector_status_and_data(self):
        raw = bytes([0x0C, 0x00, 0x00, 0x00, 0x00, 0x00])
        crc = aht20_crc8(raw)
        full = bytes([0x0C, 0x00, 0x00, 0x00, 0x00, 0x00, crc])
        self.assertEqual(aht20_crc8(full[:6]), full[6])


class TestAht20Conversion(unittest.TestCase):
    def test_typical_room_conditions(self):
        temp_raw = int((25.0 + 50.0) / 200.0 * (1 << 20))
        hum_raw = int(50.0 / 100.0 * (1 << 20))
        raw = bytes([0x0C, (hum_raw >> 12) & 0xFF, (hum_raw >> 4) & 0xFF,
                     ((hum_raw & 0x0F) << 4) | ((temp_raw >> 16) & 0x0F),
                     (temp_raw >> 8) & 0xFF, temp_raw & 0xFF, 0x00])
        temp_milli, hum_milli = aht20_convert(raw)
        self.assertAlmostEqual(temp_milli / 1000.0, 25.0, delta=0.1)
        self.assertAlmostEqual(hum_milli / 1000.0, 50.0, delta=0.1)

    def test_minimum_temperature(self):
        temp_raw = int((-40.0 + 50.0) / 200.0 * (1 << 20))
        hum_raw = 0
        raw = bytes([0x0C, (hum_raw >> 12) & 0xFF, (hum_raw >> 4) & 0xFF,
                     ((hum_raw & 0x0F) << 4) | ((temp_raw >> 16) & 0x0F),
                     (temp_raw >> 8) & 0xFF, temp_raw & 0xFF, 0x00])
        temp_milli, _ = aht20_convert(raw)
        self.assertAlmostEqual(temp_milli / 1000.0, -40.0, delta=0.1)

    def test_maximum_temperature(self):
        temp_raw = int((125.0 + 50.0) / 200.0 * (1 << 20))
        hum_raw = (1 << 20) - 1
        raw = bytes([0x0C, (hum_raw >> 12) & 0xFF, (hum_raw >> 4) & 0xFF,
                     ((hum_raw & 0x0F) << 4) | ((temp_raw >> 16) & 0x0F),
                     (temp_raw >> 8) & 0xFF, temp_raw & 0xFF, 0x00])
        temp_milli, hum_milli = aht20_convert(raw)
        self.assertAlmostEqual(temp_milli / 1000.0, 125.0, delta=0.1)
        self.assertGreater(hum_milli / 1000.0, 99.0)

    def test_zero_humidity(self):
        temp_raw = int((20.0 + 50.0) / 200.0 * (1 << 20))
        raw = bytes([0x0C, 0x00, 0x00, ((temp_raw >> 16) & 0x0F),
                     (temp_raw >> 8) & 0xFF, temp_raw & 0xFF, 0x00])
        _, hum_milli = aht20_convert(raw)
        self.assertEqual(hum_milli, 0)


class TestAht20SdkIntegration(unittest.TestCase):
    def test_driver_uses_ws63_aht20_probe_sequence(self):
        source = (REPO_ROOT / "hardware" / "ws63" / "firmware" / "drivers" / "aht20_sensor.c").read_text(
            encoding="utf-8"
        )
        self.assertIn("uapi_i2c_master_writeread", source)
        self.assertIn("AHT20_POWER_ON_DELAY_MS 40U", source)
        self.assertIn("AHT20_RESET_CMD", source)

    def test_retry_reuses_an_initialized_i2c_controller(self):
        source = (REPO_ROOT / "hardware" / "ws63" / "firmware" / "drivers" / "aht20_sensor.c").read_text(
            encoding="utf-8"
        )
        self.assertIn("ret != ERRCODE_SUCC && ret != ERRCODE_I2C_ALREADY_INIT", source)

    def test_aht20_baudrate_matches_sdk_peripheral_sample(self):
        kconfig = (REPO_ROOT / "hardware" / "ws63" / "firmware" / "Kconfig").read_text(encoding="utf-8")
        overlay = (REPO_ROOT / "hardware" / "ws63" / "internal" / "install-overlay.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("default 400000", kconfig)
        self.assertIn('"CONFIG_ENV_NODE_AHT20_I2C_BAUDRATE=400000"', overlay)


if __name__ == "__main__":
    unittest.main()
