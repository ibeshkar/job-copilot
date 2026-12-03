# What: tests for `OfflineEmbeddings` (app/offline/embeddings.py) and for what happens when
#       a knowledge base indexed by one embedding model is opened with the other.
# Why: the offline knowledge base must give the same vectors in every process (the demo and
#      the browser test are repeatable), find related skills, and never be mixed with a
#      knowledge base indexed by the real model: Chroma refuses vectors of another length,
#      so a mix-up fails loudly instead of returning wrong evidence.
# Used by: pytest.

import json
import math
import subprocess
import sys

import pytest
from chromadb.errors import InvalidArgumentError
from langchain_core.embeddings import Embeddings

from app.config import PROJECT_ROOT
from app.offline import DIMENSIONS, OfflineEmbeddings
from app.rag.ingest import make_vectorstore

REAL_MODEL_DIMENSIONS = 1536  # e.g. text-embedding-3-small


class _RealSized(Embeddings):
    """Stands in for the real embedding model: only the vector length matters here."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0 / math.sqrt(REAL_MODEL_DIMENSIONS)] * REAL_MODEL_DIMENSIONS


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_vectors_have_a_fixed_length_and_unit_norm() -> None:
    embeddings = OfflineEmbeddings()
    for text in ("Python and SQL", "", "   ", "ChromaDB ChromaDB ChromaDB"):
        vector = embeddings.embed_query(text)
        assert len(vector) == DIMENSIONS != REAL_MODEL_DIMENSIONS
        assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-9)
    assert embeddings.embed_documents(["a b", "c"]) == [
        embeddings.embed_query("a b"),
        embeddings.embed_query("c"),
    ]


def test_vectors_are_the_same_in_another_process(tmp_path) -> None:
    """hashlib, not hash(): a different PYTHONHASHSEED must not change a vector."""
    text = "Built a RAG chatbot with LangChain and ChromaDB"
    code = (
        "import json, sys; from app.offline import OfflineEmbeddings; "
        "print(json.dumps(OfflineEmbeddings().embed_query(sys.argv[1])))"
    )
    outputs = [
        subprocess.run(
            [sys.executable, "-c", code, text],
            cwd=PROJECT_ROOT,
            env={"PYTHONHASHSEED": seed, "PATH": "", "RUNTIME_DIR": str(tmp_path)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2")
    ]
    assert outputs[0] == outputs[1]
    assert json.loads(outputs[0]) == pytest.approx(OfflineEmbeddings().embed_query(text))


def test_related_skills_rank_above_unrelated_text() -> None:
    embeddings = OfflineEmbeddings()
    query = embeddings.embed_query("experience with vector databases")
    related = embeddings.embed_query("Built DocuMind with LangChain and ChromaDB")
    unrelated = embeddings.embed_query("Planned weekly dispatch rotas for truck drivers")
    assert _cosine(query, related) > _cosine(query, unrelated)


@pytest.mark.parametrize("indexed_first", ["real", "offline"])
def test_a_knowledge_base_of_the_other_model_is_refused_not_mixed(tmp_path, indexed_first) -> None:
    models = {"real": _RealSized(), "offline": OfflineEmbeddings()}
    other = "offline" if indexed_first == "real" else "real"
    first = make_vectorstore(models[indexed_first], tmp_path)
    first.add_texts(["Python and SQL"], ids=["cv.md#0"], metadatas=[{"doc_name": "cv.md"}])

    second = make_vectorstore(models[other], tmp_path)
    with pytest.raises(InvalidArgumentError, match="dimension"):
        second.similarity_search_with_relevance_scores("python", k=1)
    with pytest.raises(InvalidArgumentError, match="dimension"):
        second.add_texts(["Kotlin"], ids=["b.md#0"], metadatas=[{"doc_name": "b.md"}])
    assert second._collection.count() == 1  # nothing of the other model was added
