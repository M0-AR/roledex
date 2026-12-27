import httpx
import pytest

from app.collector.http import (
    BlockedError,
    GuestClient,
    HttpError,
    RateLimitedError,
    RobotsBlocked,
)

URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"


def make_client(handler, **kwargs):
    defaults = dict(
        delay_min=0, delay_max=0, robots_policy="off",
        transport=httpx.MockTransport(handler), backoff_base=0, max_attempts=3,
    )
    defaults.update(kwargs)
    return GuestClient(**defaults)


def test_ok_request():
    calls = []
    with make_client(lambda req: (calls.append(req), httpx.Response(200, text="ok"))[1]) as client:
        resp = client.get(URL, params={"keywords": "python"})
    assert resp.text == "ok"
    assert len(calls) == 1
    assert client.stats["2xx"] == 1
    assert "python" in str(calls[0].url)


def test_429_then_success_slows_down():
    responses = [httpx.Response(429, headers={"retry-after": "0"}), httpx.Response(200, text="ok")]

    def handler(request):
        return responses.pop(0)

    with make_client(handler) as client:
        resp = client.get(URL)
    assert resp.status_code == 200
    assert client.stats["429"] == 1
    assert client.stats["2xx"] == 1
    assert client.rate_factor > 1.0


def test_429_exhausted_raises():
    def handler(request):
        return httpx.Response(429, headers={"retry-after": "0"})

    with make_client(handler) as client:
        with pytest.raises(RateLimitedError):
            client.get(URL)
    assert client.stats["429"] == 3


def test_999_rotates_user_agent_and_retries():
    responses = [httpx.Response(999), httpx.Response(200, text="ok")]
    uas = []

    def handler(request):
        uas.append(request.headers["user-agent"])
        return responses.pop(0)

    with make_client(handler) as client:
        resp = client.get(URL)
    assert resp.status_code == 200
    assert client.stats["999"] == 1
    assert len(uas) == 2
    assert uas[0] != uas[1]


def test_403_stops_immediately():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403)

    with make_client(handler) as client:
        with pytest.raises(BlockedError):
            client.get(URL)
    assert len(calls) == 1
    assert client.stats["403"] == 1


def test_authwall_redirect_is_blocked():
    def handler(request):
        return httpx.Response(302, headers={"location": "https://www.linkedin.com/authwall?trk=x"})

    with make_client(handler) as client:
        with pytest.raises(BlockedError):
            client.get(URL)
    assert client.stats["403"] == 1


def test_500_exhausts_retries():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    with make_client(handler) as client:
        with pytest.raises(HttpError) as exc:
            client.get(URL)
    assert exc.value.status == 500
    assert len(calls) == 3


def test_404_returned_without_error():
    with make_client(lambda req: httpx.Response(404)) as client:
        resp = client.get(URL)
    assert resp.status_code == 404
    assert client.stats["other"] == 1


def test_robots_warn_allows_and_flags():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /jobs-guest/\n")
        return httpx.Response(200, text="ok")

    with make_client(handler, robots_policy="warn") as client:
        resp = client.get(URL)
    assert resp.status_code == 200
    assert client.robots_warning is True
    assert paths == ["/robots.txt", "/jobs-guest/jobs/api/seeMoreJobPostings/search"]


def test_robots_block_raises():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /jobs-guest/\n")
        return httpx.Response(200, text="ok")

    with make_client(handler, robots_policy="block") as client:
        with pytest.raises(RobotsBlocked):
            client.get(URL)
    assert paths == ["/robots.txt"]


def test_robots_off_skips_fetch():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, text="ok")

    with make_client(handler, robots_policy="off") as client:
        client.get(URL)
    assert paths == ["/jobs-guest/jobs/api/seeMoreJobPostings/search"]
