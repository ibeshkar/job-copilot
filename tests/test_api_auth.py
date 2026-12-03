# What: tests for the API skeleton: accounts, sessions, CSRF, error shape, background runs.
# Why: identity is derived on the server from the session cookie; these tests pin that an
#      unauthenticated or cross-user request gets nothing, and that a repeated click returns
#      the same run instead of starting a second (paid) one.

import pytest
from fastapi.testclient import TestClient

from app.identity import UserContext, use_user
from app.services import runs
from app.utils.errors import LLMServiceError, NotFoundError

HEADERS = {"X-Requested-With": "jobcopilot"}
PASSWORD = "correct horse battery"


@pytest.fixture
def client(app_db, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RUNS_INLINE", "true")
    from tests.conftest import clear_app_caches

    clear_app_caches()
    from app.api.main import create_app

    with TestClient(create_app(), headers=HEADERS) as test_client:
        yield test_client


def _register(client: TestClient, email: str) -> dict:
    response = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_readiness(client) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/ready").json()["schema_version"] >= 2


def test_the_first_account_claims_the_local_user_then_registration_closes(client) -> None:
    first = _register(client, "owner@example.com")
    assert first["id"] == 1  # the owner of all pre-accounts data

    client.cookies.clear()
    second = client.post(
        "/api/v1/auth/register", json={"email": "other@example.com", "password": PASSWORD}
    )
    assert second.status_code == 403
    assert second.json()["error"]["code"] == "registration_closed"


def test_me_requires_a_session_and_logout_ends_it(client) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401
    _register(client, "owner@example.com")
    assert client.get("/api/v1/auth/me").json()["email"] == "owner@example.com"

    assert client.post("/api/v1/auth/logout").status_code == 204
    client.cookies.clear()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_gives_the_same_error_for_unknown_email_and_wrong_password(client) -> None:
    _register(client, "owner@example.com")
    client.cookies.clear()

    wrong = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": "nope-nope-nope"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": PASSWORD}
    )
    ok = client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert ok.status_code == 200 and "jc_session" in ok.cookies
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_changing_requests_without_the_csrf_header_are_refused(client) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": PASSWORD},
        headers={"X-Requested-With": ""},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_rejected"


def test_validation_errors_use_the_common_error_shape(client) -> None:
    response = client.post("/api/v1/auth/register", json={"email": "nope", "password": "short"})
    body = response.json()["error"]
    assert response.status_code == 422 and body["code"] == "invalid_input"
    assert set(body["fields"]) == {"email", "password"}


# ---------------------------------------------------------------- runs

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")


@pytest.fixture
def inline_runs(app_db, monkeypatch):
    monkeypatch.setenv("RUNS_INLINE", "true")
    from tests.conftest import clear_app_caches

    clear_app_caches()


def test_a_run_records_progress_and_result(inline_runs) -> None:
    def work(progress):
        progress("Reading the posting…")
        progress("Read the posting: AI Engineer at Acme")
        return {"job_id": 3}

    with use_user(ALICE):
        run = runs.start("analyse_fit", "job:3", work)
        assert run.status == "succeeded" and run.result == {"job_id": 3}
        assert run.progress[-1].startswith("Read the posting")


def test_the_same_idempotency_key_returns_the_same_run_without_running_again(inline_runs) -> None:
    calls = []

    def work(_progress):
        calls.append(1)
        return {"n": len(calls)}

    with use_user(ALICE):
        first = runs.start("draft", "job:3", work, idempotency_key="click-1")
        again = runs.start("draft", "job:3", work, idempotency_key="click-1")

    assert again.id == first.id and again.deduplicated
    assert calls == [1]  # the paid work ran once


def test_a_failed_run_keeps_finished_steps_and_says_whether_to_retry(inline_runs) -> None:
    def work(progress):
        progress("Extracted 8 requirements")
        raise LLMServiceError("503 from provider")

    with use_user(ALICE):
        run = runs.start("analyse_fit", "job:4", work)

    assert run.status == "failed" and run.retryable
    assert run.error_code == "ai_service_unavailable"
    assert run.progress == ["Extracted 8 requirements"]
    assert "503" not in run.error_message  # provider details stay in the log


def test_runs_belong_to_their_user_and_orphans_become_interrupted(inline_runs) -> None:
    from app.db import repo
    from app.db.models import Run

    with use_user(ALICE):
        run = runs.start("draft", "job:5", lambda _p: {})
    with use_user(BOB), pytest.raises(NotFoundError):
        runs.get(run.id)

    with repo.session_scope() as session:
        session.add(
            Run(id="stuck", user_id=ALICE.id, kind="draft", subject="job:6", status="running")
        )
    assert runs.mark_orphans() == 1
    with use_user(ALICE):
        stuck = runs.get("stuck")
        assert stuck.status == "interrupted" and stuck.retryable
