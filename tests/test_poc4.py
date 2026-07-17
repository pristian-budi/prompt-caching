import pytest
from pocs.poc4_semantic import run_threshold_sweep

def test_gated_by_default(monkeypatch):
    monkeypatch.delenv("POC4_UNLOCKED", raising=False)
    with pytest.raises(RuntimeError, match="gated"):
        run_threshold_sweep(conn=None, texts=[], thresholds=[0.9])
