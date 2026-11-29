import json
import sys
import urllib.error
from pathlib import Path

SUPERVISOR_PACKAGE_DIRECTORY_PATH = (
    Path(__file__).resolve().parents[2] / "scripts" / "on_demand_supervisor"
)
sys.path.insert(0, str(SUPERVISOR_PACKAGE_DIRECTORY_PATH))

import download_activity

ARR_ENDPOINTS = [("http://radarr", "radarr-key"), ("http://sonarr", "sonarr-key")]


NOW_EPOCH = 1_800_000_000.0
FRESH = "2027-01-15T07:00:00Z"
DAY_OLD = "2027-01-14T08:00:00Z"


def serve_records(monkeypatch, records):
    body = json.dumps({"totalRecords": len(records), "records": records})
    monkeypatch.setattr(
        download_activity,
        "http_request",
        lambda method, url, headers, timeout_seconds=15: (200, body),
    )


def downloading(added, timeleft=None):
    return {"trackedDownloadState": "downloading", "added": added, "timeleft": timeleft}


def test_queue_active_while_any_download_moves_is_fresh_or_imports(monkeypatch):
    for record in (
        downloading(DAY_OLD, timeleft="00:12:00"),
        downloading(FRESH),
        {"trackedDownloadState": "importPending", "added": DAY_OLD},
        {"trackedDownloadState": "importBlocked", "added": DAY_OLD},
        {"trackedDownloadState": "downloading"},
    ):
        serve_records(monkeypatch, [downloading(DAY_OLD), record])
        assert download_activity.arr_download_queue_active(ARR_ENDPOINTS, NOW_EPOCH)


def test_day_old_downloads_with_no_transfer_do_not_hold_the_chain(monkeypatch):
    serve_records(monkeypatch, [downloading(DAY_OLD), downloading(DAY_OLD)])
    assert not download_activity.arr_download_queue_active(ARR_ENDPOINTS, NOW_EPOCH)


def test_queue_idle_when_every_reached_endpoint_is_empty(monkeypatch):
    serve_records(monkeypatch, [])
    assert (
        download_activity.arr_download_queue_active(ARR_ENDPOINTS, NOW_EPOCH) is False
    )


def test_queue_assumed_active_when_no_endpoint_is_reachable(monkeypatch):
    def unreachable(method, url, headers, timeout_seconds=15):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(download_activity, "http_request", unreachable)
    assert download_activity.arr_download_queue_active(ARR_ENDPOINTS, NOW_EPOCH) is True
