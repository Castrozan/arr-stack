import subprocess

import download_chain_control
import supervisor_core
from missing_search import schedule
from readmeabook_client import (
    NO_AUDIOBOOK_DEMAND,
    UNREADABLE_AUDIOBOOK_DEMAND,
    AudiobookDemand,
)

HOLD_UNIT = "arr-stack-download-chain-front-ends.target"
RECONCILERS = ["arr-config-provisioner.service", "arr-audiobook-provisioner.service"]
CONFIGURATION = {
    "base_command": ["compose"],
    "on_demand_services": ["unarr", "prowlarr"],
    "state_file_path": "/state",
    "jellyseerr_url": "http://jellyseerr",
    "jellyseerr_api_key": "key",
    "radarr_url": "http://radarr",
    "sonarr_url": "http://sonarr",
    "radarr_config_file": "/radarr.xml",
    "sonarr_config_file": "/sonarr.xml",
    "recent_pending_window_seconds": 21600,
    "idle_grace_seconds": 1200,
    "missing_search_state_file": "/missing-sweep-epoch",
    "missing_search_interval_seconds": 21600,
    "missing_search_wake_state_file": "/missing-sweep-wake-epoch",
    "keep_chain_always_on": False,
    "disk_guard": None,
    "readmeabook": {"url": "http://readmeabook"},
    "chain_start_reconciler_units": RECONCILERS,
    "download_chain_hold_unit": HOLD_UNIT,
}


def patch_tick(monkeypatch, running_services, audiobook_demand):
    events = []
    monkeypatch.setattr(
        supervisor_core, "enforce_data_mount_guard", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        supervisor_core, "actionable_requests", lambda *args, **kwargs: ([], [])
    )
    monkeypatch.setattr(
        supervisor_core,
        "running_on_demand_services",
        lambda base, services: running_services,
    )
    monkeypatch.setattr(
        supervisor_core, "read_audiobook_demand", lambda *args: audiobook_demand
    )
    monkeypatch.setattr(
        supervisor_core,
        "write_last_active_epoch",
        lambda path, now: events.append(("hold", path)),
    )
    monkeypatch.setattr(schedule, "write_last_active_epoch", lambda path, now: None)
    for module in (supervisor_core, schedule):
        monkeypatch.setattr(
            module,
            "start_on_demand_services",
            lambda base, services, dry_run: events.append(("start", services)),
        )
    monkeypatch.setattr(
        supervisor_core,
        "start_chain_reconcilers",
        lambda units, dry_run: events.append(("reconcile", units)),
    )
    monkeypatch.setattr(
        supervisor_core,
        "hold_download_chain_front_ends",
        lambda unit, running, wait, dry_run: events.append(
            ("front-ends", unit, running, wait)
        ),
    )
    monkeypatch.setattr(
        supervisor_core,
        "trigger_missing_audiobook_search",
        lambda readmeabook, dry_run: events.append(("audiobook-search", None)),
    )
    monkeypatch.setattr(
        supervisor_core,
        "stop_chain_when_idle_past_grace",
        lambda *args: events.append(("idle-check", None)),
    )
    monkeypatch.setattr(
        supervisor_core, "maybe_run_missing_search_sweep", lambda *args: None
    )
    monkeypatch.setattr(supervisor_core, "maybe_alert_blocked_imports", lambda *a: None)
    monkeypatch.setattr(
        supervisor_core, "read_arr_api_key_from_config_xml", lambda path: "key"
    )
    return events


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
