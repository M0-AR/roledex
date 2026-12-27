import logging
import random
import time
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import settings

log = logging.getLogger("roledex.collector")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0",
]

BLOCKED_REDIRECT_MARKERS = ("authwall", "/login", "/checkpoint", "/uas/login", "signup")
RETRYABLE_STATUS = {500, 502, 503, 504}


class CollectorError(RuntimeError):
    pass


class BlockedError(CollectorError):
    pass


class RateLimitedError(CollectorError):
    pass


class RobotsBlocked(CollectorError):
    pass


class HttpError(CollectorError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url


class GuestClient:
    def __init__(
        self,
        delay_min: float | None = None,
        delay_max: float | None = None,
        robots_policy: str | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        backoff_base: float = 5.0,
        max_attempts: int = 3,
    ):
        self.delay_min = settings.request_delay_min if delay_min is None else delay_min
        self.delay_max = settings.request_delay_max if delay_max is None else delay_max
        self.robots_policy = settings.robots_policy if robots_policy is None else robots_policy
        self.timeout = timeout
        self.backoff_base = backoff_base
        self.max_attempts = max_attempts
        self.rate_factor = 1.0
        self.ua_index = random.randrange(len(USER_AGENTS))
        self.stats: dict[str, int] = {"2xx": 0, "429": 0, "999": 0, "403": 0, "other": 0}
        self.robots_warning = False
        self._robots: dict[str, RobotFileParser] = {}
        self._client = httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(timeout),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GuestClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": USER_AGENTS[self.ua_index % len(USER_AGENTS)],
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.linkedin.com/jobs/",
        }

    def rotate_user_agent(self) -> None:
        self.ua_index = (self.ua_index + 1) % len(USER_AGENTS)

    def _robots_allowed(self, url: str) -> bool:
        if self.robots_policy not in ("warn", "block"):
            return True
        parsed = urlparse(url)
        host = f"{parsed.scheme}://{parsed.netloc}"
        rp = self._robots.get(host)
        if rp is None:
            rp = RobotFileParser()
            rp.set_url(host + "/robots.txt")
            try:
                resp = self._client.get(host + "/robots.txt", headers=self._headers(), timeout=10)
                if resp.status_code == 200:
                    rp.parse(resp.text.splitlines())
                else:
                    rp.parse([])
            except httpx.HTTPError:
                rp.parse([])
            self._robots[host] = rp
        allowed = rp.can_fetch(USER_AGENTS[0], url)
        if not allowed:
            if self.robots_policy == "block":
                raise RobotsBlocked(url)
            if not self.robots_warning:
                self.robots_warning = True
                log.warning("robots.txt disallows %s (policy=warn, continuing)", url)
        return allowed

    def _pace(self) -> None:
        low = self.delay_min * self.rate_factor
        high = self.delay_max * self.rate_factor
        if high > 0:
            time.sleep(random.uniform(low, high))

    def _backoff(self, attempt: int, retry_after: str | None = None) -> None:
        wait: float | None = None
        if retry_after:
            try:
                wait = float(retry_after)
            except ValueError:
                wait = None
        if wait is None:
            wait = min(self.backoff_base * (2 ** attempt), 120.0)
        if wait > 0:
            time.sleep(wait)

    def get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        self._robots_allowed(url)
        last_exc: Exception | None = None
        for attempt in range(self.max_attempts):
            self._pace()
            try:
                resp = self._client.get(url, params=params, headers=self._headers())
            except httpx.HTTPError as exc:
                self.stats["other"] += 1
                last_exc = CollectorError(f"request failed for {url}: {exc}")
                if attempt < self.max_attempts - 1:
                    self._backoff(attempt)
                    continue
                raise last_exc from exc

            status = resp.status_code
            location = resp.headers.get("location", "").lower()
            if 300 <= status < 400 and any(marker in location for marker in BLOCKED_REDIRECT_MARKERS):
                self.stats["403"] += 1
                raise BlockedError(f"authwall redirect from {url}")
            if status == 200:
                self.stats["2xx"] += 1
                return resp
            if status == 429:
                self.stats["429"] += 1
                self.rate_factor = min(self.rate_factor * 1.5, 4.0)
                last_exc = RateLimitedError(f"429 from {url}")
                if attempt < self.max_attempts - 1:
                    self._backoff(attempt, resp.headers.get("retry-after"))
                    continue
                raise last_exc
            if status == 999:
                self.stats["999"] += 1
                self.rotate_user_agent()
                last_exc = BlockedError(f"999 from {url}")
                if attempt < self.max_attempts - 1:
                    self._backoff(attempt)
                    continue
                raise last_exc
            if status == 403:
                self.stats["403"] += 1
                raise BlockedError(f"403 from {url}")
            if status in (404, 410):
                self.stats["other"] += 1
                return resp
            if status in RETRYABLE_STATUS:
                self.stats["other"] += 1
                last_exc = HttpError(status, url)
                if attempt < self.max_attempts - 1:
                    self._backoff(attempt)
                    continue
                raise last_exc
            self.stats["other"] += 1
            raise HttpError(status, url)
        raise last_exc or CollectorError(f"request failed for {url}")
