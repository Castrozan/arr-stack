import sys
import urllib.error
from pathlib import Path

import pytest

SUPERVISOR_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "on_demand_supervisor"
)
sys.path.insert(0, str(SUPERVISOR_PACKAGE_DIRECTORY_PATH))

import jellyseerr_client
import supervisor_core

CONFIGURATION = {
    "jellyseerr_url": "http://jellyseerr",
    "jellyseerr_api_key": "key",
    "recent_pending_window_seconds": 1,
}


def fail_with(error):
    def http_request(*args, **kwargs):
        raise error

    return http_request


def refuse(monkeypatch):
    monkeypatch.setattr(
        jellyseerr_client,
        "http_request",
        fail_with(urllib.error.URLError(ConnectionRefusedError())),
    )


def test_sleeping_jellyseerr_has_no_new_requests_while_the_chain_is_down(
    monkeypatch,
):
    refuse(monkeypatch)
    assert supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, False) == (
        [],
        [],
    )


def test_refusing_jellyseerr_fails_the_tick_while_the_chain_runs(monkeypatch):
    refuse(monkeypatch)
    with pytest.raises(jellyseerr_client.JellyseerrAsleep):
        supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, True)


def test_other_jellyseerr_network_failures_still_fail_the_tick(monkeypatch):
    monkeypatch.setattr(
        jellyseerr_client,
        "http_request",
        fail_with(urllib.error.URLError(TimeoutError())),
    )
    with pytest.raises(urllib.error.URLError):
        supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, False)
