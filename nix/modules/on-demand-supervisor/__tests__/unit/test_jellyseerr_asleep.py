import sys
import urllib.error
from pathlib import Path

import pytest

SUPERVISOR_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "on_demand_supervisor"
)
sys.path.insert(0, str(SUPERVISOR_PACKAGE_DIRECTORY_PATH))

import jellyseerr_client


def fail_with(error):
    def http_request(*args, **kwargs):
        raise error

    return http_request


def test_refused_jellyseerr_is_asleep_with_no_actionable_requests(monkeypatch):
    monkeypatch.setattr(
        jellyseerr_client,
        "http_request",
        fail_with(urllib.error.URLError(ConnectionRefusedError())),
    )
    assert jellyseerr_client.actionable_requests("http://jellyseerr", "key", 0, 1) == (
        [],
        [],
    )


def test_other_jellyseerr_network_failures_still_fail_the_tick(monkeypatch):
    monkeypatch.setattr(
        jellyseerr_client,
        "http_request",
        fail_with(urllib.error.URLError(TimeoutError())),
    )
    with pytest.raises(urllib.error.URLError):
        jellyseerr_client.actionable_requests("http://jellyseerr", "key", 0, 1)
