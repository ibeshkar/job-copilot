# What: the typed result of an evidence search (`RetrievedChunk`, `RetrievalResult`) and
#       reciprocal rank fusion, the rule that merges the exact-word ranking with the embedding
#       ranking into one list.
# Why: the two searches score on scales that cannot be compared (BM25 points vs cosine), but
#      their rankings can. A typed result keeps the source id of every hit (document + chunk
#      number, with the full text to quote) and says when a search ran without embeddings, so
#      the caller can tell the user that evidence may be incomplete.
# Used by: app/rag/retriever.py, evals/retrieval/, tests/test_retrieval_*.py.

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.agent.state import Evidence

RetrievalMode = Literal["hybrid", "semantic", "lexical"]
RETRIEVAL_MODES: tuple[RetrievalMode, ...] = ("hybrid", "semantic", "lexical")

# Reciprocal rank fusion: score(chunk) = sum over the rankings of 1 / (RRF_K + rank), rank
# starting at 1. 60 is the constant of the original paper (Cormack, Clarke & Büttcher, 2009)
# and the usual default. It is large against our list lengths (about 10), so a chunk found
# by both searches always ranks above a chunk found by only one, and the position inside a
# list decides between chunks found by the same searches.
RRF_K = 60

SNIPPET_MAX_CHARS = 300

DEGRADED_MESSAGE = (
    "The meaning-based search is unavailable right now, so I searched your documents by exact "
    "words only. Some evidence may be missing; try again in a moment."
)


def reciprocal_rank_fusion(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> dict[str, float]:
    """Fuse ranked id lists into one score per id (higher is better).

    Args:
        rankings: one list of ids per search, best first. An id counts once per list.
        k: the damping constant (see `RRF_K`).

    Returns:
        id → sum of 1 / (k + rank) over the lists that contain it.

    Example: [["a", "b"], ["b", "c"]] with k=60 → a: 1/61, b: 1/62 + 1/61, c: 1/62.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(dict.fromkeys(ranking), start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return scores


@dataclass(frozen=True)
class RetrievedChunk:
    """One search hit with its source id and how each search ranked it.

    `chunk_id` is the stable source id, "<doc_name>#<chunk_index>" (e.g. "cv.md#3"): the same
    id that fit assessments (`supporting_chunk_ids`) and claims (`evidence_chunk_ids`) cite.
    A document is identified by its file name, which is unique per user.
    """

    chunk_id: str
    doc_name: str
    chunk_index: int | None  # position of the chunk in its document; None for foreign ids
    doc_type: str
    text: str  # the whole chunk, to quote from
    relevance: float  # 0..1 strength of the match, see `RetrievalResult`
    rank: int  # 1 = best
    semantic_rank: int | None = None  # None: not found by the embedding search
    semantic_relevance: float | None = None  # cosine relevance, 0..1
    lexical_rank: int | None = None  # None: not found by the exact-word search
    lexical_score: float | None = None  # BM25
    lexical_coverage: float | None = None  # share of the query literally in the chunk, 0..1
    fused_score: float | None = None  # reciprocal rank fusion; None in single-search modes

    @property
    def snippet(self) -> str:
        """The start of the chunk, as shown in citations."""
        return self.text[:SNIPPET_MAX_CHARS]

    def to_evidence(self) -> Evidence:
        """The hit in the shape the graph nodes and the UI already use."""
        return Evidence(
            chunk_id=self.chunk_id,
            doc_name=self.doc_name,
            snippet=self.snippet,
            relevance=self.relevance,
        )


@dataclass(frozen=True)
class RetrievalResult:
    """What one evidence search returned and how it was produced.

    The hits are in ranking order (for "hybrid": by reciprocal rank fusion). `relevance` of
    a hit is an absolute 0..1 strength, not its rank: the cosine relevance of the embedding
    search or the scaled BM25 score of the exact-word search, whichever is higher, and never
    more than the hit before it. So a chunk that is merely the nearest of a bad lot keeps a
    low relevance, and the list is always sorted by relevance.
    """

    hits: tuple[RetrievedChunk, ...]
    mode: RetrievalMode  # what was asked for
    mode_used: RetrievalMode  # what really ran: "lexical" when the embedding search failed
    degraded: bool = False  # True: the embedding search failed, evidence may be incomplete
    degraded_code: str | None = None  # the `code` of the typed error, e.g. "ai_rate_limited"
    degraded_message: str | None = None  # safe to show to the user

    def evidence(self) -> list[Evidence]:
        return [hit.to_evidence() for hit in self.hits]


class EvidenceList(list[Evidence]):
    """A list of `Evidence` that also says how it was found.

    It IS a list, so code written for `list[Evidence]` keeps working. Code that wants to warn
    the user reads `degraded` / `degraded_message`, or `result` for ranks and full texts.
    """

    def __init__(self, result: RetrievalResult) -> None:
        super().__init__(result.evidence())
        self.result = result

    @property
    def degraded(self) -> bool:
        return self.result.degraded

    @property
    def degraded_message(self) -> str | None:
        return self.result.degraded_message
