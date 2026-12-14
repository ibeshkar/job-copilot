# What: fakes for the job discovery tests: a clock that only moves when told, a scripted
#       provider (httpx mock transport), adapters wired to both, and small builders.
# Why: provider tests must run without a network and without real sleeps, and must be able to
#      count every request and every wait an adapter makes.
# Used by: tests/test_discovery_*.py.

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from app.discovery.adapters import adzuna, arbeitnow, arbeitsagentur, greenhouse
from app.utils.deadline import Deadline

START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class FakeClock:
    """Time that advances only through `sleep` and `advance`."""

    def __init__(self) -> None:
        self.seconds = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.seconds

    def now(self) -> datetime:
        return START + timedelta(seconds=self.seconds)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.seconds += seconds

    def advance(self, seconds: float) -> None:
        self.seconds += seconds

    def deadline(self, budget: float = 30.0) -> Deadline:
        return Deadline(budget, clock=self.monotonic)


Answer = httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]


class FakeProvider:
    """Answers requests from a queue, then with `default`. Records every request."""

    def __init__(self, default: Answer | None = None) -> None:
        self.default = default
        self.queue: list[Answer] = []
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.queue.pop(0) if self.queue else self.default
        if answer is None:
            raise AssertionError(f"unexpected request to {request.url}")
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer(request)
        # A fresh copy each time, so one scripted answer can be served to several requests.
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), follow_redirects=False)

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def arbeitnow_adapter(provider: FakeProvider, clock: FakeClock, **options):
    """An Arbeitnow adapter with its own cache and back-off, the fake provider and clock."""
    return arbeitnow.ArbeitnowAdapter(
        client_factory=provider.client,
        cache={},
        backoff={},
        clock=clock.monotonic,
        now=clock.now,
        sleep=clock.sleep,
        **options,
    )


def greenhouse_adapter(provider: FakeProvider, clock: FakeClock, **options):
    return greenhouse.GreenhouseAdapter(
        client_factory=provider.client,
        cache={},
        backoff={},
        clock=clock.monotonic,
        now=clock.now,
        sleep=clock.sleep,
        **options,
    )


def ad(title: str, company: str = "Acme GmbH", location: str = "Berlin", **fields) -> dict:
    """One ad in the shape of Arbeitnow's feed."""
    slug = fields.pop("slug", "-".join(f"{title} {company} {location}".lower().split()))
    return {
        "slug": slug,
        "company_name": company,
        "title": title,
        "description": "<p>We build apps in <b>Kotlin</b>.</p>",
        "remote": False,
        "url": f"https://www.arbeitnow.com/jobs/companies/acme/{slug}",
        "tags": [],
        "job_types": [],
        "location": location,
        "created_at": 1795687200,  # 2026-11-26 10:00 UTC
        **fields,
    }


def page(ads: list[dict], *, more: bool = False) -> httpx.Response:
    """One page of Arbeitnow's feed; `more` sets `links.next`."""
    following = "https://www.arbeitnow.com/api/job-board-api?page=2" if more else None
    return httpx.Response(200, json={"data": ads, "links": {"next": following}, "meta": {}})


def post(job_id: int, title: str, location: str = "Berlin, Germany", **fields) -> dict:
    """One job post in the shape of Greenhouse's Job Board API."""
    return {
        "id": job_id,
        "title": title,
        "company_name": "Nordlicht Mobility",
        "location": {"name": location},
        "absolute_url": f"https://careers.nordlicht-mobility.example/jobs/{job_id}",
        "first_published": "2026-11-25T09:00:00+01:00",
        "language": "en",
        "content": "&lt;p&gt;We build apps in &lt;b&gt;Kotlin&lt;/b&gt;.&lt;/p&gt;",
        "departments": [{"name": "Engineering"}],
        "offices": [{"name": "Berlin"}],
        **fields,
    }


def board(posts: list[dict]) -> httpx.Response:
    return httpx.Response(200, json={"jobs": posts, "meta": {"total": len(posts)}})


def rate_limited(retry_after: str | None = None) -> httpx.Response:
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    return httpx.Response(429, headers=headers)


def adzuna_adapter(provider: FakeProvider, clock: FakeClock, **options):
    """An Adzuna adapter with a (fake) key, its own cache and back-off."""
    options.setdefault("app_id", "fixture-id")
    options.setdefault("app_key", "fixture-key-not-real")
    return adzuna.AdzunaAdapter(
        client_factory=provider.client,
        cache={},
        backoff={},
        clock=clock.monotonic,
        now=clock.now,
        sleep=clock.sleep,
        **options,
    )


def arbeitsagentur_adapter(provider: FakeProvider, clock: FakeClock, **options):
    options.setdefault("min_interval", 1.0)
    return arbeitsagentur.ArbeitsagenturAdapter(
        client_factory=provider.client,
        cache={},
        backoff={},
        last_request=[float("-inf")],
        clock=clock.monotonic,
        now=clock.now,
        sleep=clock.sleep,
        **options,
    )


def adzuna_job(number: int, title: str, company: str = "Acme GmbH", location: str = "Berlin",
               **fields) -> dict:  # fmt: skip
    """One result in the shape of Adzuna's search answer."""
    return {
        "id": str(4800000000 + number),
        "title": title,
        "description": "We build apps in Kotlin.",
        "created": "2026-11-26T09:00:00Z",
        "redirect_url": f"https://www.adzuna.de/land/ad/{4800000000 + number}?se=x",
        "company": {"display_name": company},
        "location": {"display_name": location, "area": ["Deutschland", location]},
        **fields,
    }


def adzuna_page(jobs: list[dict]) -> httpx.Response:
    return httpx.Response(200, json={"count": len(jobs), "results": jobs})


def jobsuche_job(refnr: str, title: str, company: str = "Acme GmbH", city: str = "Berlin",
                 **fields) -> dict:  # fmt: skip
    """One result in the shape of the Jobsuche v6 search answer."""
    return {
        "referenznummer": refnr,
        "stellenangebotsTitel": title,
        "firma": company,
        "stellenlokationen": [{"adresse": {"ort": city, "plz": "10115", "land": "Deutschland"}}],
        "datumErsteVeroeffentlichung": "2026-11-26",
        **fields,
    }


def jobsuche_page(jobs: list[dict], total: int | None = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={"ergebnisliste": jobs, "maxErgebnisse": total if total is not None else len(jobs)},
    )
