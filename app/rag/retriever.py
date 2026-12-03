# What: searches the current user's knowledge base. `retrieve` returns a typed result (source
#       ids, full chunk text, how each search ranked a hit, whether the search was degraded);
#       `search_evidence` returns the same hits as `Evidence` objects (snippet + file + score).
#       Three modes: "hybrid" (exact words and embeddings, fused; the default), "semantic"
#       (embeddings only, the behaviour before hybrid search) and "lexical" (exact words only).
# Why: graph nodes and the copilot's `search_my_experience` tool need citations they can show
#      the user. Exact words find certificates, tool names and job titles; embeddings find
#      equivalent wording ("people management" ↔ "led a team of 6"). If the embedding provider
#      is down, the exact-word search still answers and the result says so, instead of the
#      whole workflow failing. Every search reads only the current user's collection.
# Used by: app/agent/deps.py and app/agent/interview_graph.py (the `search` service of the
#          graphs), app/tools/experience.py, evals/retrieval/, tests/test_rag.py,
#          tests/test_retrieval_*.py.

from collections.abc import Sequence

import chromadb.errors
import httpx
import openai
from langchain_chroma import Chroma

from app.config import get_settings
from app.identity import current_namespace
from app.rag.hybrid import (
    DEGRADED_MESSAGE,
    RETRIEVAL_MODES,
    SNIPPET_MAX_CHARS,
    EvidenceList,
    RetrievalMode,
    RetrievalResult,
    RetrievedChunk,
    reciprocal_rank_fusion,
)
from app.rag.ingest import collection_name, get_vectorstore, make_vectorstore
from app.rag.lexical import (
    INDEX_CACHE,
    IndexedChunk,
    LexicalHit,
    LexicalIndex,
    chunk_order,
    collection_key,
    fingerprint,
)
from app.utils.errors import (
    AppError,
    ConfigError,
    EmbeddingMismatchError,
    LLMAuthError,
    LLMServiceError,
    RateLimitedError,
)
from app.utils.logging import get_logger, safe_error_summary

__all__ = [
    "SNIPPET_MAX_CHARS",
    "EvidenceList",
    "RetrievalResult",
    "RetrievedChunk",
    "retrieve",
    "search_evidence",
]

logger = get_logger(__name__)

# In hybrid mode each search contributes more candidates than are returned, so a chunk that
# is fifth for both can still beat a chunk that is second for one and unknown to the other.
MIN_CANDIDATES_PER_SEARCH = 10

# What the embedding call can raise when the provider is unreachable or refuses: our own typed
# errors (offline mode, missing key), the OpenAI SDK's errors and plain network errors.
_PROVIDER_ERRORS = (AppError, openai.OpenAIError, httpx.HTTPError, OSError)

# (chunk id, doc name, doc type, full text, cosine relevance) of one embedding hit
_SemanticHit = tuple[str, str, str, str, float]


def _candidate_depth(k: int) -> int:
    return max(2 * k, MIN_CANDIDATES_PER_SEARCH)


def _typed(exc: BaseException) -> AppError:
    """The typed error for a failed embedding call (its `code` goes into the result)."""
    if isinstance(exc, AppError):
        return exc
    summary = f"Embedding provider failed: {safe_error_summary(exc)}"
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return LLMAuthError(summary)
    if isinstance(exc, openai.RateLimitError):
        return RateLimitedError(summary)
    return LLMServiceError(summary)


def _log_degraded(failure: AppError) -> None:
    """Note in the log that the search fell back to exact words, and why (no query text)."""
    logger.warning(
        "Evidence search degraded to exact words (%s: %s)",
        failure.code,
        safe_error_summary(failure.__cause__ or failure),
    )


def _open_store(vectorstore: Chroma | None) -> tuple[Chroma, AppError | None]:
    """The store to search, and the error if it could only be opened without embeddings.

    Without an API key the knowledge base can still be read, which is all the exact-word
    search needs.
    """
    if vectorstore is not None:
        return vectorstore, None
    try:
        return get_vectorstore(), None
    except ConfigError as exc:
        settings = get_settings()
        name = collection_name(current_namespace())
        return make_vectorstore(None, settings.chroma_dir, name), exc


def _read_chunks(vectorstore: Chroma) -> list[IndexedChunk]:
    """Every chunk of the store's collection: the source of truth for the exact-word index."""
    data = vectorstore.get(include=["documents", "metadatas"])
    chunks = []
    for stored_id, text, metadata in zip(
        data["ids"], data["documents"], data["metadatas"], strict=True
    ):
        metadata = metadata or {}
        chunk_id = metadata.get("chunk_id", stored_id)
        chunks.append(
            IndexedChunk(
                chunk_id=chunk_id,
                doc_name=metadata.get("doc_name") or chunk_order(chunk_id)[0],
                doc_type=metadata.get("doc_type", "other"),
                text=text or "",
            )
        )
    return chunks


def _is_empty(vectorstore: Chroma) -> bool:
    return not vectorstore.get(limit=1, include=[])["ids"]


def _lexical_search(
    vectorstore: Chroma,
    chunks: list[IndexedChunk],
    query: str,
    depth: int,
    doc_types: Sequence[str] | None,
    min_coverage: float,
) -> list[LexicalHit]:
    """Exact-word search over `chunks`, which were just read from `vectorstore`.

    The index comes from the cache only if it was built for this very collection from exactly
    these chunks (see `LexicalIndexCache`).
    """
    key = collection_key(vectorstore)
    if key is None:
        index = LexicalIndex(chunks)
    else:
        index = INDEX_CACHE.get(key, fingerprint(chunks), lambda: LexicalIndex(chunks))
    return index.search(query, depth, doc_types=doc_types, min_coverage=min_coverage)


def _embed_query(vectorstore: Chroma, query: str) -> list[float]:
    """Turn the query into a vector.

    Raises:
        AppError: the embedding provider is not configured, unreachable or refused the call.
    """
    embeddings = vectorstore.embeddings
    if embeddings is None:
        raise ConfigError("The knowledge base was opened without an embedding model")
    try:
        return embeddings.embed_query(query)
    except _PROVIDER_ERRORS as exc:
        raise _typed(exc) from exc


def _semantic_search(
    vectorstore: Chroma,
    vector: list[float],
    depth: int,
    doc_types: Sequence[str] | None,
    min_relevance: float,
) -> list[_SemanticHit]:
    """Embedding search: the chunks nearest to `vector` with at least `min_relevance` (and
    more than none at all)."""
    where = {"doc_type": {"$in": list(doc_types)}} if doc_types else None
    # Despite its name this method returns distances; the store knows how to turn the
    # collection's distance (cosine) into a 0..1 relevance.
    try:
        pairs = vectorstore.similarity_search_by_vector_with_relevance_scores(
            vector, k=depth, filter=where
        )
    except chromadb.errors.InvalidArgumentError as exc:  # vector length differs from the index
        raise EmbeddingMismatchError(safe_error_summary(exc)) from exc
    to_relevance = vectorstore._select_relevance_score_fn()
    hits: list[_SemanticHit] = []
    for chunk, distance in pairs:
        # Cosine relevance can be slightly outside 0..1 because of float rounding.
        relevance = min(max(to_relevance(distance), 0.0), 1.0)
        # Zero similarity is no hit, whatever the floor: such chunks only fill the list, and
        # which of many equally unrelated chunks the store returns is arbitrary.
        if relevance > 0.0 and relevance >= min_relevance:
            chunk_id = chunk.metadata["chunk_id"]
            hits.append(
                (
                    chunk_id,
                    chunk.metadata.get("doc_name") or chunk_order(chunk_id)[0],
                    chunk.metadata.get("doc_type", "other"),
                    chunk.page_content,
                    relevance,
                )
            )
    return hits


def _chunk_index(chunk_id: str) -> int | None:
    index = chunk_order(chunk_id)[1]
    return index if index >= 0 else None


def _combine(
    lexical: list[LexicalHit], semantic: list[_SemanticHit], k: int, mode_used: RetrievalMode
) -> tuple[RetrievedChunk, ...]:
    """Merge the two rankings into the final hits (one of them is empty in single modes)."""
    lexical_rank = {hit.chunk.chunk_id: rank for rank, hit in enumerate(lexical, start=1)}
    semantic_rank = {hit[0]: rank for rank, hit in enumerate(semantic, start=1)}
    lexical_by_id = {hit.chunk.chunk_id: hit for hit in lexical}
    semantic_by_id = {hit[0]: hit for hit in semantic}

    fused = reciprocal_rank_fusion([list(lexical_rank), list(semantic_rank)])
    # Equal fused scores (third in one search vs third in the other): the exact-word hit
    # first, then document order, so the result is the same on every run.
    order = sorted(
        fused,
        key=lambda cid: (-fused[cid], cid not in lexical_rank, chunk_order(cid)),
    )[:k]

    hits = []
    ceiling = 1.0
    for rank, chunk_id in enumerate(order, start=1):
        by_words, by_meaning = lexical_by_id.get(chunk_id), semantic_by_id.get(chunk_id)
        if by_meaning is not None:
            _, doc_name, doc_type, text, _ = by_meaning
        else:
            chunk = by_words.chunk
            doc_name, doc_type, text = chunk.doc_name, chunk.doc_type, chunk.text
        # The stronger of the two signals, never above the hit ranked before it: the list
        # stays sorted by relevance, and a weak hit is shown as weak wherever fusion put it.
        strength = max(by_meaning[4] if by_meaning else 0.0, by_words.relevance if by_words else 0)
        relevance = ceiling = min(ceiling, strength)
        hits.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                doc_name=doc_name,
                chunk_index=_chunk_index(chunk_id),
                doc_type=doc_type,
                text=text,
                relevance=relevance,
                rank=rank,
                semantic_rank=semantic_rank.get(chunk_id),
                semantic_relevance=by_meaning[4] if by_meaning else None,
                lexical_rank=lexical_rank.get(chunk_id),
                lexical_score=by_words.score if by_words else None,
                lexical_coverage=by_words.coverage if by_words else None,
                fused_score=fused[chunk_id] if mode_used == "hybrid" else None,
            )
        )
    return tuple(hits)


def retrieve(
    query: str,
    k: int = 4,
    *,
    doc_types: Sequence[str] | None = None,
    vectorstore: Chroma | None = None,
    mode: RetrievalMode | None = None,
    min_semantic_relevance: float | None = None,
    min_lexical_coverage: float | None = None,
) -> RetrievalResult:
    """Find the chunks of the current user's documents that best match `query`.

    Args:
        query: what to look for, e.g. "built a RAG chatbot" or "ISO 27001".
        k: how many hits to return at most.
        doc_types: only search these kinds of documents, e.g. ["cv", "project"].
        vectorstore: the store to search; defaults to the current user's knowledge base.
        mode: "hybrid", "semantic" or "lexical"; defaults to `settings.retrieval_mode`.
        min_semantic_relevance: floor for embedding hits; defaults to the setting.
        min_lexical_coverage: floor for exact-word hits; defaults to the setting.

    Returns:
        The hits, best first, possibly none. The exact-word search returns nothing when
        the query's words are not in the documents; the embedding search returns its nearest
        chunks however weak unless a floor is set (see docs/RETRIEVAL.md, "Thresholds"), so
        read `relevance`. If the embedding provider failed: the exact-word hits with
        `degraded=True` (also in "semantic" mode).

    Raises:
        ValueError: unknown mode.
        NotAuthenticatedError: the API is asked without a signed-in user.
    """
    settings = get_settings()
    mode = mode or settings.retrieval_mode
    if mode not in RETRIEVAL_MODES:
        raise ValueError(f"Unknown retrieval mode: {mode!r}")
    if min_semantic_relevance is None:
        min_semantic_relevance = settings.retrieval_min_semantic_relevance
    if min_lexical_coverage is None:
        min_lexical_coverage = settings.retrieval_min_lexical_coverage
    doc_types = list(doc_types) if doc_types else None

    def result(
        lexical: list[LexicalHit],
        semantic: list[_SemanticHit],
        mode_used: RetrievalMode,
        failure: AppError | None = None,
    ) -> RetrievalResult:
        return RetrievalResult(
            hits=_combine(lexical, semantic, k, mode_used),
            mode=mode,
            mode_used=mode_used,
            degraded=failure is not None,
            degraded_code=failure.code if failure else None,
            degraded_message=DEGRADED_MESSAGE if failure else None,
        )

    if not query.strip() or k <= 0:
        return result([], [], mode)
    store, failure = _open_store(vectorstore)
    if mode == "lexical":
        failure = None  # this mode never needed the embedding model

    # The embedding call comes first: it is the only step that can fail for outside reasons,
    # and "semantic" mode then needs nothing else from the knowledge base.
    vector: list[float] | None = None
    if mode != "lexical" and failure is None:
        if _is_empty(store):
            return result([], [], mode)  # nothing to find: don't pay for an embedding
        try:
            vector = _embed_query(store, query)
        except AppError as exc:
            failure = exc
    if failure is not None:
        _log_degraded(failure)

    if mode == "semantic" and vector is not None:
        try:
            hits = _semantic_search(store, vector, k, doc_types, min_semantic_relevance)
            return result([], hits, "semantic")
        except EmbeddingMismatchError as exc:
            _log_degraded(exc)
            failure, vector = exc, None

    chunks = _read_chunks(store)
    if not chunks:
        return result([], [], mode)
    depth = k if vector is None else _candidate_depth(k)
    lexical = _lexical_search(store, chunks, query, depth, doc_types, min_lexical_coverage)
    if vector is None:
        return result(lexical, [], "lexical", failure)
    try:
        semantic = _semantic_search(
            store, vector, min(depth, len(chunks)), doc_types, min_semantic_relevance
        )
    except EmbeddingMismatchError as exc:
        _log_degraded(exc)
        return result(lexical, [], "lexical", exc)
    return result(lexical, semantic, "hybrid")


def search_evidence(
    query: str,
    k: int = 4,
    doc_types: list[str] | None = None,
    vectorstore: Chroma | None = None,
    *,
    mode: RetrievalMode | None = None,
) -> EvidenceList:
    """Find the chunks of the user's documents that best match `query`.

    Args:
        query: what to look for, e.g. "built a RAG chatbot".
        k: how many results to return at most.
        doc_types: only search these kinds of documents, e.g. ["cv", "project"].
        vectorstore: the store to search; defaults to the app's knowledge base.
        mode: "hybrid", "semantic" or "lexical"; defaults to `settings.retrieval_mode`.

    Returns:
        Evidence sorted from most to least relevant, as a list that also carries `degraded`,
        `degraded_message` and the full `result` (see `EvidenceList`). Empty if the knowledge
        base is empty or nothing in it matches the query at all.
    """
    return EvidenceList(retrieve(query, k, doc_types=doc_types, vectorstore=vectorstore, mode=mode))
