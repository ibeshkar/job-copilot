# What: ranking metrics for one query (recall@k, reciprocal rank, nDCG@k) and their mean over
#       many queries.
# Why: the three numbers answer different questions: was the evidence found at all (recall),
#      how far down was the first good hit (reciprocal rank), and is the whole list in a good
#      order (nDCG). All are computed on chunk ids, with binary labels.
# Used by: evals/retrieval/run.py, tests/test_retrieval_eval.py.

import math
from collections.abc import Collection, Sequence


def recall_at_k(ranked: Sequence[str], relevant: Collection[str], k: int) -> float:
    """Share of the relevant chunks that are among the first `k` results.

    Example: relevant {a, b}, results [a, x, y] → 0.5.
    """
    if not relevant:
        raise ValueError("recall is undefined without relevant chunks")
    return len(set(ranked[:k]) & set(relevant)) / len(relevant)


def reciprocal_rank(ranked: Sequence[str], relevant: Collection[str], k: int) -> float:
    """1 / position of the first relevant chunk among the first `k` results, else 0."""
    for position, chunk_id in enumerate(ranked[:k], start=1):
        if chunk_id in relevant:
            return 1.0 / position
    return 0.0


def ndcg_at_k(ranked: Sequence[str], relevant: Collection[str], k: int) -> float:
    """Normalised discounted cumulative gain with binary labels.

    A relevant chunk at position p adds 1 / log2(p + 1). The sum is divided by the best
    possible sum (all relevant chunks first), so 1.0 is a perfect order.
    """
    if not relevant:
        raise ValueError("nDCG is undefined without relevant chunks")
    gain = sum(
        1.0 / math.log2(position + 1)
        for position, chunk_id in enumerate(ranked[:k], start=1)
        if chunk_id in relevant
    )
    ideal = sum(1.0 / math.log2(position + 1) for position in range(1, min(len(relevant), k) + 1))
    return gain / ideal


def mean(values: Sequence[float]) -> float | None:
    """The average, or None for an empty list (shown as "–", never as 0)."""
    return sum(values) / len(values) if values else None
