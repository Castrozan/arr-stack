import subprocess

import download_chain_control
import supervisor_core
from chain_tick_test_support import CONFIGURATION, HOLD_UNIT, RECONCILERS, patch_tick
from missing_search import schedule
from readmeabook_client import (
    NO_AUDIOBOOK_DEMAND,
    UNREADABLE_AUDIOBOOK_DEMAND,
    AudiobookDemand,
)


def test_new_audiobook_request_wakes_the_chain_reconciles_and_searches(monkeypatch):
    events = patch_tick(monkeypatch, set(), AudiobookDemand(0, 1))
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == [
        ("start", ["unarr", "prowlarr"]),
        ("hold", "/state"),
        ("front-ends", HOLD_UNIT, True, True),
        ("reconcile", RECONCILERS),
        ("audiobook-search", None),
    ]


def test_running_audiobook_download_holds_the_chain_without_restarting(monkeypatch):
    events = patch_tick(monkeypatch, {"unarr", "prowlarr"}, AudiobookDemand(1, 0))
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == [("hold", "/state")]


def test_unreadable_audiobook_demand_defers_the_idle_stop(monkeypatch):
    events = patch_tick(monkeypatch, {"unarr"}, UNREADABLE_AUDIOBOOK_DEMAND)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == []


def test_scheduled_sweep_wake_reconciles_without_an_audiobook_search(monkeypatch):
    events = patch_tick(monkeypatch, set(), NO_AUDIOBOOK_DEMAND)
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: None)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1000.0, False)
    assert events == [
        ("start", ["unarr", "prowlarr"]),
        ("front-ends", HOLD_UNIT, True, True),
        ("reconcile", RECONCILERS),
    ]


def test_idle_chain_without_demand_stays_down(monkeypatch):
    events = patch_tick(monkeypatch, set(), NO_AUDIOBOOK_DEMAND)
    monkeypatch.setattr(schedule, "read_last_active_epoch", lambda path: 1000.0)
    supervisor_core.run_supervisor_tick(CONFIGURATION, 1001.0, False)
    assert events == []


def test_chain_start_waits_for_health_and_reconcilers_never_block(monkeypatch):
    commands = []

    def run(command, check):
        assert check is False
        commands.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(download_chain_control.subprocess, "run", run)
    download_chain_control.start_on_demand_services(["compose"], ["unarr"], False)
    download_chain_control.start_chain_reconcilers(RECONCILERS, False)
    download_chain_control.start_chain_reconcilers([], False)
    assert commands == [
        ["compose", "up", "--detach", "--wait", "--wait-timeout", "300", "unarr"],
        ["systemctl", "start", "--no-block", *RECONCILERS],
    ]


def test_each_tick_holds_front_ends_only_while_the_chain_runs(monkeypatch):
    events = []
    monkeypatch.setattr(
        supervisor_core,
        "hold_download_chain_front_ends",
        lambda unit, running, wait, dry_run: events.append((unit, running, wait)),
    )
    for running_services in ({"unarr", "prowlarr"}, set()):
        monkeypatch.setattr(
            supervisor_core,
            "running_on_demand_services",
            lambda base, services, running=running_services: running,
        )
        supervisor_core.sync_download_chain_front_end_hold(CONFIGURATION, False)
    supervisor_core.sync_download_chain_front_end_hold(
        {**CONFIGURATION, "download_chain_hold_unit": ""}, False
    )
    assert events == [(HOLD_UNIT, True, False), (HOLD_UNIT, False, False)]


def test_front_end_hold_starts_blocking_and_stops_without_blocking(monkeypatch):
    commands = []

    def run(command, check):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(download_chain_control.subprocess, "run", run)
    download_chain_control.hold_download_chain_front_ends(HOLD_UNIT, True, True, False)
    download_chain_control.hold_download_chain_front_ends(
        HOLD_UNIT, False, False, False
    )
    download_chain_control.hold_download_chain_front_ends("", True, True, False)
    assert commands == [
        ["systemctl", "start", HOLD_UNIT],
        ["systemctl", "stop", "--no-block", HOLD_UNIT],
    ]
