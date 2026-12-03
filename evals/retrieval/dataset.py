# What: loads the labelled retrieval set: the fictional documents of one user and, per query,
#       the chunk ids that are real evidence for it (each with a quote that must be in the
#       chunk), plus chunks that only look relevant ("distractors").
# Why: a label that points at "cv.md#3" is only right while chunk 3 holds the same text.
#      `check_labels` proves that against the chunks as the app really stores them, so a change
#      to the chunking fails loudly instead of quietly changing what the numbers mean.
# Used by: evals/retrieval/run.py, tests/test_retrieval_eval.py.

import json
from dataclasses import dataclass, field
from pathlib import Path

DATASET_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "evals" / "retrieval"

# Categories whose queries have no supporting chunk: the right result is an empty list.
NO_HIT_CATEGORIES = ("no_evidence", "mentioned_not_held")


@dataclass(frozen=True)
class Label:
    """One chunk named by a query, and the words in it that justify the label."""

    chunk_id: str
    quote: str


@dataclass(frozen=True)
class LabelledQuery:
    id: str
    category: str
    query: str
    relevant: tuple[Label, ...] = ()
    distractors: tuple[Label, ...] = ()
    note: str = ""

    @property
    def relevant_ids(self) -> frozenset[str]:
        return frozenset(label.chunk_id for label in self.relevant)

    @property
    def distractor_ids(self) -> frozenset[str]:
        return frozenset(label.chunk_id for label in self.distractors)


@dataclass(frozen=True)
class RetrievalDataset:
    version: int
    documents: tuple[tuple[str, bytes], ...]  # (file name, content), sorted by name
    queries: tuple[LabelledQuery, ...]
    categories: dict[str, str] = field(default_factory=dict)  # name → what it tests

    def in_category(self, category: str) -> list[LabelledQuery]:
        return [query for query in self.queries if query.category == category]


def _labels(items: list[dict]) -> tuple[Label, ...]:
    return tuple(Label(chunk_id=item["chunk_id"], quote=item["quote"]) for item in items)


def load_dataset(folder: Path = DATASET_DIR) -> RetrievalDataset:
    """Read `queries.json` and the documents in `corpus/`.

    Raises:
        ValueError: a query has an unknown category, a duplicate id, or labels that do not
            fit its category (e.g. a "no_evidence" query with a relevant chunk).
    """
    data = json.loads((folder / "queries.json").read_text(encoding="utf-8"))
    categories = dict(data["categories"])
    queries = []
    for item in data["queries"]:
        query = LabelledQuery(
            id=item["id"],
            category=item["category"],
            query=item["query"],
            relevant=_labels(item.get("relevant", [])),
            distractors=_labels(item.get("distractors", [])),
            note=item.get("note", ""),
        )
        if query.category not in categories:
            raise ValueError(f"{query.id}: unknown category {query.category!r}")
        if (query.category in NO_HIT_CATEGORIES) == bool(query.relevant):
            raise ValueError(f"{query.id}: labels do not fit category {query.category!r}")
        if query.relevant_ids & query.distractor_ids:
            raise ValueError(f"{query.id}: a chunk is both relevant and a distractor")
        queries.append(query)
    if len({query.id for query in queries}) != len(queries):
        raise ValueError("duplicate query ids")
    documents = tuple(
        (path.name, path.read_bytes()) for path in sorted((folder / "corpus").glob("*.md"))
    )
    return RetrievalDataset(
        version=int(data["version"]),
        documents=documents,
        queries=tuple(queries),
        categories=categories,
    )


def check_labels(dataset: RetrievalDataset, chunks: dict[str, str]) -> None:
    """Prove every label against the stored chunks (`chunk id → text`).

    Raises:
        ValueError: a labelled chunk does not exist or does not contain its quote.
    """
    flat = {chunk_id: " ".join(text.split()) for chunk_id, text in chunks.items()}
    for query in dataset.queries:
        for label in (*query.relevant, *query.distractors):
            if label.chunk_id not in flat:
                raise ValueError(f"{query.id}: no chunk {label.chunk_id!r} in the knowledge base")
            if " ".join(label.quote.split()) not in flat[label.chunk_id]:
                raise ValueError(f"{query.id}: {label.chunk_id!r} does not contain its quote")
