import json
from datetime import datetime, timezone
from urllib.error import URLError

import readmeabook_client

NOW_EPOCH = 1_800_000_000.0
RECENT_WINDOW_SECONDS = 21600


def readmeabook_endpoint(tmp_path):
    password_file = tmp_path / "readmeabook-password"
    password_file.write_text("secret\n")
    return {
        "url": "http://readmeabook",
        "username": "owner",
        "password_file": str(password_file),
    }


def iso_timestamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def route_requests(monkeypatch, responses, calls):
    def http_request(method, url, headers, body=None):
        path = url.removeprefix("http://readmeabook")
        calls.append((method, path, headers, body))
        status_code, payload = responses[(method, path)]
        return status_code, json.dumps(payload)

    monkeypatch.setattr(readmeabook_client, "http_request", http_request)


LOGIN = {("POST", "/api/auth/local/login"): (200, {"accessToken": "jwt"})}


def request_listing(**requests_by_status):
    return {
        ("GET", f"/api/requests?status={status}&take=100"): (
            200,
            {"requests": requests},
        )
        for status, requests in requests_by_status.items()
    }


def test_recently_updated_active_and_young_awaiting_requests_count_as_demand(
    tmp_path, monkeypatch
):
    calls = []
    inside_window = iso_timestamp(NOW_EPOCH - RECENT_WINDOW_SECONDS)
    outside_window = iso_timestamp(NOW_EPOCH - RECENT_WINDOW_SECONDS - 1)
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            **request_listing(
                active=[
                    {"updatedAt": inside_window},
                    {"updatedAt": inside_window},
                    {"updatedAt": outside_window},
                ],
                awaiting_search=[
                    {"createdAt": inside_window},
                    {"createdAt": outside_window},
                ],
            ),
        },
        calls,
    )
    demand = readmeabook_client.read_audiobook_demand(
        readmeabook_endpoint(tmp_path), NOW_EPOCH, RECENT_WINDOW_SECONDS
    )
    assert demand == readmeabook_client.AudiobookDemand(2, 1)
    assert demand.wants_chain
    assert json.loads(calls[0][3]) == {"username": "owner", "password": "secret"}
    assert calls[1][2] == {"Authorization": "Bearer jwt"}


def test_stalled_and_stale_requests_do_not_want_the_chain(tmp_path, monkeypatch):
    long_ago = iso_timestamp(NOW_EPOCH - 86400 * 20)
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            **request_listing(
                active=[{"updatedAt": long_ago}],
                awaiting_search=[{"createdAt": long_ago}],
            ),
        },
        [],
    )
    demand = readmeabook_client.read_audiobook_demand(
        readmeabook_endpoint(tmp_path), NOW_EPOCH, RECENT_WINDOW_SECONDS
    )
    assert demand == readmeabook_client.NO_AUDIOBOOK_DEMAND


def test_sleeping_readmeabook_has_no_demand_and_is_not_searched(tmp_path, monkeypatch):
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise URLError(ConnectionRefusedError())

    endpoint = readmeabook_endpoint(tmp_path)
    monkeypatch.setattr(readmeabook_client, "http_request", refuse)
    demand = readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1)
    assert demand == readmeabook_client.ASLEEP_AUDIOBOOK_DEMAND
    assert demand.readable and not demand.wants_chain
    readmeabook_client.trigger_missing_audiobook_search(endpoint, False)
    assert len(calls) == 2


def test_unreachable_rejecting_or_malformed_readmeabook_reads_as_unreadable(
    tmp_path, monkeypatch
):
    def time_out(*args, **kwargs):
        raise URLError(TimeoutError())

    endpoint = readmeabook_endpoint(tmp_path)
    monkeypatch.setattr(readmeabook_client, "http_request", time_out)
    outcomes = [readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1)]
    route_requests(
        monkeypatch, {("POST", "/api/auth/local/login"): (401, {"error": "no"})}, []
    )
    outcomes.append(readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1))
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            **request_listing(active=[{"updatedAt": None}], awaiting_search=[]),
        },
        [],
    )
    outcomes.append(readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1))
    assert outcomes == [readmeabook_client.UNREADABLE_AUDIOBOOK_DEMAND] * 3
    assert not any(outcome.wants_chain for outcome in outcomes)


def test_unconfigured_readmeabook_is_never_queried(monkeypatch):
    def must_not_call(*args, **kwargs):
        raise AssertionError("an unconfigured readmeabook must not be queried")

    monkeypatch.setattr(readmeabook_client, "http_request", must_not_call)
    assert (
        readmeabook_client.read_audiobook_demand(None, NOW_EPOCH, 1)
        == readmeabook_client.NO_AUDIOBOOK_DEMAND
    )
    readmeabook_client.trigger_missing_audiobook_search(None, False)


def test_missing_search_trigger_runs_the_retry_missing_torrents_job(
    tmp_path, monkeypatch
):
    calls = []
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            ("GET", "/api/admin/jobs"): (
                200,
                {
                    "jobs": [
                        {"id": "scan", "type": "plex_library_scan"},
                        {"id": "retry", "type": "retry_missing_torrents"},
                    ]
                },
            ),
            ("POST", "/api/admin/jobs/retry/trigger"): (200, {"success": True}),
        },
        calls,
    )
    readmeabook_client.trigger_missing_audiobook_search(
        readmeabook_endpoint(tmp_path), False
    )
    assert calls[-1][:2] == ("POST", "/api/admin/jobs/retry/trigger")
