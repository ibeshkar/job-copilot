# What: API tests for Find jobs' saved searches (name and pin on a search) and the Quick
#       skills check of a listing (`/api/v1/discovery/searches/{id}` PATCH,
#       `/api/v1/discovery/listings/{id}/skills-check`).
# Why: a saved search must survive the pruning of old searches, keep its name when it runs
#      again and stay invisible to other users. The skills check is shown next to every
#      result, so it must never call a model or an embedding provider, must cite the chunk of
#      the user's own documents behind every ✓, and must never read another user's documents.

import pytest
from fastapi.testclient import TestClient

from app.agent import llm
from app.discovery import service, skills
from tests.test_discovery_api import API, _client, _error, _example, _ok, _search, _sign_up

CV = (
    "Alex Novak, Senior Android Engineer.\n"
    "Skills: Kotlin, Jetpack Compose, Coroutines, Hilt.\n"
    "Built offline-first apps with WorkManager and Room.\n"
)
OTHER_CV = "Bob Bauer. GraphQL and Apollo for five years.\n"
POSTING = {
    "title": "Senior Android Engineer",
    "company": "Wellenreiter Mode SE",
    "url": "https://careers.wellenreiter.example/jobs/1",
    "location": "Berlin",
    "description": "You build our Android app in Kotlin and Jetpack Compose, with a GraphQL API.",
}


def _upload(api: TestClient, name: str, text: str) -> None:
    files = [("files", (name, text.encode(), "text/plain"))]
    run = _ok(api.post("/api/v1/documents", files=files), 202)
    assert run["status"] == "succeeded", run


def _listing(api: TestClient, **changes) -> int:
    return _ok(api.post(f"{API}/listings/manual", json={**POSTING, **changes}), 201)["listing"][
        "id"
    ]


@pytest.fixture
def client(app_db, monkeypatch):
    """The API in offline mode (synthetic fixtures), background runs executed inline."""
    with _client(app_db, monkeypatch, offline=True) as test_client:
        yield test_client


class ModelGuard:
    """`with guard:` fails the test if anything builds a chat or an embedding model, offline
    ones included. Documents are uploaded outside it (indexing them embeds their text)."""

    NAMES = ("build_chat_model", "build_embeddings", "_offline_chat_model", "_offline_embeddings")

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._monkeypatch = monkeypatch
        self._context = None
        self.calls: list[str] = []

    def _refuse(self, name: str):
        def fail(*_args, **_kwargs):
            self.calls.append(name)
            raise AssertionError(f"the skills check built a model: {name}")

        return fail

    def __enter__(self) -> "ModelGuard":
        from app.rag import ingest

        self._context = self._monkeypatch.context()
        patcher = self._context.__enter__()
        for name in self.NAMES:
            patcher.setattr(llm, name, self._refuse(name))
        ingest.get_vectorstore.cache_clear()  # a cached store would hide a new model build
        return self

    def __exit__(self, *exc) -> None:
        self._context.__exit__(*exc)


@pytest.fixture
def no_model(monkeypatch) -> ModelGuard:
    skills.CACHE.clear()
    return ModelGuard(monkeypatch)


# ---------------------------------------------------------------- saved searches


def test_save_rename_unpin_and_delete_a_search(client) -> None:
    _sign_up(client, "owner@example.com")
    search_id = _search(client, _example(client))["result"]["search_id"]

    saved = _ok(
        client.patch(f"{API}/searches/{search_id}", json={"pinned": True, "name": " Android  BER "})
    )
    assert (saved["pinned"], saved["name"]) == (True, "Android BER")

    renamed = _ok(client.patch(f"{API}/searches/{search_id}", json={"name": "Android Berlin"}))
    assert (renamed["pinned"], renamed["name"]) == (True, "Android Berlin")  # pin unchanged

    # Running the same criteria again refreshes the row and keeps its name and pin.
    again = _search(client, _example(client))["result"]["search_id"]
    (summary,) = _ok(client.get(f"{API}/searches"))
    assert again == search_id
    assert (summary["name"], summary["pinned"], summary["run_count"]) == ("Android Berlin", True, 2)

    unnamed = _ok(client.patch(f"{API}/searches/{search_id}", json={"name": ""}))
    assert unnamed["name"] is None and unnamed["query"]  # shown by its query again
    unpinned = _ok(client.patch(f"{API}/searches/{search_id}", json={"pinned": False}))
    assert unpinned["pinned"] is False

    assert client.delete(f"{API}/searches/{search_id}").status_code == 204
    assert _ok(client.get(f"{API}/searches")) == []


def test_a_saved_search_restores_its_criteria_and_results(client) -> None:
    _sign_up(client, "owner@example.com")
    criteria = _example(client)
    first = _search(client, criteria)["result"]
    _ok(client.patch(f"{API}/searches/{first['search_id']}", json={"pinned": True}))
    _search(client, {**criteria, "role": "Android Developer"})  # a later, different search

    (pinned, *_others) = _ok(client.get(f"{API}/searches"))
    page = _ok(client.get(f"{API}/searches/{pinned['id']}", params={"page_size": 50}))

    assert pinned["id"] == first["search_id"]
    assert page["criteria"] == criteria  # the form is filled from these
    assert [r["listing"]["id"] for r in page["results"]] == [
        r["listing"]["id"] for r in first["results"]
    ]


def test_pinned_searches_come_first_and_are_never_pruned(client, monkeypatch) -> None:
    _sign_up(client, "owner@example.com")
    monkeypatch.setattr(service, "MAX_SAVED_SEARCHES", 2)
    base = _example(client)
    oldest = _search(client, base)["result"]["search_id"]
    _ok(client.patch(f"{API}/searches/{oldest}", json={"pinned": True, "name": "Keep me"}))
    for role in ("Android Developer", "Android Engineer", "Mobile Engineer"):
        _search(client, {**base, "role": role})

    listed = _ok(client.get(f"{API}/searches"))

    assert listed[0]["id"] == oldest and listed[0]["pinned"] is True
    assert [s["criteria"]["role"] for s in listed[1:]] == ["Mobile Engineer", "Android Engineer"]


def test_search_name_and_pin_limits(client, monkeypatch) -> None:
    _sign_up(client, "owner@example.com")
    search_id = _search(client, _example(client))["result"]["search_id"]

    too_long = _error(client.patch(f"{API}/searches/{search_id}", json={"name": "x" * 81}), 422)
    monkeypatch.setattr(service, "MAX_PINNED_SEARCHES", 0)
    too_many = _error(client.patch(f"{API}/searches/{search_id}", json={"pinned": True}), 422)

    assert "80 characters" in too_long["message"]
    assert "at most 0 searches" in too_many["message"]
    assert _ok(client.get(f"{API}/searches"))[0]["pinned"] is False


def test_saved_searches_are_per_user(client) -> None:
    alice = _sign_up(client, "alice@example.com")
    search_id = _search(client, _example(client))["result"]["search_id"]
    _ok(client.patch(f"{API}/searches/{search_id}", json={"pinned": True, "name": "Alice's"}))

    _sign_up(client, "bob@example.com")
    assert _ok(client.get(f"{API}/searches")) == []
    for response in (
        client.patch(f"{API}/searches/{search_id}", json={"name": "Bob's now"}),
        client.patch(f"{API}/searches/{search_id}", json={"pinned": False}),
        client.delete(f"{API}/searches/{search_id}"),
    ):
        assert _error(response, 404)["code"] == "not_found"

    client.cookies.clear()
    client.cookies.update(alice)
    (summary,) = _ok(client.get(f"{API}/searches"))
    assert (summary["name"], summary["pinned"]) == ("Alice's", True)


# ---------------------------------------------------------------- quick skills check


def test_skills_found_cite_the_chunk_and_missing_ones_say_so(client, no_model) -> None:
    _sign_up(client, "owner@example.com")
    _upload(client, "Android_CV.txt", CV)
    listing_id = _listing(client)

    with no_model:
        check = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))
    by_skill = {item["skill"]: item for item in check["skills"]}
    documents = {d["filename"]: d["id"] for d in _ok(client.get("/api/v1/documents"))["documents"]}

    assert check["method"] == "lexical" and check["has_documents"] is True
    assert (
        check["note"] == "Word match against your documents. The full fit analysis checks evidence."
    )
    assert list(by_skill) == ["Android", "Kotlin", "Jetpack Compose", "GraphQL"]
    for skill in ("Android", "Kotlin", "Jetpack Compose"):
        evidence = by_skill[skill]["evidence"]
        assert by_skill[skill]["status"] == "found"
        assert evidence["chunk_id"].startswith("Android_CV.txt#")
        assert evidence["doc_name"] == "Android_CV.txt"
        assert evidence["document_id"] == documents["Android_CV.txt"]
        assert skill.split()[0] in evidence["snippet"]
    assert by_skill["Jetpack Compose"]["evidence"]["snippet"] == (
        "Skills: Kotlin, Jetpack Compose, Coroutines, Hilt."
    )
    assert by_skill["GraphQL"] == {
        "skill": "GraphQL",
        "source": "description",
        "status": "not_found",
        "evidence": None,
    }
    assert no_model.calls == []


def test_without_documents_every_skill_is_not_found(client, no_model) -> None:
    _sign_up(client, "owner@example.com")
    listing_id = _listing(client)

    with no_model:
        check = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))

    assert (check["has_documents"], check["chunks_indexed"]) == (False, 0)
    assert check["skills"] and {item["status"] for item in check["skills"]} == {"not_found"}
    assert all(item["evidence"] is None for item in check["skills"])
    assert no_model.calls == []


def test_another_users_documents_are_never_used(client, no_model) -> None:
    _sign_up(client, "bob@example.com")
    _upload(client, "Bob_CV.txt", OTHER_CV)  # Bob has GraphQL
    _sign_up(client, "alice@example.com")
    _upload(client, "Alice_CV.txt", CV)
    listing_id = _listing(client)

    with no_model:
        check = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))
    graphql = next(item for item in check["skills"] if item["skill"] == "GraphQL")
    cited = {item["evidence"]["doc_name"] for item in check["skills"] if item["evidence"]}

    assert graphql["status"] == "not_found"
    assert cited == {"Alice_CV.txt"}

    _sign_up(client, "carol@example.com")
    assert (
        _error(client.get(f"{API}/listings/{listing_id}/skills-check"), 404)["code"] == "not_found"
    )
    assert no_model.calls == []


def test_the_result_is_cached_until_the_documents_change(client, no_model) -> None:
    _sign_up(client, "owner@example.com")
    _upload(client, "Android_CV.txt", CV)
    listing_id = _listing(client)

    with no_model:
        first = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))
        hits = skills.CACHE.hits
        second = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))
    assert second == first and skills.CACHE.hits == hits + 1

    _upload(client, "Projects.txt", "Shipped a GraphQL gateway for the mobile apps.\n")
    with no_model:
        third = _ok(client.get(f"{API}/listings/{listing_id}/skills-check"))
    graphql = next(item for item in third["skills"] if item["skill"] == "GraphQL")
    assert skills.CACHE.hits == hits + 1  # a new knowledge base: checked again
    assert graphql["status"] == "found"
    assert graphql["evidence"]["doc_name"] == "Projects.txt"
    assert no_model.calls == []


def test_listing_skills_come_from_tags_then_known_terms_in_text_order() -> None:
    found = skills.listing_skills(
        "Senior Android Engineer (Kotlin)",
        "The rest of the team uses Docker, then GraphQL. We react quickly.",
        ["Remote", "Android", "android", "Jetpack Compose", ""],
    )

    assert found == [
        ("Android", "tag"),
        ("Jetpack Compose", "tag"),
        ("Kotlin", "title"),
        ("Docker", "description"),
        ("GraphQL", "description"),
    ]


def test_job_type_tags_are_not_skills_and_quotes_drop_list_markers():
    tags = ["Full Time", "full_time", "Remote", "Working Student", "Kotlin"]
    assert skills.listing_skills("Android Engineer", "", tags) == [
        ("Kotlin", "tag"),
        ("Android", "title"),
    ]
    text = "Profile\n• Maintained three client apps in Kotlin.\nOther line"
    assert skills._snippet(text, "Kotlin") == "Maintained three client apps in Kotlin."
