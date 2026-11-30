import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

SUPERVISOR_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "on_demand_supervisor"
)
sys.path.insert(0, str(SUPERVISOR_PACKAGE_DIRECTORY_PATH))

import front_end_state
import jellyseerr_client
import supervisor_core

JELLYSEERR_UNIT = "arr-stack-on-demand-jellyseerr.service"
CONFIGURATION = {
    "jellyseerr_url": "http://jellyseerr",
    "jellyseerr_api_key": "key",
    "jellyseerr_unit": JELLYSEERR_UNIT,
    "recent_pending_window_seconds": 1,
}


def set_asleep(monkeypatch, asleep):
    monkeypatch.setattr(supervisor_core, "front_end_asleep", lambda unit: asleep)


def must_not_query(*args, **kwargs):
    raise AssertionError("a sleeping jellyseerr must not be queried")


def test_sleeping_jellyseerr_has_no_new_requests_while_the_chain_is_down(
    monkeypatch,
):
    set_asleep(monkeypatch, True)
    monkeypatch.setattr(jellyseerr_client, "http_request", must_not_query)
    assert supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, False) == (
        [],
        [],
    )


def test_sleeping_jellyseerr_fails_the_tick_while_the_chain_runs(monkeypatch):
    set_asleep(monkeypatch, True)
    with pytest.raises(front_end_state.FrontEndAsleep):
        supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, True)


def test_awake_jellyseerr_network_failures_still_fail_the_tick(monkeypatch):
    set_asleep(monkeypatch, False)

    def time_out(*args, **kwargs):
        raise urllib.error.URLError(TimeoutError())

    monkeypatch.setattr(jellyseerr_client, "http_request", time_out)
    with pytest.raises(urllib.error.URLError):
        supervisor_core.read_jellyseerr_demand(CONFIGURATION, 0, False)


def test_front_end_sleeps_exactly_when_its_unit_is_not_active(monkeypatch):
    commands = []

    def systemctl(command):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0 if "up" in command[-1] else 3)

    monkeypatch.setattr(front_end_state.subprocess, "run", systemctl)
    assert not front_end_state.front_end_asleep("")
    assert not front_end_state.front_end_asleep("up.service")
    assert front_end_state.front_end_asleep("down.service")
    assert commands == [
        ["systemctl", "is-active", "--quiet", "up.service"],
        ["systemctl", "is-active", "--quiet", "down.service"],
    ]
