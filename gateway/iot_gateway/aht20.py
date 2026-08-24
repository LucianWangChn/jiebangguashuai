from __future__ import annotations

from dataclasses import dataclass


AHT20_ADDRESS = 0x38
AHT20_INIT_CMD = 0xBE
AHT20_MEASURE_CMD = 0xAC
AHT20_MEASURE_ARG0 = 0x33
AHT20_MEASURE_ARG1 = 0x00
AHT20_MEASURE_WAIT_MS = 80
AHT20_STATUS_BUSY_BIT = 0x80
AHT20_STATUS_CALIBRATED_BIT = 0x08
TWENTY_BITS = 1 << 20


@dataclass(frozen=True)
class Aht20Reading:
    temperature_c: float
    humidity_pct: float
    raw_humidity: int
    raw_temperature: int
    calibrated: bool


def humidity_from_raw(raw_humidity: int) -> float:
    """humidity_pct = (raw / 2^20) * 100."""
    return (raw_humidity / TWENTY_BITS) * 100.0


def temperature_from_raw(raw_temperature: int) -> float:
    """temperature_c = (raw / 2^20) * 200 - 50."""
    return (raw_temperature / TWENTY_BITS) * 200.0 - 50.0


def parse_measurement(data: bytes) -> Aht20Reading:
    """Parse the 7-byte AHT20 measurement response.

    Byte 0: status (bit 7 busy, bit 3 calibrated)
    Bytes 1-3: 20-bit raw humidity (big-endian, top nibble of byte 3 shared)
    Bytes 3-6: 20-bit raw temperature (big-endian, low nibble of byte 3 shared)
    """
    if len(data) != 7:
        raise ValueError(f"AHT20 measurement must be 7 bytes, got {len(data)}")
    status = data[0]
    raw_humidity = ((data[1] << 16) | (data[2] << 8) | data[3]) >> 4
    raw_temperature = (((data[3] & 0x0F) << 16) | (data[4] << 8) | data[5])
    return Aht20Reading(
        temperature_c=temperature_from_raw(raw_temperature),
        humidity_pct=humidity_from_raw(raw_humidity),
        raw_humidity=raw_humidity,
        raw_temperature=raw_temperature,
        calibrated=bool(status & AHT20_STATUS_CALIBRATED_BIT),
    )


def to_fixed_point(value: float, scale: int = 100) -> int:
    """Encode a float as integer fixed-point for WS63 printf-free transport."""
    return int(round(value * scale))
