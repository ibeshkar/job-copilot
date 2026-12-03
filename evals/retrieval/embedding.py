# What: `StandInEmbeddings`, a deterministic local embedding for the retrieval evaluation and
#       its tests: every text becomes a 512-number vector built by hashing its words and the
#       character trigrams of its words.
# Why: the comparison must run with no provider, no key and no cost, and give the same numbers
#      on every machine. THIS IS A TEST STAND-IN, NOT A SEMANTIC MODEL: it knows no synonyms
#      and no second language, and it splits "C++17" into "c" and "17" like any naive
#      tokenizer. Numbers measured with it say how the pipeline behaves; they say nothing
#      about how a real embedding model ranks paraphrases (docs/EVALUATION.md, "Retrieval").
# Used by: evals/retrieval/run.py (`--embeddings offline`), tests/test_retrieval_*.py.

import hashlib
import math
import re
import unicodedata
from collections import Counter

from langchain_core.embeddings import Embeddings

from app.rag.lexical import STOPWORDS

STAND_IN_EMBEDDING_ID = "stand-in/hashed-words-trigrams-512"
DIMENSIONS = 512
WORD_WEIGHT = 1.0
TRIGRAM_WEIGHT = 0.5  # shared by the trigrams of one word: "mentored" is a bit like "mentoring"

_WORD = re.compile(r"[a-z0-9]+")


def _slot(feature: str) -> tuple[int, float]:
    """The position and sign of a feature. hashlib, so it is the same in every process."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest[:4], "big") % DIMENSIONS, 1.0 if digest[4] & 1 else -1.0


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return [word for word in _WORD.findall(folded) if word not in STOPWORDS]


def embed(text: str) -> list[float]:
    """One text as a unit-length vector (a fixed direction for a text without words)."""
    vector = [0.0] * DIMENSIONS
    for word, count in Counter(_words(text)).items():
        weight = math.sqrt(count)
        index, sign = _slot(f"w:{word}")
        vector[index] += sign * WORD_WEIGHT * weight
        padded = f"^{word}$"
        trigrams = [padded[i : i + 3] for i in range(len(padded) - 2)] if len(word) > 3 else []
        for trigram in trigrams:
            index, sign = _slot(f"g:{trigram}")
            vector[index] += sign * TRIGRAM_WEIGHT * weight / len(trigrams)
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


class StandInEmbeddings(Embeddings):
    """TEST STAND-IN for an embedding model: hashed words and trigrams, no meaning."""

    model = STAND_IN_EMBEDDING_ID

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return embed(text)
