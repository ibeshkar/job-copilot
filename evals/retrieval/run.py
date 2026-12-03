# What: compares the three evidence searches (exact words, embeddings, hybrid) on the labelled
#       set in data/fixtures/evals/retrieval/: recall@k, MRR, nDCG@k, and how often a query
#       that nothing supports still gets a hit. Prints a table and writes a dated artifact to
#       evals/results/ that later runs never overwrite.
# Why: hybrid search replaced the embedding-only search; this is the measurement behind that
#      decision and the regression test that guards it. The default run is offline and free:
#      it uses a deterministic stand-in embedding, so its "semantic" numbers describe the
#      pipeline, not a real embedding model. `--embeddings live` measures the real model and
#      refuses to start without `--i-accept-cost`.
# Used by: developers and CI, from the project root:
#     uv run python -m evals.retrieval.run --embeddings offline
#     uv run python -m evals.retrieval.run --embeddings app-offline      # app/offline provider
#     uv run python -m evals.retrieval.run --embeddings live --i-accept-cost
#     tests/test_retrieval_eval.py calls `run_comparison` directly (no artifact is written).

import argparse
import os
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from evals.artifacts import artifact_name, code_revision, prompt_configuration, write_new
from evals.retrieval.dataset import (
    NO_HIT_CATEGORIES,
    LabelledQuery,
    RetrievalDataset,
    check_labels,
    load_dataset,
)
from evals.retrieval.metrics import mean, ndcg_at_k, recall_at_k, reciprocal_rank

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "evals" / "results"
DEFAULT_K = 5
EMBEDDING_CHOICES = ("offline", "app-offline", "live")

COST_REFUSAL = (
    "--embeddings live calls the real embedding model through OpenRouter and costs money "
    "(about 120 short texts, a fraction of a cent with text-embedding-3-small). "
    "Nothing was sent. Repeat the command with --i-accept-cost to run it."
)


@dataclass(frozen=True)
class Arm:
    """One search configuration that is measured."""

    name: str
    mode: str  # "semantic", "lexical" or "hybrid" (app.rag.hybrid.RetrievalMode)
    label: str
    semantic_floor: bool = False  # True: embedding hits below the trial floor are dropped


# The first three arms are the app's three retrieval modes with the settings it ships with.
# "semantic" is also the search as it was before hybrid search: embeddings only, always the
# k nearest chunks. The two "+ floor" arms repeat semantic and hybrid with a floor on the
# embedding relevance, so the price and the benefit of such a floor can be read off.
ARMS = (
    Arm("semantic", "semantic", "semantic only (the previous search)"),
    Arm("lexical", "lexical", "lexical only (BM25)"),
    Arm("hybrid", "hybrid", "hybrid (RRF of both), the default"),
    Arm("semantic_floor", "semantic", "semantic only + floor", True),
    Arm("hybrid_floor", "hybrid", "hybrid + floor", True),
)
# The floor of the "+ floor" arms unless --semantic-floor says otherwise. An example value:
# it is not calibrated for any embedding model.
TRIAL_SEMANTIC_FLOOR = 0.15


@dataclass
class Scores:
    """Mean ranking quality over the queries that have labelled evidence."""

    queries: int
    recall: float | None
    mrr: float | None
    ndcg: float | None


@dataclass
class NoHitScores:
    """Behaviour on queries whose right answer is "nothing"."""

    queries: int
    false_positives: int  # queries that returned at least one chunk
    false_positive_rate: float | None
    mean_hits: float | None  # chunks returned per query, on average


@dataclass
class QueryOutcome:
    id: str
    category: str
    hits: list[str]  # chunk ids, best first
    recall: float | None = None  # None for queries without labelled evidence
    reciprocal_rank: float | None = None
    ndcg: float | None = None
    distractor_first: bool | None = None  # None: the query names no distractor


@dataclass
class ArmResult:
    name: str
    label: str
    mode: str
    min_semantic_relevance: float
    min_lexical_coverage: float
    overall: Scores
    by_category: dict[str, Scores]
    no_hit: dict[str, NoHitScores]
    distractor_queries: int
    distractor_first_rate: float | None  # a labelled distractor ranks above all evidence
    mean_latency_ms: float  # per query on this machine, embedding included; not a benchmark
    outcomes: list[QueryOutcome] = field(default_factory=list)


@dataclass
class Comparison:
    """Everything one run measured, and the configuration that produced it."""

    embedding_id: str
    embedding_kind: str  # "offline stand-in", "app offline provider" or "live"
    live: bool
    k: int
    dataset_version: int
    documents: int
    chunks: int
    queries: int
    queries_by_category: dict[str, int]
    texts_embedded: int
    arms: dict[str, ArmResult]
    # Cosine relevance in the "semantic" arm: of the labelled evidence it found, and of its
    # best hit for queries that nothing supports. A floor only works if these two are apart.
    semantic_relevance_of_evidence: dict[str, float | None] = field(default_factory=dict)
    semantic_relevance_of_best_wrong_hit: dict[str, float | None] = field(default_factory=dict)


def default_thresholds() -> tuple[float, float]:
    """(semantic relevance floor, lexical coverage floor) the app ships with: the code
    defaults, whatever `.env` says."""
    from app.config import Settings

    fields = Settings.model_fields
    return (
        fields["retrieval_min_semantic_relevance"].default,
        fields["retrieval_min_lexical_coverage"].default,
    )


def _counting_cache(embeddings: Any) -> Any:
    """Wrap an embedding model so every text is embedded once and the calls are counted."""
    from langchain_core.embeddings import Embeddings

    class CountingCache(Embeddings):
        def __init__(self) -> None:
            self._known: dict[str, list[float]] = {}
            self.texts_embedded = 0

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            new = [text for text in dict.fromkeys(texts) if text not in self._known]
            if new:
                self.texts_embedded += len(new)
                self._known.update(zip(new, embeddings.embed_documents(new), strict=True))
            return [self._known[text] for text in texts]

        def embed_query(self, text: str) -> list[float]:
            if text not in self._known:
                self.texts_embedded += 1
                self._known[text] = embeddings.embed_query(text)
            return self._known[text]

    return CountingCache()


def _summary(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"count": 0, "min": None, "median": None, "max": None}
    return {
        "count": len(values),
        "min": round(min(values), 4),
        "median": round(statistics.median(values), 4),
        "max": round(max(values), 4),
    }


def _scores(outcomes: list[QueryOutcome]) -> Scores:
    labelled = [o for o in outcomes if o.recall is not None]
    return Scores(
        queries=len(labelled),
        recall=mean([o.recall for o in labelled]),
        mrr=mean([o.reciprocal_rank for o in labelled]),
        ndcg=mean([o.ndcg for o in labelled]),
    )


def _no_hit_scores(outcomes: list[QueryOutcome]) -> NoHitScores:
    wrong = sum(1 for o in outcomes if o.hits)
    return NoHitScores(
        queries=len(outcomes),
        false_positives=wrong,
        false_positive_rate=wrong / len(outcomes) if outcomes else None,
        mean_hits=mean([float(len(o.hits)) for o in outcomes]),
    )


def _outcome(query: LabelledQuery, hits: list[str], k: int) -> QueryOutcome:
    outcome = QueryOutcome(id=query.id, category=query.category, hits=hits)
    relevant = query.relevant_ids
    if relevant:
        outcome.recall = recall_at_k(hits, relevant, k)
        outcome.reciprocal_rank = reciprocal_rank(hits, relevant, k)
        outcome.ndcg = ndcg_at_k(hits, relevant, k)
        if query.distractor_ids:
            first_good = next((i for i, cid in enumerate(hits) if cid in relevant), len(hits))
            outcome.distractor_first = any(cid in query.distractor_ids for cid in hits[:first_good])
    return outcome


def _measure_arm(
    arm: Arm,
    dataset: RetrievalDataset,
    store: Any,
    k: int,
    floor: float,
    min_lexical_coverage: float,
) -> tuple[ArmResult, list[Any]]:
    """Run every query through one search configuration (`floor`: on the embedding hits)."""
    from app.rag.retriever import retrieve

    outcomes, results, seconds = [], [], 0.0
    for query in dataset.queries:
        started = time.perf_counter()
        result = retrieve(
            query.query,
            k,
            vectorstore=store,
            mode=arm.mode,
            min_semantic_relevance=floor,
            min_lexical_coverage=min_lexical_coverage,
        )
        seconds += time.perf_counter() - started
        if result.degraded or result.mode_used != arm.mode:
            # A provider failure in the middle of a run would be recorded as a quality number.
            raise RuntimeError(
                f"Query {query.id} ran as {result.mode_used!r} instead of {arm.mode!r} "
                f"({result.degraded_code}): the embedding provider failed. No numbers kept."
            )
        results.append(result)
        outcomes.append(_outcome(query, [hit.chunk_id for hit in result.hits], k))

    with_distractors = [o for o in outcomes if o.distractor_first is not None]
    arm_result = ArmResult(
        name=arm.name,
        label=arm.label,
        mode=arm.mode,
        min_semantic_relevance=floor,
        min_lexical_coverage=min_lexical_coverage,
        overall=_scores(outcomes),
        by_category={
            category: _scores([o for o in outcomes if o.category == category])
            for category in dataset.categories
            if category not in NO_HIT_CATEGORIES
        },
        no_hit={
            category: _no_hit_scores([o for o in outcomes if o.category == category])
            for category in NO_HIT_CATEGORIES
        },
        distractor_queries=len(with_distractors),
        distractor_first_rate=mean([float(o.distractor_first) for o in with_distractors]),
        mean_latency_ms=1000.0 * seconds / len(dataset.queries),
        outcomes=outcomes,
    )
    return arm_result, results


def run_comparison(
    embeddings: Any,
    *,
    embedding_id: str,
    embedding_kind: str,
    live: bool = False,
    k: int = DEFAULT_K,
    semantic_floor: float = TRIAL_SEMANTIC_FLOOR,
    min_lexical_coverage: float | None = None,
    dataset: RetrievalDataset | None = None,
) -> Comparison:
    """Index the fictional documents with `embeddings` and measure every arm.

    Args:
        embeddings: any LangChain `Embeddings` object (the stand-in, the app's offline
            provider, or the real model). Every text is embedded once.
        embedding_id: recorded in the result, e.g. "openai/text-embedding-3-small".
        embedding_kind: "offline stand-in", "app offline provider" or "live".
        live: True if `embeddings` calls a real provider.
        k: results per query; also the k of recall@k and nDCG@k.
        semantic_floor: the embedding relevance floor of the two "+ floor" arms. The other
            arms use the app's default (no floor).
        min_lexical_coverage: floor of the exact-word search; defaults to the app's default.
        dataset: defaults to the committed set.

    Returns:
        The comparison. Nothing is written to disk except a temporary Chroma folder.

    Raises:
        ValueError: a label no longer matches the chunks (the chunking changed).
        RuntimeError: the embedding provider failed during the run.
    """
    from app.rag.ingest import guess_doc_type, ingest_file, make_vectorstore
    from app.rag.lexical import INDEX_CACHE, collection_key

    dataset = dataset or load_dataset()
    default_semantic, default_lexical = default_thresholds()
    if min_lexical_coverage is None:
        min_lexical_coverage = default_lexical
    counted = _counting_cache(embeddings)

    with tempfile.TemporaryDirectory(
        prefix="job-copilot-retrieval-eval-", ignore_cleanup_errors=True
    ) as folder:
        store = make_vectorstore(counted, Path(folder) / "chroma")
        for name, data in dataset.documents:
            ingest_file(name, data, doc_type=guess_doc_type(name), vectorstore=store)
        stored = store.get(include=["documents", "metadatas"])
        chunks = {
            metadata["chunk_id"]: text
            for text, metadata in zip(stored["documents"], stored["metadatas"], strict=True)
        }
        check_labels(dataset, chunks)

        arms, raw = {}, {}
        for arm in ARMS:
            floor = semantic_floor if arm.semantic_floor else default_semantic
            arms[arm.name], raw[arm.name] = _measure_arm(
                arm, dataset, store, k, floor, min_lexical_coverage
            )
        INDEX_CACHE.forget(collection_key(store))  # the temporary knowledge base is gone

    evidence_scores, wrong_scores = [], []
    for query, result in zip(dataset.queries, raw["semantic"], strict=True):
        if query.relevant_ids:
            evidence_scores += [
                hit.semantic_relevance for hit in result.hits if hit.chunk_id in query.relevant_ids
            ]
        elif result.hits:
            wrong_scores.append(result.hits[0].semantic_relevance)

    return Comparison(
        embedding_id=embedding_id,
        embedding_kind=embedding_kind,
        live=live,
        k=k,
        dataset_version=dataset.version,
        documents=len(dataset.documents),
        chunks=len(chunks),
        queries=len(dataset.queries),
        queries_by_category={c: len(dataset.in_category(c)) for c in dataset.categories},
        texts_embedded=counted.texts_embedded,
        arms=arms,
        semantic_relevance_of_evidence=_summary(evidence_scores),
        semantic_relevance_of_best_wrong_hit=_summary(wrong_scores),
    )


# ---------------------------------------------------------------- report


def _fmt(value: float | None) -> str:
    return "–" if value is None else f"{value:.2f}"


def _rate(scores: NoHitScores) -> str:
    if scores.false_positive_rate is None:
        return "–"
    return f"{scores.false_positive_rate:.0%} ({scores.false_positives}/{scores.queries})"


def render_tables(comparison: Comparison) -> str:
    """The comparison as Markdown tables (printed by the runner, pasted into the docs)."""
    k = comparison.k
    counts = comparison.queries_by_category
    labelled = [c for c in counts if c not in NO_HIT_CATEGORIES]
    stand_in = "" if comparison.live else " (NOT a real embedding model)"
    arms = list(comparison.arms.values())
    lines = [
        f"Embedding: `{comparison.embedding_id}`, {comparison.embedding_kind}{stand_in}. "
        f"{comparison.queries} queries over {comparison.chunks} chunks of "
        f"{comparison.documents} fictional documents, k = {k}.",
        "",
        f"All {arms[0].overall.queries} queries that have labelled evidence:",
        "",
        f"| Search | recall@{k} | MRR | nDCG@{k} |",
        "|---|---|---|---|",
    ]
    for arm in arms:
        overall = arm.overall
        lines.append(
            f"| {arm.label} | {_fmt(overall.recall)} | {_fmt(overall.mrr)} | {_fmt(overall.ndcg)} |"
        )
    lines += [
        "",
        f"By kind of query, recall@{k} / MRR (number of queries in brackets):",
        "",
        "| Search | " + " | ".join(f"{c} ({counts[c]})" for c in labelled) + " |",
        "|---|" + "---|" * len(labelled),
    ]
    for arm in arms:
        cells = [
            f"{_fmt(arm.by_category[c].recall)} / {_fmt(arm.by_category[c].mrr)}" for c in labelled
        ]
        lines.append(f"| {arm.label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Queries whose right answer is no hit, and distractors:",
        "",
        "| Search | Floors (semantic relevance / lexical coverage) | "
        + " | ".join(f"Wrong hit: {c} ({counts[c]})" for c in NO_HIT_CATEGORIES)
        + " | Distractor ranked above the evidence |",
        "|---|---|" + "---|" * len(NO_HIT_CATEGORIES) + "---|",
    ]
    for arm in arms:
        floors = {
            "semantic": f"{arm.min_semantic_relevance:.2f} / –",
            "lexical": f"– / {arm.min_lexical_coverage:.2f}",
            "hybrid": f"{arm.min_semantic_relevance:.2f} / {arm.min_lexical_coverage:.2f}",
        }[arm.mode]
        distractor = (
            "–"
            if arm.distractor_first_rate is None
            else f"{arm.distractor_first_rate:.0%} of {arm.distractor_queries}"
        )
        lines.append(
            f"| {arm.label} | {floors} | "
            + " | ".join(_rate(arm.no_hit[c]) for c in NO_HIT_CATEGORIES)
            + f" | {distractor} |"
        )
    return "\n".join(lines)


def write_artifact(
    comparison: Comparison,
    *,
    results_dir: Path,
    started_at: str,
    release: str,
    slug: str,
    code_revision: str | None,
    prompt_versions: dict[str, str] | None = None,
) -> Path:
    """Save the comparison as a new JSON file; an existing file is never replaced.

    Name and top-level fields follow the other artifacts in evals/results/ (evals/artifacts.py,
    evals/report.py): `prompt_version`, `mode`, `app_model`, `parts`, `artifact`,
    `code_revision`. `mode` is "mocked" unless the real embedding model was called.
    Example name: "2026-12-02_0930_prompt-2026-12-01.1+36f94205_retrieval-offline_mocked.json".
    """
    mode = "live" if comparison.live else "mocked"
    data = {
        "schema": 2,
        "kind": "retrieval",
        "parts": ["retrieval"],
        "started_at": started_at,
        "mode": mode,
        "app_model": comparison.embedding_id,  # the model this evaluation exercises
        "prompt_version": release,  # the code's prompt release; retrieval renders no prompt
        "prompt_versions": prompt_versions,
        "code_revision": code_revision,
        "retrieval": asdict(comparison),
    }
    name = artifact_name(started_at, release, f"retrieval-{slug}", mode)
    return write_new(results_dir, name, data)


# ---------------------------------------------------------------- command line


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare exact-word, embedding and hybrid evidence search on labelled cases."
    )
    parser.add_argument(
        "--embeddings",
        choices=EMBEDDING_CHOICES,
        default="offline",
        help="offline: deterministic stand-in (free, not a semantic model); app-offline: the "
        "app's offline provider; live: the real embedding model (needs --i-accept-cost)",
    )
    parser.add_argument(
        "--i-accept-cost",
        action="store_true",
        help="required for --embeddings live: the run calls the paid embedding model",
    )
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="results per query")
    parser.add_argument(
        "--semantic-floor",
        type=float,
        default=TRIAL_SEMANTIC_FLOOR,
        help="embedding relevance floor of the two '+ floor' rows (a trial value)",
    )
    parser.add_argument(
        "--min-lexical-coverage",
        type=float,
        default=None,
        help="coverage floor of the exact-word search (default: the app's setting)",
    )
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--no-artifact", action="store_true", help="print only, write no file")
    parser.add_argument("--misses", action="store_true", help="list the queries hybrid missed")
    return parser.parse_args(argv)


def _embeddings_for(choice: str) -> tuple[Any, str, str, bool]:
    """(embedding object, its id, its kind, whether it calls a real provider).

    Raises:
        SystemExit: the choice can't be used in this environment (message says why).
    """
    if choice == "offline":
        from evals.retrieval.embedding import STAND_IN_EMBEDDING_ID, StandInEmbeddings

        return StandInEmbeddings(), STAND_IN_EMBEDDING_ID, "offline stand-in", False
    if choice == "app-offline":
        try:
            from app.offline.embeddings import OFFLINE_EMBEDDING_ID, OfflineEmbeddings
        except ImportError as exc:
            raise SystemExit(
                f"The app's offline embedding provider is not available: {exc}"
            ) from exc
        return OfflineEmbeddings(), OFFLINE_EMBEDDING_ID, "app offline provider", False

    from app.agent.llm import get_embeddings
    from app.config import get_settings

    settings = get_settings()
    if settings.offline_mode:
        raise SystemExit("JOBCOPILOT_OFFLINE is on: there is no live embedding model to measure.")
    if not settings.has_llm_key:
        raise SystemExit("OPENROUTER_API_KEY is not set in .env; a live run needs it.")
    return get_embeddings(settings), settings.embedding_model, "live", True


def _print_misses(comparison: Comparison, dataset: RetrievalDataset) -> None:
    by_id = {query.id: query for query in dataset.queries}
    print("\nQueries where hybrid did not return what the labels expect:")
    for outcome in comparison.arms["hybrid"].outcomes:
        expected_nothing = outcome.recall is None
        if (expected_nothing and outcome.hits) or (not expected_nothing and outcome.recall < 1.0):
            query = by_id[outcome.id]
            print(f"  {outcome.id} [{outcome.category}] {query.query!r} → {outcome.hits}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.embeddings == "live" and not args.i_accept_cost:
        print(COST_REFUSAL, file=sys.stderr)
        return 2

    # Must happen before importing `app`: logs and settings go to a temp folder, so the
    # evaluation never touches the user's real data in data/runtime/.
    os.environ["RUNTIME_DIR"] = tempfile.mkdtemp(prefix="job-copilot-retrieval-eval-")
    os.environ["STARTUP_KEY_CHECK"] = "false"
    os.environ["LANGSMITH_TRACING"] = "false"

    embeddings, embedding_id, kind, live = _embeddings_for(args.embeddings)
    dataset = load_dataset()
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    comparison = run_comparison(
        embeddings,
        embedding_id=embedding_id,
        embedding_kind=kind,
        live=live,
        k=args.k,
        semantic_floor=args.semantic_floor,
        min_lexical_coverage=args.min_lexical_coverage,
        dataset=dataset,
    )
    print(render_tables(comparison))
    print(
        f"\nSemantic relevance of labelled evidence the embedding search found: "
        f"{comparison.semantic_relevance_of_evidence}\n"
        f"Semantic relevance of its best hit when nothing is relevant: "
        f"{comparison.semantic_relevance_of_best_wrong_hit}"
    )
    if not live:
        print(
            "\nNOTE: no real embedding model was called. The semantic rows describe a hashed "
            "bag of words; whether hybrid beats real semantic search on paraphrases and across "
            "languages is only measured by --embeddings live."
        )
    if args.misses:
        _print_misses(comparison, dataset)
    if not args.no_artifact:
        prompts = prompt_configuration()
        path = write_artifact(
            comparison,
            results_dir=args.results_dir,
            started_at=started_at,
            release=prompts["prompt_version"],
            slug=args.embeddings,
            code_revision=code_revision(),
            prompt_versions=prompts["prompt_versions"],
        )
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(f"\nArtifact written to {shown}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
