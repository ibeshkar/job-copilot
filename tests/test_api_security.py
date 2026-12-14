# What: a sweep over every operation of the workflow routers: none answers without a
#       session, and none that changes something answers without the CSRF header.
# Why: identity comes only from the session cookie. A new endpoint that forgets the
#      `CurrentUser` dependency would be reachable by anyone; this test fails for it without
#      anyone having to remember to write a test.

from tests.api_helpers import API, api  # noqa: F401

TAGS = {"profile", "documents", "jobs", "workflow", "interview", "chat", "insights", "settings"}
TAGS |= {"help", "runs"}
CHANGING = {"post", "put", "patch", "delete"}
PATH_VALUES = {
    "job_id": "1",
    "document_id": "1",
    "event_id": "1",
    "session_id": "1",
    "revision_id": "0" * 32,
    "thread_id": "chat-000000000000",
    "message_id": "some-message",
    "key": "some-key",
    "run_id": "0" * 32,
}


def _operations(client) -> list[tuple[str, str]]:
    schema = client.get(f"{API}/openapi.json").json()
    found = []
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if TAGS & set(operation.get("tags", [])):
                found.append((method, path.format(**PATH_VALUES)))
    return found


def test_every_operation_requires_a_session(api) -> None:  # noqa: F811
    operations = _operations(api.client)
    assert len(operations) >= 80  # the sweep really covers the routers
    anonymous = api.anonymous()

    for method, path in operations:
        response = anonymous.request(method, path, json={})
        assert response.status_code == 401, f"{method.upper()} {path} → {response.status_code}"
        assert response.json()["error"]["code"] == "not_authenticated"


def test_every_changing_operation_requires_the_csrf_header(api) -> None:  # noqa: F811
    changing = [(m, p) for m, p in _operations(api.client) if m in CHANGING]
    assert len(changing) >= 45

    for method, path in changing:
        response = api.client.request(method, path, json={}, headers={"X-Requested-With": ""})
        assert response.status_code == 403, f"{method.upper()} {path} → {response.status_code}"
        assert response.json()["error"]["code"] == "csrf_rejected"


def test_every_operation_declares_a_typed_response(api) -> None:  # noqa: F811
    """The web client is generated from the schema: each operation names a response model
    (or is a 204, or the binary export)."""
    schema = api.client.get(f"{API}/openapi.json").json()
    untyped = []
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if not TAGS & set(operation.get("tags", [])):
                continue
            success = {c: r for c, r in operation["responses"].items() if c.startswith("2")}
            assert success, f"{method} {path} has no success response"
            for code, response in success.items():
                if code == "204":
                    continue
                content = response.get("content", {})
                json_schema = content.get("application/json", {}).get("schema")
                binary = any(kind != "application/json" for kind in content)
                if not (json_schema or binary) or json_schema == {}:
                    untyped.append(f"{method.upper()} {path}")
    assert untyped == []


def test_no_two_models_of_the_api_share_a_class_name(api) -> None:  # noqa: F811
    """Two models with the same class name get module-qualified schema names
    ("app__gmail__schemas__StatusOut"), which makes the generated web types unstable.
    This covers the whole API, also the routers of other features."""
    schema = api.client.get(f"{API}/openapi.json").json()
    clashes = sorted(name for name in schema["components"]["schemas"] if "__" in name)
    assert clashes == []
    operation_ids = [
        operation["operationId"]
        for methods in schema["paths"].values()
        for operation in methods.values()
    ]
    assert len(operation_ids) == len(set(operation_ids))
