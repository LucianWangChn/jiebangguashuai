from iot_gateway.aht20 import (
    AHT20_ADDRESS,
    humidity_from_raw,
    parse_measurement,
    temperature_from_raw,
    to_fixed_point,
)


def test_humidity_from_raw():
    assert humidity_from_raw(0) == 0.0
    assert humidity_from_raw(1 << 20) == 100.0
    assert abs(humidity_from_raw(1 << 19) - 50.0) < 1e-9


def test_temperature_from_raw():
    assert temperature_from_raw(0) == -50.0
    assert temperature_from_raw(1 << 20) == 150.0
    assert abs(temperature_from_raw(1 << 19) - 50.0) < 1e-9


def test_parse_measurement_round_trip():
    raw_humidity = 0x55555
    raw_temperature = 0x66666
    data = bytes(
        [
            0x08,
            (raw_humidity >> 12) & 0xFF,
            (raw_humidity >> 4) & 0xFF,
            ((raw_humidity & 0x0F) << 4) | ((raw_temperature >> 16) & 0x0F),
            (raw_temperature >> 8) & 0xFF,
            raw_temperature & 0xFF,
            0x00,
        ]
    )
    reading = parse_measurement(data)
    assert reading.calibrated is True
    assert reading.raw_humidity == raw_humidity
    assert reading.raw_temperature == raw_temperature
    assert abs(reading.humidity_pct - humidity_from_raw(raw_humidity)) < 1e-9
    assert abs(reading.temperature_c - temperature_from_raw(raw_temperature)) < 1e-9


def test_address_and_commands_match_reference():
    assert AHT20_ADDRESS == 0x38
    assert to_fixed_point(24.6) == 2460
