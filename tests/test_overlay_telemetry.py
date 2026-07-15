import os

from backend.overlay import OverlayTelemetry


def test_snapshot_declares_process_scope_and_identity() -> None:
    snapshot = OverlayTelemetry(enabled=True).snapshot()
    assert snapshot["scope"] == "process"
    assert snapshot["process_id"] == os.getpid()
    assert isinstance(snapshot["process_id"], int)
    assert snapshot["process_id"] > 0
