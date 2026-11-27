from pathlib import Path

import pytest


@pytest.fixture
def fresh_discovery_protocol(monkeypatch):
    from src.source_spike import fresh_integrated_discovery as fresh

    path = Path(__file__).parents[1] / 'fixtures' / 'fresh-discovery-test-protocol.md'
    monkeypatch.setattr(fresh, 'PROTOCOL', path)
