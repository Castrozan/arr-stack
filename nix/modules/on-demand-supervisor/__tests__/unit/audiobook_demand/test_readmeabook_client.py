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


def test_active_requests_and_young_awaiting_searches_count_as_demand(
    tmp_path, monkeypatch
):
    calls = []
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            ("GET", "/api/requests?status=active&take=1"): (
                200,
                {"requests": [], "counts": {"active": 2}},
            ),
            ("GET", "/api/requests?status=awaiting_search&take=100"): (
                200,
                {
                    "requests": [
                        {"createdAt": iso_timestamp(NOW_EPOCH - RECENT_WINDOW_SECONDS)},
                        {
                            "createdAt": iso_timestamp(
                                NOW_EPOCH - RECENT_WINDOW_SECONDS - 1
                            )
                        },
                    ]
                },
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


def test_only_stale_awaiting_searches_do_not_want_the_chain(tmp_path, monkeypatch):
    route_requests(
        monkeypatch,
        {
            **LOGIN,
            ("GET", "/api/requests?status=active&take=1"): (
                200,
                {"requests": [], "counts": {"active": 0}},
            ),
            ("GET", "/api/requests?status=awaiting_search&take=100"): (
                200,
                {"requests": [{"createdAt": iso_timestamp(NOW_EPOCH - 86400 * 20)}]},
            ),
        },
        [],
    )
    demand = readmeabook_client.read_audiobook_demand(
        readmeabook_endpoint(tmp_path), NOW_EPOCH, RECENT_WINDOW_SECONDS
    )
    assert not demand.wants_chain


def test_unreachable_or_rejecting_readmeabook_counts_no_demand(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise URLError(ConnectionRefusedError())

    monkeypatch.setattr(readmeabook_client, "http_request", refuse)
    endpoint = readmeabook_endpoint(tmp_path)
    assert (
        readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1)
        == readmeabook_client.NO_AUDIOBOOK_DEMAND
    )
    route_requests(
        monkeypatch, {("POST", "/api/auth/local/login"): (401, {"error": "no"})}, []
    )
    assert (
        readmeabook_client.read_audiobook_demand(endpoint, NOW_EPOCH, 1)
        == readmeabook_client.NO_AUDIOBOOK_DEMAND
    )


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
