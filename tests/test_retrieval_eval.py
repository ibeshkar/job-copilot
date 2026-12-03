# What: tests for the retrieval evaluation (evals/retrieval/): the labelled set is valid, the
#       metrics are computed correctly, the stand-in embedding is deterministic, the runner
#       refuses a paid run without consent, artifacts are never overwritten, and the key facts
#       of the offline comparison still hold.
# Why: the comparison is the evidence for shipping hybrid search. If a change to the tokenizer,
#      the fusion or the chunking makes retrieval worse, the last group of tests fails in CI
#      instead of a user getting worse evidence.
# Used by: pytest. Offline: the "semantic" side is a hashed bag of words, not a real model.

import json
import math
import re
import shutil

import pytest

from app.rag.ingest import guess_doc_type, load_text, split_into_chunks
from evals.retrieval import run as runner
from evals.retrieval.dataset import (
    DATASET_DIR,
    NO_HIT_CATEGORIES,
    check_labels,
    load_dataset,
)
from evals.retrieval.embedding import (
    DIMENSIONS,
    STAND_IN_EMBEDDING_ID,
    StandInEmbeddings,
    _slot,
    embed,
)
from evals.retrieval.metrics import mean, ndcg_at_k, recall_at_k, reciprocal_rank

LABELLED = ("exact_token", "paraphrase", "keyword_bag", "cross_language", "distractor")
# Stated bounds of the offline comparison (docs/EVALUATION.md, "Retrieval").
MAX_LEXICAL_WRONG_HIT_RATE = 0.20  # no-evidence queries that still get a hit, exact-word search
MAX_FLOORED_WRONG_HIT_RATE = 0.25  # the same for hybrid with the trial floor
TOLERANCE = 0.05  # a cosine near-tie may fall differently on another platform


def _chunks() -> dict[str, str]:
    """The corpus chunked exactly as the app chunks an upload (no vector store needed)."""
    chunks = {}
    for name, data in load_dataset().documents:
        for chunk in split_into_chunks(load_text(name, data), name, guess_doc_type(name)):
            chunks[chunk.metadata["chunk_id"]] = chunk.page_content
    return chunks


@pytest.fixture(scope="module")
def comparison() -> runner.Comparison:
    """One offline run of the whole comparison, shared by the tests below (about a second)."""
    return runner.run_comparison(
        StandInEmbeddings(), embedding_id=STAND_IN_EMBEDDING_ID, embedding_kind="offline stand-in"
    )


# ---------------------------------------------------------------- the labelled set


def test_dataset_covers_every_kind_of_case() -> None:
    dataset = load_dataset()

    assert len(dataset.queries) >= 30
    assert set(dataset.categories) == {*LABELLED, *NO_HIT_CATEGORIES}
    for category in dataset.categories:
        assert len(dataset.in_category(category)) >= 5, category
    assert len({query.id for query in dataset.queries}) == len(dataset.queries)
    assert len({query.query for query in dataset.queries}) == len(dataset.queries)
    # Both directions of German ↔ English are present.
    cross = [query.query for query in dataset.in_category("cross_language")]
    assert any("ä" in q or "ö" in q or "Erfahrung" in q for q in cross)
    assert any(re.fullmatch(r"[a-zA-Z ]+", q) for q in cross)


def test_labels_match_the_chunks_the_app_really_stores() -> None:
    dataset, chunks = load_dataset(), _chunks()

    check_labels(dataset, chunks)  # every labelled chunk exists and contains its quote
    for query in dataset.queries:
        if query.category in NO_HIT_CATEGORIES:
            assert not query.relevant, query.id
        else:
            assert 1 <= len(query.relevant) <= runner.DEFAULT_K, query.id
    assert any(query.distractors for query in dataset.in_category("distractor"))


def test_corpus_is_marked_as_fictional() -> None:
    readme = (DATASET_DIR / "README.md").read_text()
    assert "made up" in readme and "not a real person" in readme
    for _name, data in load_dataset().documents:
        assert b"@example.com" in data or b"@" not in data  # no real mail addresses


def test_broken_labels_are_rejected(tmp_path) -> None:
    folder = tmp_path / "retrieval"
    shutil.copytree(DATASET_DIR, folder)
    path = folder / "queries.json"
    data = json.loads(path.read_text())

    # A label whose quote is not in the chunk (what a change of the chunking would cause).
    data["queries"][0]["relevant"][0]["quote"] = "words that are not in the chunk"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="does not contain its quote"):
        check_labels(load_dataset(folder), _chunks())

    data["queries"][0]["relevant"][0] = {"chunk_id": "missing.md#7", "quote": "x"}
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="no chunk"):
        check_labels(load_dataset(folder), _chunks())

    # A "nothing should be found" query must not name evidence.
    nothing = next(q for q in data["queries"] if q["category"] == "no_evidence")
    nothing["relevant"] = [{"chunk_id": "application_notes.md#1", "quote": "Kranich"}]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="labels do not fit"):
        load_dataset(folder)


# ---------------------------------------------------------------- metrics


def test_recall_at_k() -> None:
    assert recall_at_k(["a", "x", "b"], {"a", "b"}, 3) == 1.0
    assert recall_at_k(["a", "x", "b"], {"a", "b"}, 2) == 0.5
    assert recall_at_k([], {"a"}, 5) == 0.0
    with pytest.raises(ValueError):
        recall_at_k(["a"], set(), 5)


def test_reciprocal_rank() -> None:
    assert reciprocal_rank(["a", "b"], {"a"}, 5) == 1.0
    assert reciprocal_rank(["x", "y", "a"], {"a", "b"}, 5) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x", "y", "a"], {"a"}, 2) == 0.0  # outside the first k
    assert reciprocal_rank([], {"a"}, 5) == 0.0


def test_ndcg_at_k() -> None:
    assert ndcg_at_k(["a", "b", "x"], {"a", "b"}, 3) == pytest.approx(1.0)
    assert ndcg_at_k(["x", "y"], {"a"}, 2) == 0.0
    # One relevant chunk at position 2: 1/log2(3) against an ideal of 1/log2(2).
    assert ndcg_at_k(["x", "a"], {"a"}, 5) == pytest.approx(1 / math.log2(3))
    # Two relevant chunks at positions 1 and 3 against the ideal positions 1 and 2.
    expected = (1 + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    assert ndcg_at_k(["a", "x", "b"], {"a", "b"}, 3) == pytest.approx(expected)
    # More relevant chunks than k: the ideal list holds k of them, so 1.0 stays reachable.
    assert ndcg_at_k(["a", "b"], {"a", "b", "c"}, 2) == pytest.approx(1.0)


def test_mean_of_nothing_is_not_zero() -> None:
    assert mean([]) is None
    assert mean([0.5, 1.0]) == 0.75


# ---------------------------------------------------------------- the stand-in embedding


def test_stand_in_embedding_is_deterministic_and_normalised() -> None:
    vector = embed("Python and SQL")

    assert len(vector) == DIMENSIONS == 512
    assert sum(value * value for value in vector) == pytest.approx(1.0)
    assert vector == embed("Python and SQL") == StandInEmbeddings().embed_query("Python and SQL")
    assert StandInEmbeddings().embed_documents(["a b", "Python and SQL"])[1] == vector
    # Fixed positions: hashlib, not Python's per-process hash(). The same on every machine.
    assert _slot("w:python") == (97, -1.0) and _slot("g:^py") == (425, 1.0)
    assert vector[97] == pytest.approx(-0.6999, abs=1e-4)
    assert sum(value * value for value in embed("")) == pytest.approx(1.0)  # still searchable


def test_stand_in_embedding_is_only_a_bag_of_words() -> None:
    """What it can and cannot do, so nobody reads its numbers as a semantic result."""

    def cosine(a: str, b: str) -> float:
        return sum(x * y for x, y in zip(embed(a), embed(b), strict=True))

    assert cosine("Kubernetes cluster", "Kubernetes cluster") == pytest.approx(1.0)
    assert abs(cosine("people management", "led a team of six")) < 0.1  # no synonyms
    assert abs(cosine("driving licence", "Führerschein")) < 0.1  # no second language
    assert "stand-in" in STAND_IN_EMBEDDING_ID


# ---------------------------------------------------------------- the runner


def test_live_run_is_refused_without_consent(monkeypatch, capsys) -> None:
    monkeypatch.setattr(runner, "_embeddings_for", lambda choice: pytest.fail("must not start"))
    monkeypatch.setattr(runner, "run_comparison", lambda *a, **k: pytest.fail("must not run"))

    assert runner.main(["--embeddings", "live"]) == 2

    message = capsys.readouterr().err
    assert "--i-accept-cost" in message and "Nothing was sent" in message


def test_live_run_needs_a_key_and_no_offline_mode(monkeypatch) -> None:
    from app.config import get_settings

    for update in ({"offline_mode": True}, {"openrouter_api_key": None}):
        settings = get_settings().model_copy(update=update)
        monkeypatch.setattr("app.config.get_settings", lambda s=settings: s)
        with pytest.raises(SystemExit):
            runner._embeddings_for("live")


def test_offline_choice_is_the_stand_in() -> None:
    embeddings, embedding_id, kind, live = runner._embeddings_for("offline")

    assert isinstance(embeddings, StandInEmbeddings)
    assert (embedding_id, kind, live) == (STAND_IN_EMBEDDING_ID, "offline stand-in", False)
    assert runner.parse_args([]).embeddings == "offline"


def test_runner_embeds_every_text_once(comparison) -> None:
    assert comparison.texts_embedded == comparison.chunks + comparison.queries
    assert comparison.queries == len(load_dataset().queries) >= 30
    assert comparison.chunks == len(_chunks())
    assert set(comparison.arms) == {
        "semantic",
        "lexical",
        "hybrid",
        "semantic_floor",
        "hybrid_floor",
    }


def test_runner_refuses_numbers_from_a_failing_provider() -> None:
    class Failing(StandInEmbeddings):
        def embed_query(self, text: str) -> list[float]:
            raise ConnectionError("provider down")

    with pytest.raises(RuntimeError, match="embedding provider failed"):
        runner.run_comparison(Failing(), embedding_id="x", embedding_kind="offline stand-in")


def test_tables_say_what_was_measured(comparison) -> None:
    text = runner.render_tables(comparison)

    assert "NOT a real embedding model" in text and STAND_IN_EMBEDDING_ID in text
    assert f"{comparison.queries} queries over {comparison.chunks} chunks" in text
    for arm in comparison.arms.values():
        assert arm.label in text
    assert "recall@5" in text and "MRR" in text and "nDCG@5" in text
    assert "Wrong hit: no_evidence" in text


def _write(comparison: runner.Comparison, folder) -> object:
    return runner.write_artifact(
        comparison,
        results_dir=folder,
        started_at="2026-12-02 09:30",
        release="2026-12-01.1+36f94205",
        slug="offline",
        code_revision="abc1234-dirty",
    )


def test_artifact_records_the_configuration_and_is_never_overwritten(comparison, tmp_path) -> None:
    first = _write(comparison, tmp_path)
    second = _write(comparison, tmp_path)

    name = "2026-12-02_0930_prompt-2026-12-01.1+36f94205_retrieval-offline_mocked.json"
    assert first.name == name
    assert second.name == name.replace(".json", "-2.json") and first.read_text()
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted([first.name, second.name])

    data = json.loads(first.read_text())
    # The fields every artifact in evals/results/ carries (see tests/test_evals.py).
    assert (
        data["artifact"] == first.name and json.loads(second.read_text())["artifact"] == second.name
    )
    assert (data["mode"], data["parts"], data["kind"]) == ("mocked", ["retrieval"], "retrieval")
    assert data["prompt_version"] == "2026-12-01.1+36f94205"
    assert data["app_model"] == STAND_IN_EMBEDDING_ID and data["code_revision"] == "abc1234-dirty"
    measured = data["retrieval"]
    assert measured["embedding_kind"] == "offline stand-in" and measured["live"] is False
    assert (measured["k"], measured["queries"]) == (5, comparison.queries)
    assert measured["queries_by_category"]["no_evidence"] >= 5
    hybrid = measured["arms"]["hybrid"]
    assert hybrid["mode"] == "hybrid" and hybrid["min_lexical_coverage"] == 0.5
    assert hybrid["overall"]["recall"] == comparison.arms["hybrid"].overall.recall
    assert len(hybrid["outcomes"]) == comparison.queries  # every query's hits are kept


def test_a_live_artifact_is_named_live(comparison, tmp_path) -> None:
    from dataclasses import replace

    live = replace(comparison, live=True, embedding_kind="live", embedding_id="some/model")
    path = runner.write_artifact(
        live,
        results_dir=tmp_path,
        started_at="2026-12-02 09:30",
        release="r1",
        slug="live",
        code_revision=None,
    )

    assert path.name == "2026-12-02_0930_prompt-r1_retrieval-live.json"
    assert json.loads(path.read_text())["mode"] == "live"


def test_command_line_run_prints_the_table_and_writes_one_artifact(
    tmp_path, monkeypatch, capsys
) -> None:
    import os

    monkeypatch.setenv("RUNTIME_DIR", os.environ["RUNTIME_DIR"])  # main() changes it: restore

    assert runner.main(["--embeddings", "offline", "--results-dir", str(tmp_path)]) == 0

    output = capsys.readouterr().out
    assert "hybrid (RRF of both), the default" in output and "no real embedding model" in output
    files = list(tmp_path.iterdir())
    assert len(files) == 1 and files[0].name.endswith("_retrieval-offline_mocked.json")
    assert "offline" in files[0].name  # CI uploads evals/results/*offline*

    assert runner.main(["--no-artifact", "--results-dir", str(tmp_path)]) == 0
    assert len(list(tmp_path.iterdir())) == 1


# ---------------------------------------------------------------- key facts (regression)


def test_exact_tokens_are_found_by_exact_words_and_by_hybrid(comparison) -> None:
    semantic, lexical, hybrid = (
        comparison.arms[name].by_category["exact_token"]
        for name in ("semantic", "lexical", "hybrid")
    )

    assert lexical.recall == 1.0 and lexical.mrr == 1.0  # pure Python: exact on every platform
    assert hybrid.recall >= semantic.recall - 1e-9
    assert hybrid.recall >= 1.0 - TOLERANCE
    assert hybrid.mrr >= semantic.mrr - 1e-9 and hybrid.mrr >= 1.0 - TOLERANCE


def test_hybrid_is_not_worse_than_the_previous_search(comparison) -> None:
    semantic, hybrid = comparison.arms["semantic"], comparison.arms["hybrid"]

    assert hybrid.overall.recall >= semantic.overall.recall - 0.02
    assert hybrid.overall.ndcg >= semantic.overall.ndcg - 0.02
    for category in LABELLED:
        assert (
            hybrid.by_category[category].recall >= semantic.by_category[category].recall - TOLERANCE
        ), category
    # It returns a wrong hit no more often than the search it replaced.
    for category in NO_HIT_CATEGORIES:
        assert hybrid.no_hit[category].false_positives <= semantic.no_hit[category].false_positives


def test_no_evidence_wrong_hit_rates_stay_within_the_stated_bounds(comparison) -> None:
    arms = comparison.arms
    lexical = arms["lexical"].no_hit["no_evidence"]

    assert lexical.queries >= 10
    assert lexical.false_positive_rate <= MAX_LEXICAL_WRONG_HIT_RATE
    assert (
        arms["hybrid_floor"].no_hit["no_evidence"].false_positive_rate <= MAX_FLOORED_WRONG_HIT_RATE
    )
    # Known and documented: without a floor the embedding search returns its nearest chunks
    # however weak, so the default hybrid search is no stricter than the search it replaced.
    # The exact-word search and a calibrated floor are what say "nothing found".
    assert lexical.false_positives < arms["semantic"].no_hit["no_evidence"].false_positives
    assert (
        arms["hybrid_floor"].no_hit["no_evidence"].false_positives
        < arms["hybrid"].no_hit["no_evidence"].false_positives
    )


def test_exact_word_search_does_not_rank_a_distractor_first(comparison) -> None:
    lexical = comparison.arms["lexical"]

    assert lexical.distractor_queries >= 8
    assert lexical.distractor_first_rate <= 0.10


def test_the_comparison_is_repeatable(comparison) -> None:
    again = runner.run_comparison(
        StandInEmbeddings(), embedding_id=STAND_IN_EMBEDDING_ID, embedding_kind="offline stand-in"
    )

    for name, arm in comparison.arms.items():
        assert [o.hits for o in arm.outcomes] == [o.hits for o in again.arms[name].outcomes], name


def test_committed_artifact_matches_the_code(comparison) -> None:
    """The numbers quoted in docs/EVALUATION.md come from a committed artifact. If retrieval
    changes, run `uv run python -m evals.retrieval.run --embeddings offline` again, commit the
    new artifact and update the doc."""
    artifacts = sorted(runner.RESULTS_DIR.glob("*_retrieval-offline_mocked*.json"))
    assert artifacts, "no committed offline retrieval artifact in evals/results/"
    doc = (runner.ROOT / "docs" / "EVALUATION.md").read_text()
    quoted = [path for path in artifacts if path.name in doc]
    assert quoted, "docs/EVALUATION.md names no committed offline retrieval artifact"
    measured = json.loads(quoted[-1].read_text())["retrieval"]

    assert measured["dataset_version"] == comparison.dataset_version
    assert (measured["queries"], measured["chunks"], measured["k"]) == (
        comparison.queries,
        comparison.chunks,
        comparison.k,
    )
    # The exact-word arm is pure Python and must match exactly.
    lexical = measured["arms"]["lexical"]
    assert [o["hits"] for o in lexical["outcomes"]] == [
        o.hits for o in comparison.arms["lexical"].outcomes
    ]
    # The arms that use cosine search may differ by a near-tie between platforms.
    for name in ("semantic", "hybrid", "semantic_floor", "hybrid_floor"):
        for metric in ("recall", "mrr", "ndcg"):
            now = getattr(comparison.arms[name].overall, metric)
            assert measured["arms"][name]["overall"][metric] == pytest.approx(now, abs=TOLERANCE)
