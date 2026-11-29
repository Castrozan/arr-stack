import json
from http.client import HTTPException
from dataclasses import dataclass
from pathlib import Path

from http_client import connection_refused, http_request
from runtime_environment import log, parse_iso8601_to_epoch


class ReadMeABookUnavailable(Exception):
    pass


class ReadMeABookAsleep(ReadMeABookUnavailable):
    pass


@dataclass(frozen=True)
class AudiobookDemand:
    active_request_count: int
    recent_awaiting_search_count: int
    readable: bool = True
    asleep: bool = False

    @property
    def wants_chain(self):
        return self.active_request_count > 0 or self.recent_awaiting_search_count > 0


NO_AUDIOBOOK_DEMAND = AudiobookDemand(0, 0)
UNREADABLE_AUDIOBOOK_DEMAND = AudiobookDemand(0, 0, readable=False)
ASLEEP_AUDIOBOOK_DEMAND = AudiobookDemand(0, 0, asleep=True)
RETRY_MISSING_AUDIOBOOKS_JOB_TYPE = "retry_missing_torrents"
READMEABOOK_FAILURES = (
    ReadMeABookUnavailable,
    OSError,
    HTTPException,
    KeyError,
    ValueError,
    TypeError,
    AttributeError,
)


def _call(readmeabook, method, path, headers, body=None):
    try:
        status_code, response_body = http_request(
            method, f"{readmeabook['url']}{path}", headers, body=body
        )
    except OSError as error:
        if connection_refused(error):
            raise ReadMeABookAsleep(f"{path} refused the connection") from error
        raise ReadMeABookUnavailable(f"{path} unreachable: {error}") from error
    if status_code != 200:
        raise ReadMeABookUnavailable(f"{path} returned {status_code}")
    return json.loads(response_body)


def _authorized_headers(readmeabook):
    password = Path(readmeabook["password_file"]).read_text().strip()
    login = _call(
        readmeabook,
        "POST",
        "/api/auth/local/login",
        {"Content-Type": "application/json"},
        json.dumps({"username": readmeabook["username"], "password": password}),
    )
    return {"Authorization": f"Bearer {login['accessToken']}"}


def _count_recent(requests, timestamp_field, now_epoch, recent_window_seconds):
    return sum(
        1
        for request in requests
        if now_epoch - parse_iso8601_to_epoch(request[timestamp_field])
        <= recent_window_seconds
    )


def _list_requests(readmeabook, headers, status):
    return _call(
        readmeabook, "GET", f"/api/requests?status={status}&take=100", headers
    )["requests"]


def read_audiobook_demand(readmeabook, now_epoch, recent_window_seconds):
    if readmeabook is None:
        return NO_AUDIOBOOK_DEMAND
    try:
        headers = _authorized_headers(readmeabook)
        active = _list_requests(readmeabook, headers, "active")
        awaiting = _list_requests(readmeabook, headers, "awaiting_search")
        return AudiobookDemand(
            _count_recent(active, "updatedAt", now_epoch, recent_window_seconds),
            _count_recent(awaiting, "createdAt", now_epoch, recent_window_seconds),
        )
    except ReadMeABookAsleep:
        return ASLEEP_AUDIOBOOK_DEMAND
    except READMEABOOK_FAILURES as error:
        log(f"readmeabook demand unreadable ({error!r})")
        return UNREADABLE_AUDIOBOOK_DEMAND


def trigger_missing_audiobook_search(readmeabook, dry_run):
    if readmeabook is None:
        return
    if dry_run:
        log("[dry-run] would trigger the readmeabook missing-audiobook search")
        return
    try:
        headers = _authorized_headers(readmeabook)
        jobs = _call(readmeabook, "GET", "/api/admin/jobs", headers)["jobs"]
        job_id = next(
            job["id"]
            for job in jobs
            if job["type"] == RETRY_MISSING_AUDIOBOOKS_JOB_TYPE
        )
        _call(readmeabook, "POST", f"/api/admin/jobs/{job_id}/trigger", headers)
        log("triggered the readmeabook missing-audiobook search")
    except (*READMEABOOK_FAILURES, StopIteration) as error:
        log(f"readmeabook missing-audiobook search not triggered ({error!r})")
