# What: `OfflineEmbeddings`, the embedding model of offline mode: every text becomes a fixed
#       640-number vector built by hashing its words (stemmed, synonyms folded together), what
#       those words imply ("ChromaDB" also counts a little as "vector database") and their
#       character trigrams, then scaling the vector to length 1.
# Why: the knowledge base must work with no provider and give the same vectors on every
#      machine and in every process, so the demo, CI and the browser acceptance test are
#      repeatable. Hashing uses hashlib (never Python's `hash()`, which changes per process).
#      It is a lexical model with a little "semantic-ish" help from the synonym table; it is
#      not a measure of how a real embedding model would rank anything.
#      The dimension (640) is deliberately one no production embedding model uses, so a
#      knowledge base indexed here can't be queried by accident with real vectors, or the
#      other way round: Chroma refuses vectors of another length (see docs/OFFLINE.md).
# Used by: app/agent/llm.py (`_offline_embeddings`), tests/test_offline_embeddings.py.

import hashlib
import math
from collections import Counter
from functools import lru_cache

from langchain_core.embeddings import Embeddings

from app.offline.text import BROADER, terms

OFFLINE_EMBEDDING_ID = "offline/hashed-terms-640"
DIMENSIONS = 640
WORD_WEIGHT = 1.0
IMPLIED_WEIGHT = 0.5  # a term the text's words imply (BROADER)
TRIGRAM_WEIGHT = 0.15  # shared across a word's trigrams: helps typos and word forms


@lru_cache(maxsize=100_000)
def _slot(feature: str) -> tuple[int, float]:
    """The vector position and sign (+1/-1) of one feature. Stable everywhere."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest[:4], "big") % DIMENSIONS, 1.0 if digest[4] & 1 else -1.0


def _trigrams(term: str) -> list[str]:
    padded = f"^{term}$"
    return [padded[i : i + 3] for i in range(len(padded) - 2)]


def embed(text: str) -> list[float]:
    """One text as a unit-length vector of DIMENSIONS floats.

    Example: embed("vector databases") and embed("Worked with ChromaDB") point in similar
    directions, because "chromadb" implies "vectordb" in the synonym table.
    """
    vector = [0.0] * DIMENSIONS
    counts = Counter(terms(text))
    for term, count in counts.items():
        weight = 1.0 + math.log(count)  # a word repeated ten times is not ten times as telling
        index, sign = _slot(f"w:{term}")
        vector[index] += sign * WORD_WEIGHT * weight
        for implied in BROADER.get(term, ()):
            index, sign = _slot(f"w:{implied}")
            vector[index] += sign * IMPLIED_WEIGHT * weight
        grams = _trigrams(term)
        for gram in grams:
            index, sign = _slot(f"g:{gram}")
            vector[index] += sign * TRIGRAM_WEIGHT * weight / len(grams)
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        # No words at all: a fixed direction, so the vector is still valid for cosine search.
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


class OfflineEmbeddings(Embeddings):
    """Deterministic local embeddings behind LangChain's `Embeddings` interface."""

    model = OFFLINE_EMBEDDING_ID
    dimensions = DIMENSIONS

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return embed(text)
