# What: tests for hybrid evidence search (app/rag/hybrid.py, app/rag/retriever.py): the fusion
#       math, the three modes, stable source ids, the "nothing found" behaviour, the index
#       cache following the knowledge base, strict separation between users, and what happens
#       when the embedding provider fails.
# Why: retrieval decides which of the user's own sentences the model may quote. It must never
#      quote another user's document, a deleted document, or pretend a search was complete when
#      half of it failed.
# Used by: pytest. Everything runs offline with the bag-of-words `KeywordEmbeddings` fake.

from concurrent.futures import ThreadPoolExecutor

import httpx
import openai
import pytest
from langchain_core.documents import Document as Chunk

from app.identity import UserContext, use_user
from app.rag import ingest, retriever
from app.rag.hybrid import (
    DEGRADED_MESSAGE,
    RRF_K,
    EvidenceList,
    RetrievalResult,
    reciprocal_rank_fusion,
)
from app.rag.ingest import delete_document_chunks, ingest_file, make_vectorstore
from app.rag.lexical import INDEX_CACHE, collection_key
from app.rag.retriever import retrieve, search_evidence
from app.utils.errors import ConfigError
from tests.fakes import KeywordEmbeddings

MODES = ("hybrid", "semantic", "lexical")

CV = b"""# Dana Example

## Skills
Languages: C++ (6 years), C# (3 years), Python.
Frameworks: .NET 8, Node.js. Delivery: CI/CD with GitLab.

## Certificates
ISO/IEC 27001 Lead Implementer, 2022. French: B2.
"""

PROJECT = b"""# Harbour project

Built a berth planning service with Node.js and PostgreSQL 15 for a container terminal.
Supported 12 B2B customer workshops. The crane software was written in C by a supplier.
"""


class CountingEmbeddings(KeywordEmbeddings):
    """The offline fake, counting query embeddings and failing on request."""

    def __init__(self) -> None:
        super().__init__()
        self.queries = 0
        self.failure: Exception | None = None

    def embed_query(self, text: str) -> list[float]:
        self.queries += 1
        if self.failure is not None:
            raise self.failure
        return super().embed_query(text)


@pytest.fixture
def embeddings() -> CountingEmbeddings:
    return CountingEmbeddings()


@pytest.fixture
def store(tmp_path, embeddings):
    """A knowledge base with two small documents."""
    store = make_vectorstore(embeddings, tmp_path / "chroma")
    ingest_file("dana_cv.md", CV, vectorstore=store)
    ingest_file("project_harbour_readme.md", PROJECT, vectorstore=store)
    return store


def _ids(result: RetrievalResult) -> list[str]:
    return [hit.chunk_id for hit in result.hits]


def _connection_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=httpx.Request("POST", "https://embeddings.invalid"))


def _status_error(kind: type[openai.APIStatusError], status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "https://embeddings.invalid")
    return kind("provider said no", response=httpx.Response(status, request=request), body=None)


# ---------------------------------------------------------------- reciprocal rank fusion


def test_rrf_scores_follow_the_formula() -> None:
    scores = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]])

    assert RRF_K == 60
    assert scores == pytest.approx({"a": 1 / 61, "b": 1 / 62 + 1 / 61, "c": 1 / 63, "d": 1 / 62})
    # Found by both searches beats first place in only one.
    assert max(scores, key=scores.get) == "b"


def test_rrf_constant_and_edge_cases() -> None:
    assert reciprocal_rank_fusion([["a"], ["a"]], k=1) == pytest.approx({"a": 1.0})
    assert reciprocal_rank_fusion([]) == {}
    assert reciprocal_rank_fusion([[], ["a"]]) == pytest.approx({"a": 1 / 61})
    # An id repeated inside one list counts once, at its best position.
    assert reciprocal_rank_fusion([["a", "b", "a"]]) == pytest.approx({"a": 1 / 61, "b": 1 / 62})


def test_rrf_any_hit_in_both_lists_beats_any_hit_in_one() -> None:
    """With k=60 and our list lengths (10), last in both lists still beats first in one."""
    both_last = 2 / (RRF_K + 10)
    one_first = 1 / (RRF_K + 1)
    assert both_last > one_first


# ---------------------------------------------------------------- modes and typed results


def test_hybrid_is_the_default_and_marks_which_search_found_a_hit(store) -> None:
    result = retrieve("C# .NET", vectorstore=store)

    assert (result.mode, result.mode_used, result.degraded) == ("hybrid", "hybrid", False)
    best = result.hits[0]
    assert best.chunk_id == "dana_cv.md#0"
    assert best.lexical_rank == 1 and best.lexical_coverage == 1.0 and best.lexical_score > 0
    assert best.semantic_rank is not None and 0.0 <= best.semantic_relevance <= 1.0
    assert best.fused_score == pytest.approx(
        1 / (RRF_K + best.lexical_rank) + 1 / (RRF_K + best.semantic_rank)
    )
    assert [hit.rank for hit in result.hits] == list(range(1, len(result.hits) + 1))


@pytest.mark.parametrize("mode", MODES)
def test_every_mode_returns_sorted_bounded_results(store, mode: str) -> None:
    result = retrieve("Node.js PostgreSQL", 3, vectorstore=store, mode=mode)

    assert result.mode_used == mode and not result.degraded
    assert 1 <= len(result.hits) <= 3
    relevances = [hit.relevance for hit in result.hits]
    assert relevances == sorted(relevances, reverse=True)
    assert all(0.0 <= value <= 1.0 for value in relevances)
    assert "project_harbour_readme.md#0" in _ids(result)


def test_single_modes_only_use_their_own_search(store, embeddings) -> None:
    lexical = retrieve("Node.js", vectorstore=store, mode="lexical")
    assert embeddings.queries == 0  # exact-word search needs no embedding
    assert all(hit.semantic_rank is None and hit.fused_score is None for hit in lexical.hits)

    semantic = retrieve("Node.js", vectorstore=store, mode="semantic")
    assert embeddings.queries == 1
    assert all(hit.lexical_rank is None and hit.fused_score is None for hit in semantic.hits)
    assert [hit.relevance for hit in semantic.hits] == [h.semantic_relevance for h in semantic.hits]


def test_exact_tokens_are_not_confused_in_lexical_mode(store) -> None:
    def found(query: str) -> list[str]:
        return _ids(retrieve(query, vectorstore=store, mode="lexical"))

    assert found("C#") == ["dana_cv.md#0"]
    assert found("C") == ["project_harbour_readme.md#0"]  # "written in C", not C++ or C#
    assert found("B2B") == ["project_harbour_readme.md#0"]
    assert found("B2") == ["dana_cv.md#0"]  # the language level is in the first chunk only
    assert found("ISO27001") == ["dana_cv.md#0"]
    assert found("ci-cd") == ["dana_cv.md#0"]


def test_unknown_mode_is_an_error(store) -> None:
    with pytest.raises(ValueError, match="retrieval mode"):
        retrieve("Python", vectorstore=store, mode="fuzzy")


def test_mode_comes_from_the_settings(store, embeddings, monkeypatch) -> None:
    settings = retriever.get_settings().model_copy(update={"retrieval_mode": "lexical"})
    monkeypatch.setattr(retriever, "get_settings", lambda: settings)

    result = retrieve("Node.js", vectorstore=store)

    assert (result.mode, result.mode_used) == ("lexical", "lexical")
    assert embeddings.queries == 0


def test_settings_defaults() -> None:
    from app.config import Settings

    fields = Settings.model_fields
    assert fields["retrieval_mode"].default == "hybrid"
    assert fields["retrieval_min_lexical_coverage"].default == 0.5
    # No floor on embedding hits until one is calibrated against the live model.
    assert fields["retrieval_min_semantic_relevance"].default == 0.0


def test_doc_type_filter_applies_to_both_searches(store) -> None:
    for mode in MODES:
        result = retrieve("Node.js", 10, vectorstore=store, mode=mode, doc_types=["project"])
        assert {hit.doc_type for hit in result.hits} == {"project"}, mode
        assert {hit.doc_name for hit in result.hits} == {"project_harbour_readme.md"}, mode


# ---------------------------------------------------------------- source ids


def test_source_ids_are_stable_and_complete(store) -> None:
    stored = store.get(include=["documents", "metadatas"])
    pairs = zip(stored["documents"], stored["metadatas"], strict=True)
    texts = {metadata["chunk_id"]: text for text, metadata in pairs}

    for mode in MODES:
        for hit in retrieve("Node.js C# ISO 27001", 10, vectorstore=store, mode=mode).hits:
            # The id format that fit assessments and claims cite: "<file>#<chunk number>".
            assert hit.chunk_id == f"{hit.doc_name}#{hit.chunk_index}"
            assert hit.text == texts[hit.chunk_id]  # the whole chunk, to quote from
            assert hit.snippet == hit.text[:300]
            assert hit.doc_type in ("cv", "project")


def test_the_same_chunk_has_the_same_id_in_every_mode_and_run(store) -> None:
    first = {mode: _ids(retrieve("Node.js", vectorstore=store, mode=mode)) for mode in MODES}
    second = {mode: _ids(retrieve("Node.js", vectorstore=store, mode=mode)) for mode in MODES}

    assert first == second
    assert all(ids[0] in ("dana_cv.md#0", "project_harbour_readme.md#0") for ids in first.values())


def test_search_evidence_keeps_its_old_shape(store) -> None:
    """Existing callers pass (query, k) and get a list of Evidence with the same ids."""
    evidence = search_evidence("Node.js PostgreSQL", 2, vectorstore=store)
    result = retrieve("Node.js PostgreSQL", 2, vectorstore=store)

    assert isinstance(evidence, list) and isinstance(evidence, EvidenceList)
    assert [e.chunk_id for e in evidence] == _ids(result)
    assert all(len(e.snippet) <= 300 and 0.0 <= e.relevance <= 1.0 for e in evidence)
    assert evidence[0].model_dump().keys() == {"chunk_id", "doc_name", "snippet", "relevance"}
    assert evidence.degraded is False and evidence.degraded_message is None
    assert evidence.result.mode_used == "hybrid"
    # Positional `doc_types` and `vectorstore` still work, and so do list operations.
    assert search_evidence("Node.js", 4, ["project"], store)[:1][0].doc_name.startswith("project")
    assert list(evidence) == evidence.result.evidence()


# ---------------------------------------------------------------- nothing found


def test_empty_query_and_empty_knowledge_base(tmp_path, embeddings, store) -> None:
    empty = make_vectorstore(embeddings, tmp_path / "empty")

    for mode in MODES:
        assert retrieve("", vectorstore=store, mode=mode).hits == ()
        assert retrieve("   ", vectorstore=store, mode=mode).hits == ()
        assert retrieve("Python", 0, vectorstore=store, mode=mode).hits == ()
        assert retrieve("Python", vectorstore=empty, mode=mode).hits == ()
    assert embeddings.queries == 0  # none of these needed (or paid for) an embedding
    assert search_evidence("Python", vectorstore=empty) == []


def test_lexical_mode_returns_nothing_without_evidence(store) -> None:
    for query in ("SAP ABAP", "ISO 13485", "Kotlin Android", "Rechnungswesen DATEV"):
        result = retrieve(query, vectorstore=store, mode="lexical")
        assert result.hits == () and not result.degraded, query


def test_semantic_floor_turns_weak_neighbours_into_no_result(store) -> None:
    weak_query = "SAP ABAP customer"  # one ordinary word in common with the project README

    # Without a floor the embedding search returns its nearest chunk, however weak (as before).
    unfiltered = retrieve(weak_query, vectorstore=store, mode="semantic")
    assert _ids(unfiltered) == ["project_harbour_readme.md#0"]
    assert unfiltered.hits[0].relevance < 0.2

    for mode in ("semantic", "hybrid"):
        strict = retrieve(weak_query, vectorstore=store, mode=mode, min_semantic_relevance=0.2)
        assert strict.hits == () and strict.mode_used == mode

    # The floor does not remove real evidence.
    kept = retrieve(
        "Node.js PostgreSQL", vectorstore=store, mode="hybrid", min_semantic_relevance=0.2
    )
    assert kept.hits[0].chunk_id == "project_harbour_readme.md#0"


def test_chunks_without_any_similarity_are_never_hits(store) -> None:
    """Not a word in common: nothing is returned, in any mode, even without a floor."""
    for mode in MODES:
        assert retrieve("SAP ABAP Salesforce", vectorstore=store, mode=mode).hits == ()


def test_hybrid_relevance_is_a_strength_not_a_rank(store) -> None:
    """A chunk that is merely the nearest of a bad lot must not look like a good match."""
    junk = retrieve("SAP ABAP customer", vectorstore=store)
    real = retrieve("ISO 27001", vectorstore=store)

    assert junk.hits and all(hit.relevance < 0.2 for hit in junk.hits)
    assert real.hits[0].relevance > 0.5


# ---------------------------------------------------------------- the index follows the store


def test_index_is_cached_and_rebuilt_when_documents_change(store) -> None:
    def found(query: str) -> list[str]:
        return _ids(retrieve(query, vectorstore=store, mode="lexical"))

    key = collection_key(store)
    builds = INDEX_CACHE.builds
    assert found("PostgreSQL") == ["project_harbour_readme.md#0"]
    assert found("Node.js") and found("C#")
    assert INDEX_CACHE.builds == builds + 1 and key in INDEX_CACHE  # built once, then reused

    # A new document is searchable at once.
    ingest_file("notes.md", b"Applied for requisition REQ-2024-0815 at Kranich.", vectorstore=store)
    assert key not in INDEX_CACHE  # ingest dropped the old index
    assert found("REQ-2024-0815") == ["notes.md#0"]
    assert INDEX_CACHE.builds == builds + 2

    # A deleted document is gone from the results at once.
    assert delete_document_chunks("project_harbour_readme.md", store) == 1
    assert key not in INDEX_CACHE
    assert found("PostgreSQL") == []
    assert found("REQ-2024-0815") == ["notes.md#0"]


def test_replacing_a_document_with_as_many_chunks_is_noticed(store) -> None:
    """Same file name, same chunk ids, same count: only the text differs."""
    assert _ids(retrieve("ISO 27001", vectorstore=store, mode="lexical")) == ["dana_cv.md#0"]

    ingest_file(
        "dana_cv.md", b"# Dana Example\n\nFlorist. Arranges tulips and roses.", vectorstore=store
    )

    assert retrieve("ISO 27001", vectorstore=store, mode="lexical").hits == ()
    assert _ids(retrieve("tulips", vectorstore=store, mode="lexical")) == ["dana_cv.md#0"]


def test_changes_made_behind_the_ingest_hooks_are_noticed(store) -> None:
    """Another process (a second API worker) writes straight to Chroma: no hook runs here."""
    assert retrieve("Kubernetes", vectorstore=store, mode="lexical").hits == ()
    builds = INDEX_CACHE.builds

    store.add_documents(
        [
            Chunk(
                page_content="Runs Kubernetes clusters.",
                metadata={"doc_name": "k.md", "doc_type": "other", "chunk_id": "k.md#0"},
            )
        ],
        ids=["k.md#0"],
    )
    assert _ids(retrieve("Kubernetes", vectorstore=store, mode="lexical")) == ["k.md#0"]

    store.delete(ids=["k.md#0"])
    assert retrieve("Kubernetes", vectorstore=store, mode="lexical").hits == ()
    assert INDEX_CACHE.builds == builds + 2


def test_clearing_the_knowledge_base_forgets_its_index(store) -> None:
    retrieve("Node.js", vectorstore=store, mode="lexical")
    key = collection_key(store)
    assert key in INDEX_CACHE

    ingest.clear_knowledge_base(store)

    assert key not in INDEX_CACHE
    assert collection_key(store) is None  # a deleted collection has no key


# ---------------------------------------------------------------- users never see each other


ALICE = UserContext(id=101, namespace="ualice")
BOB = UserContext(id=102, namespace="ubob")
ALICE_CV = b"# CV\n\nAlice Example. ISO 27001 Lead Auditor. Kubernetes and Terraform on AWS."
BOB_CV = b"# CV\n\nBob Example. Florist. Arranges tulips and roses for weddings in Bremen."


@pytest.fixture
def two_users(app_db, monkeypatch):
    """Two signed-in users with the SAME file name and chunk ids in their own collections."""
    monkeypatch.setattr(ingest, "get_embeddings", lambda settings: KeywordEmbeddings())
    for user, cv in ((ALICE, ALICE_CV), (BOB, BOB_CV)):
        with use_user(user):
            assert ingest_file("cv.md", cv) == 1


@pytest.mark.parametrize("mode", MODES)
def test_a_user_never_gets_another_users_chunks(two_users, mode: str) -> None:
    alice_words = "ISO 27001 Lead Auditor Kubernetes Terraform AWS Alice"

    # Alice searches first, so her index and her vectors are warm in every cache.
    with use_user(ALICE):
        own = retrieve(alice_words, 10, mode=mode)
        assert _ids(own) == ["cv.md#0"] and "Alice" in own.hits[0].text

    with use_user(BOB):
        result = retrieve(alice_words, 10, mode=mode)
        evidence = search_evidence(alice_words, 10, mode=mode)

    # Bob's only chunk has the same id as Alice's; the text shows whose it is.
    for hit in result.hits:
        assert "Bob" in hit.text and "Alice" not in hit.text and "27001" not in hit.text
    assert all("Alice" not in e.snippet for e in evidence)
    if mode == "lexical":
        assert result.hits == ()  # none of Alice's words are in Bob's document

    with use_user(BOB):
        mine = retrieve("tulips roses Florist", 10, mode=mode)
    assert _ids(mine) == ["cv.md#0"] and "Bob" in mine.hits[0].text


def test_users_have_separate_collections_and_cache_keys(two_users) -> None:
    with use_user(ALICE):
        alice_store = ingest.get_vectorstore()
    with use_user(BOB):
        bob_store = ingest.get_vectorstore()

    assert alice_store._collection.name != bob_store._collection.name
    assert collection_key(alice_store) != collection_key(bob_store)


def test_a_wrong_cache_key_still_cannot_leak(two_users, monkeypatch) -> None:
    """Defence in depth: even if every user got the same cache key, the index is checked
    against the content of the caller's own collection before it is used."""
    monkeypatch.setattr(retriever, "collection_key", lambda store: ("one-key-for-all", 1))

    with use_user(ALICE):
        assert _ids(retrieve("ISO 27001", mode="lexical")) == ["cv.md#0"]
    with use_user(BOB):
        assert retrieve("ISO 27001", mode="lexical").hits == ()
        assert "Bob" in retrieve("tulips", mode="lexical").hits[0].text
    with use_user(ALICE):
        assert retrieve("tulips", mode="lexical").hits == ()


def test_concurrent_searches_of_two_users_stay_apart(two_users) -> None:
    def search(turn: int) -> str | None:
        user, own, foreign = (ALICE, "Alice", "Bob") if turn % 2 else (BOB, "Bob", "Alice")
        mode = MODES[turn % 3]
        with use_user(user):
            # "CV" and "Example" are in both users' documents, so every mode finds one.
            result = retrieve("CV Example", 5, mode=mode)
        texts = " ".join(hit.text for hit in result.hits)
        if foreign in texts or own not in texts:
            return f"turn {turn} ({mode}) as {own}: {texts!r}"
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        problems = [p for p in pool.map(search, range(96)) if p]

    assert problems == []


# ---------------------------------------------------------------- provider failures


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (_connection_error(), "ai_service_unavailable"),
        (_status_error(openai.RateLimitError, 429), "ai_rate_limited"),
        (_status_error(openai.AuthenticationError, 401), "ai_auth_failed"),
        (_status_error(openai.InternalServerError, 500), "ai_service_unavailable"),
        (httpx.ConnectTimeout("timed out"), "ai_service_unavailable"),
        (ConfigError("offline mode: no offline model"), "configuration_error"),
    ],
)
@pytest.mark.parametrize("mode", ["hybrid", "semantic"])
def test_embedding_failure_degrades_to_exact_words(store, embeddings, failure, code, mode) -> None:
    embeddings.failure = failure

    result = retrieve("ISO 27001", vectorstore=store, mode=mode)

    assert result.degraded is True
    assert (result.mode, result.mode_used) == (mode, "lexical")
    assert result.degraded_code == code
    assert result.degraded_message == DEGRADED_MESSAGE
    assert _ids(result) == ["dana_cv.md#0"]  # the exact-word hit is still returned
    assert result.hits[0].semantic_rank is None and result.hits[0].lexical_rank == 1


def test_degraded_search_is_visible_to_old_callers(store, embeddings) -> None:
    embeddings.failure = _connection_error()

    evidence = search_evidence("Node.js", 4, vectorstore=store)

    assert {e.chunk_id for e in evidence} == {"dana_cv.md#0", "project_harbour_readme.md#0"}
    assert evidence.degraded is True and evidence.degraded_message == DEGRADED_MESSAGE
    assert evidence.result.degraded_code == "ai_service_unavailable"


def test_degraded_search_with_no_exact_match_is_empty_but_flagged(store, embeddings) -> None:
    embeddings.failure = _connection_error()

    result = retrieve("people management experience", vectorstore=store)

    assert result.hits == () and result.degraded is True  # "nothing found" is not the whole truth


def test_failure_is_logged_without_the_query(store, embeddings, caplog) -> None:
    embeddings.failure = _connection_error()

    with caplog.at_level("WARNING", logger="app.rag.retriever"):
        retrieve("my secret salary expectation", vectorstore=store)

    assert "degraded" in caplog.text and "ai_service_unavailable" in caplog.text
    assert "salary" not in caplog.text


def test_lexical_mode_is_never_degraded(store, embeddings) -> None:
    embeddings.failure = _connection_error()

    result = retrieve("Node.js", vectorstore=store, mode="lexical")

    assert result.degraded is False and result.hits and embeddings.queries == 0


def test_recovery_after_the_provider_is_back(store, embeddings) -> None:
    embeddings.failure = _connection_error()
    assert retrieve("Node.js", vectorstore=store).degraded is True

    embeddings.failure = None
    result = retrieve("Node.js", vectorstore=store)
    assert result.degraded is False and result.mode_used == "hybrid"


def test_a_programming_error_is_not_hidden_as_degradation(store, embeddings) -> None:
    embeddings.failure = ZeroDivisionError("a bug, not an outage")

    with pytest.raises(ZeroDivisionError):
        retrieve("Node.js", vectorstore=store)


def test_missing_api_key_still_searches_by_exact_words(app_db, monkeypatch) -> None:
    """Without a key the knowledge base cannot be opened for embedding, but it can be read."""
    settings = retriever.get_settings()
    writable = make_vectorstore(KeywordEmbeddings(), settings.chroma_dir)
    ingest_file("cv.md", ALICE_CV, vectorstore=writable)

    def no_key():
        raise ConfigError("OPENROUTER_API_KEY is not set")

    monkeypatch.setattr(retriever, "get_vectorstore", no_key)

    result = retrieve("ISO 27001")
    assert _ids(result) == ["cv.md#0"]
    assert result.degraded is True and result.degraded_code == "configuration_error"

    plain = retrieve("ISO 27001", mode="lexical")
    assert _ids(plain) == ["cv.md#0"] and plain.degraded is False
