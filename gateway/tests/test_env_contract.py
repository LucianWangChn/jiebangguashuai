from pathlib import Path

import pytest

from iot_gateway.env_contract import EnvContractCodec, EnvContractError


SCHEMA_PATH = Path(__file__).resolve().parents[2] / "book" / "contracts" / "env-sensing-contract.schema.json"


@pytest.fixture(scope="module")
def codec():
    return EnvContractCodec(SCHEMA_PATH)


def _state(temp=24.6, hum=55.2):
    return {
        "schema_version": "0.2-env-draft1",
        "type": "state",
        "device_id": "env_node_01",
        "boot_id": "boot-1",
        "seq": 1,
        "uptime_ms": 0,
        "sensors": {"temperature": temp, "humidity": hum},
    }


def test_valid_state_accepted(codec):
    validated = codec.validate_state(_state())
    assert validated["sensors"]["temperature"] == 24.6


def test_wrong_schema_version_rejected(codec):
    payload = _state()
    payload["schema_version"] = "0.1-rc1"
    with pytest.raises(EnvContractError):
        codec.validate_state(payload)


def test_temperature_out_of_range_rejected(codec):
    with pytest.raises(EnvContractError):
        codec.validate_state(_state(temp=200))


def test_humidity_out_of_range_rejected(codec):
    with pytest.raises(EnvContractError):
        codec.validate_state(_state(hum=150))


def test_valid_event_accepted(codec):
    event = {
        "schema_version": "0.2-env-draft1",
        "type": "event",
        "device_id": "env_node_01",
        "boot_id": "boot-1",
        "seq": 2,
        "uptime_ms": 1,
        "name": "temperature_changed",
        "data": {"from": 24.0, "to": 24.6},
    }
    validated = codec.validate_event(event)
    assert validated["name"] == "temperature_changed"


def test_unknown_field_rejected(codec):
    payload = _state()
    payload["sensors"]["motion_detected"] = True
    with pytest.raises(EnvContractError):
        codec.validate_state(payload)
