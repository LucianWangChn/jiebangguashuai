from iot_gateway.device_registry import DeviceStateRegistry


def _state(device_id, boot_id, seq, temp=24, hum=55):
    return {
        "schema_version": "0.2-env-draft1",
        "type": "state",
        "device_id": device_id,
        "boot_id": boot_id,
        "seq": seq,
        "uptime_ms": 0,
        "sensors": {"temperature": temp, "humidity": hum},
    }


def test_unknown_device_snapshot_none():
    reg = DeviceStateRegistry()
    assert reg.snapshot("env_node_01") is None


def test_ingest_and_snapshot_per_device():
    reg = DeviceStateRegistry()
    reg.ingest("env_node_01", _state("env_node_01", "b1", 1, temp=24, hum=55))
    snap = reg.snapshot("env_node_01")
    assert snap is not None
    assert snap["device"]["sensors"]["temperature"] == 24
    assert snap["gateway"]["availability"] == "ONLINE"


def test_state_isolation_between_devices():
    reg = DeviceStateRegistry()
    reg.ingest("env_node_01", _state("env_node_01", "b1", 1, temp=24, hum=55))
    reg.ingest("room_node_01", _state("room_node_01", "b1", 1, temp=99, hum=99))
    env = reg.snapshot("env_node_01")
    room = reg.snapshot("room_node_01")
    assert env["device"]["sensors"]["temperature"] == 24
    assert room["device"]["sensors"]["temperature"] == 99


def test_known_devices_lists_registered():
    reg = DeviceStateRegistry()
    reg.ingest("env_node_01", _state("env_node_01", "b1", 1))
    reg.ingest("room_node_01", _state("room_node_01", "b1", 1))
    assert reg.known_devices() == ["env_node_01", "room_node_01"]
