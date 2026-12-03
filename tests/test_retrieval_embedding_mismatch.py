# What: a knowledge base built with one embedding model, opened with another.
# Why: vectors of different lengths can't be compared, so Chroma refuses every search and
#      insert. The app must not answer with an untyped error (HTTP 500): search falls back to
#      exact words and says why; adding a document fails with a clear, typed message.
# Used by: pytest.

import math
from pathlib import Path

import pytest
from langchain_core.embeddings import Embeddings

from app.offline import OfflineEmbeddings
from app.rag.ingest import ingest_file, make_vectorstore
from app.rag.retriever import retrieve
from app.utils.errors import ConfigError, EmbeddingMismatchError

REAL_MODEL_DIMENSIONS = 1536  # e.g. text-embedding-3-small


class _RealSized(Embeddings):
    """Stands in for the real embedding model: only the vector length matters here."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0 / math.sqrt(REAL_MODEL_DIMENSIONS)] * REAL_MODEL_DIMENSIONS


def _indexed_offline(tmp_path: Path) -> None:
    """A knowledge base built by the offline embedding model."""
    store = make_vectorstore(OfflineEmbeddings(), tmp_path, "kb_test")
    ingest_file("cv.md", b"Built a RAG chatbot in Python with FastAPI and PostgreSQL.", "cv", store)


@pytest.mark.parametrize("mode", ["hybrid", "semantic"])
def test_search_falls_back_to_exact_words_and_names_the_cause(tmp_path: Path, mode: str) -> None:
    _indexed_offline(tmp_path)
    other_model = make_vectorstore(_RealSized(), tmp_path, "kb_test")

    result = retrieve("FastAPI", k=3, vectorstore=other_model, mode=mode)

    assert result.degraded
    assert result.degraded_code == "embedding_mismatch"
    assert result.mode_used == "lexical"
    assert [hit.chunk_id for hit in result.hits] == ["cv.md#0"]


def test_adding_a_document_is_refused_with_a_typed_error(tmp_path: Path) -> None:
    _indexed_offline(tmp_path)
    other_model = make_vectorstore(_RealSized(), tmp_path, "kb_test")

    with pytest.raises(EmbeddingMismatchError) as caught:
        ingest_file(
            "notes.md", b"Kotlin and Jetpack Compose for Android apps.", "project", other_model
        )

    error = caught.value
    assert isinstance(error, ConfigError)
    assert error.http_status == 503 and not error.retryable
    assert "different embedding model" in error.user_message
