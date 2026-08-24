from iot_gateway.sle_attribution import SleFrameAcceptor, SleFrameError


def _frame(device_id, boot_id, seq):
    return {"device_id": device_id, "boot_id": boot_id, "seq": seq}


def test_ordered_frames_accepted():
    acc = SleFrameAcceptor()
    assert acc.ingest(_frame("env_node_01", "b1", 1)).accepted is True
    assert acc.ingest(_frame("env_node_01", "b1", 2)).accepted is True
    assert acc.ingest(_frame("env_node_01", "b1", 3)).accepted is True


def test_duplicate_seq_rejected():
    acc = SleFrameAcceptor()
    acc.ingest(_frame("env_node_01", "b1", 5))
    outcome = acc.ingest(_frame("env_node_01", "b1", 5))
    assert outcome.accepted is False
    assert outcome.reason == "duplicate_or_out_of_order"


def test_out_of_order_rejected():
    acc = SleFrameAcceptor()
    acc.ingest(_frame("env_node_01", "b1", 10))
    outcome = acc.ingest(_frame("env_node_01", "b1", 7))
    assert outcome.accepted is False
    assert outcome.reason == "duplicate_or_out_of_order"


def test_new_boot_retires_old():
    acc = SleFrameAcceptor()
    acc.ingest(_frame("env_node_01", "b1", 1))
    assert acc.ingest(_frame("env_node_01", "b2", 1)).accepted is True
    outcome = acc.ingest(_frame("env_node_01", "b1", 2))
    assert outcome.accepted is False
    assert outcome.reason == "retired_boot"


def test_multi_t_node_isolation():
    acc = SleFrameAcceptor()
    assert acc.ingest(_frame("env_node_01", "b1", 1)).accepted is True
    assert acc.ingest(_frame("env_node_02", "b1", 1)).accepted is True
    assert acc.is_linked("env_node_01") is True
    assert acc.is_linked("env_node_02") is True


def test_missing_attribution_raises():
    acc = SleFrameAcceptor()
    try:
        acc.ingest({"boot_id": "b1", "seq": 1})
        assert False, "expected SleFrameError"
    except SleFrameError:
        pass
