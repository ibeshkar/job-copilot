# Evidence search (hybrid retrieval)

How the app finds the passages of a user's own documents that support a job requirement, a
claim in a letter or an answer in chat. The measurement behind the design is in
[EVALUATION.md §10](EVALUATION.md#10-retrieval-hybrid-search-against-the-previous-search).

## 1. In one minute

- Every search runs **two searches over the same chunks** and merges them:
  - **exact words** (BM25): finds "C#", "ISO 27001", "JR10432", "Team Lead" literally;
  - **embeddings** (cosine similarity): finds other wording, e.g. "people management" for
    "led a team of 6".
- The two rankings are merged with **reciprocal rank fusion** (constant 60).
- A search only ever reads **the current user's own collection**.
- Every hit carries a **stable source id**, `<file name>#<chunk number>` (for example
  `cv.md#3`), the file name and the whole chunk text. These are the ids that fit assessments
  and claims cite; their format did not change.
- If the embedding provider is down, the exact-word hits are still returned and the result
  says **`degraded`**, so the user can be told that evidence may be missing.
- One setting chooses the mode: `RETRIEVAL_MODE=hybrid` (default), `semantic` (the search as
  it was before) or `lexical` (no embedding provider needed).

```mermaid
flowchart LR
    Q[query] --> E[embed the query]
    Q --> T[tokenize]
    E -->|vector| S[Chroma: nearest chunks<br/>of this user's collection]
    T --> L[BM25 over this user's chunks<br/>+ coverage floor]
    S --> F[reciprocal rank fusion, k = 60]
    L --> F
    F --> R[RetrievalResult<br/>hits with source ids, degraded flag]
    E -. provider fails .-> D[exact words only,<br/>degraded = true]
    D --> R
```

## 2. The code

| File | What it holds |
|---|---|
| `app/rag/lexical.py` | The tokenizer, the BM25 index, the coverage floor and the index cache |
| `app/rag/hybrid.py` | `RetrievedChunk`, `RetrievalResult`, `EvidenceList`, `reciprocal_rank_fusion`, `RRF_K` |
| `app/rag/retriever.py` | `retrieve(...)` (typed result) and `search_evidence(...)` (the old entry point) |
| `app/rag/ingest.py` | Chunking and the per-user collection; tells the index cache when documents change |
| `evals/retrieval/` | The labelled comparison of the three modes |

```python
def retrieve(
    query: str,
    k: int = 4,
    *,
    doc_types: Sequence[str] | None = None,
    vectorstore: Chroma | None = None,
    mode: Literal["hybrid", "semantic", "lexical"] | None = None,   # default: the setting
    min_semantic_relevance: float | None = None,                   # default: the setting
    min_lexical_coverage: float | None = None,                     # default: the setting
) -> RetrievalResult

def search_evidence(
    query: str,
    k: int = 4,
    doc_types: list[str] | None = None,
    vectorstore: Chroma | None = None,
    *,
    mode: Literal["hybrid", "semantic", "lexical"] | None = None,
) -> EvidenceList        # a list[Evidence] with .degraded, .degraded_message and .result
```

`RetrievalResult` has `hits`, `mode`, `mode_used`, `degraded`, `degraded_code`,
`degraded_message` and `evidence()`. A `RetrievedChunk` has `chunk_id`, `doc_name`,
`chunk_index`, `doc_type`, `text` (the whole chunk), `snippet` (its first 300 characters),
`relevance`, `rank`, and how each search saw it: `semantic_rank`, `semantic_relevance`,
`lexical_rank`, `lexical_score`, `lexical_coverage`, `fused_score`.

## 3. Exact words: the tokenizer

Embeddings blur exact tokens: "ISO 27001" and "ISO 9001", "B1" and "B2", "C" and "C#" look
alike to them. The tokenizer therefore keeps skill spellings whole and does **no stemming**
(a stemmer would turn "AWS" into "aw" and could merge two different skills).

| Text | Tokens | Rule |
|---|---|---|
| `C++`, `C#`, `F#`, `R&D` | `c++`, `c#`, `f#`, `r&d` | Symbols that are part of a name stay |
| `C` | `c` | Different from `c++` and `c#` |
| `.NET 8` | `.net`, `8` | A leading dot belongs to the name |
| `Node.js`, `ASP.NET` | `node` + `.js` + `nodejs`, `asp` + `.net` + `aspnet` | Parts and the joined spelling, so "NodeJS" matches too |
| `CI/CD`, `CI-CD`, `CICD` | `ci` + `cd` + `cicd` (or `cicd`) | All three spellings share `cicd` |
| `ISO 27001`, `ISO27001`, `ISO-27001` | `iso`, `27001` (+ `iso27001`) | Letters glued to a number of 3+ digits are also split |
| `B2`, `B2B`, `S3`, `k8s` | `b2`, `b2b`, `s3`, `k8s` | Short letter-digit names stay whole: B2 is not B2B |
| `Python 3.11` | `python`, `3.11` | Versions stay whole |
| `REQ-2024-0815`, `JR-10432` | parts + `req20240815`, `jr10432` | Ids match with or without hyphens |
| `Geschäftsführer`, `Straße` | `geschaeftsfuehrer`, `strasse` | Umlauts written out; other accents dropped |
| `IT-Projektleiterin` | `it` + `projektleiterin` + joined | "IT" in capitals is a field, "it" is a stopword |
| `the`, `and`, `und`, `mit`, `(m/w/d)`, `z.B.` | nothing | A short English and German stopword list; it holds no word that is also a skill (`go`, `c`, `r` stay) |

Everything is lower-cased, so the search is case-insensitive. English and German are handled
by the same rules; there is no language detection.

## 4. Exact words: ranking and the coverage floor

- **Ranking** is BM25 with the usual constants (`k1 = 1.5`, `b = 0.75`) and the idf form that
  cannot go negative (`ln(1 + (N - n + 0.5) / (n + 0.5))`). The classic form is negative for a
  word in more than half of the chunks, which in a one-page CV is most words. The index is
  our own 100 lines rather than the `rank-bm25` package for that reason, and because we also
  need the coverage below.
- **Coverage floor** (`RETRIEVAL_MIN_LEXICAL_COVERAGE`, default `0.5`): a chunk is only an
  exact-word hit if it literally contains at least half of the query's information. Every
  query term weighs as much as it is rare; a term that is in no document at all weighs most.
  So a chunk about "ISO 9001" is no hit for "ISO 13485": it has "iso" but not the number.
- The consequence, by design: **the exact-word search only speaks when it is sure.** For a
  long query of which a chunk has one word, it returns nothing and the hybrid result is the
  embedding result, exactly as before hybrid search.

## 5. Fusion

`score(chunk) = Σ over the two rankings of 1 / (60 + rank)`, rank starting at 1
(`app/rag/hybrid.py`, `RRF_K = 60`).

- 60 is the constant of the original paper (Cormack, Clarke and Büttcher, 2009) and the
  common default. We did not tune it.
- Each search contributes `max(2·k, 10)` candidates. With these list lengths, a chunk found
  by **both** searches always ranks above a chunk found by only one (2/70 > 1/61).
- Equal scores (third place in one search against third place in the other): the exact-word
  hit comes first, then document order. Results are the same on every run.
- Rank fusion is used because the two scores cannot be compared: BM25 points have no upper
  limit, cosine relevance is 0..1 and its scale differs per embedding model.

## 6. The `relevance` of a hit

`relevance` (0..1) is an absolute strength, not a rank: the cosine relevance of the embedding
search or the scaled BM25 score of the exact-word search, whichever is higher, and never more
than the hit ranked before it. So the list is always sorted by relevance, and a chunk that is
merely the nearest of a bad lot is shown as weak (for example 0.09), not as "50%".

## 7. Thresholds

| Setting (env var) | Default | Meaning |
|---|---|---|
| `RETRIEVAL_MODE` | `hybrid` | `hybrid`, `semantic` or `lexical` |
| `RETRIEVAL_MIN_LEXICAL_COVERAGE` | `0.5` | Coverage floor of the exact-word search (§4) |
| `RETRIEVAL_MIN_SEMANTIC_RELEVANCE` | `0.0` (off) | Cosine relevance an embedding hit needs |

**The embedding floor is off, on purpose.** The scale of cosine relevance belongs to the
embedding model. With the two offline embeddings we could measure, real evidence and the best
wrong hit overlap (medians 0.19 and 0.13 with the stand-in), and a floor of 0.15 cut recall@5
from 0.62 to 0.48. A floor for the live model (`openai/text-embedding-3-small`) has **not been
calibrated: no live run was made** (no budget). Until then:

- A chunk with **zero** similarity is never returned, whatever the floor.
- Otherwise the embedding search returns its nearest chunks however weak, as it always did.
  **The default hybrid search therefore does not answer "nothing found" by itself.** What
  protects against inventing experience from a weak hit is, as before, the LLM grader in
  `app/agent/nodes/evidence.py` and the rule that fit assessments and claims may only cite
  graded chunk ids, plus the low `relevance` shown with a weak hit (§6).
- The exact-word search alone does say "nothing found": 13 of 15 no-evidence queries in the
  labelled set return no hit in `lexical` mode.
- To calibrate: run `uv run python -m evals.retrieval.run --embeddings live --i-accept-cost`.
  It prints the cosine relevance of labelled evidence and of the best wrong hit; if the two
  are apart, set `RETRIEVAL_MIN_SEMANTIC_RELEVANCE` between them and re-run with
  `--semantic-floor <value>` to see what it costs.

## 8. Only the current user's documents

- Each user has their own Chroma collection (`app/rag/ingest.py`, `collection_name`); the
  store is opened for `current_namespace()` and never for an id a client sent.
- Both searches work on that one collection object: the embedding search queries it, and the
  exact-word index is built from the chunks **read from it in the same call**.
- The exact-word index cache is the classic place to leak, so it has two locks on it:
  1. **Key:** `(collection UUID, INDEX_VERSION)`. Chroma gives every collection its own UUID;
     a deleted and re-created collection gets a new one.
  2. **Content check:** an entry is only used if its fingerprint equals the fingerprint of the
     chunks just read from the caller's collection (BLAKE2b over every chunk's id, file name,
     type and full text). Even with a wrong key, another user's index cannot be served
     (`tests/test_retrieval_hybrid.py::test_a_wrong_cache_key_still_cannot_leak`).
- **Invalidation** is the same content check: any change to the user's documents (added,
  deleted, replaced by a file with as many chunks, or changed by another server process)
  changes the fingerprint, and the next search rebuilds the index. In addition `ingest_file`,
  `delete_document_chunks` and `clear_knowledge_base` drop the cached index at once, so the
  text of a deleted document does not stay in memory.
- The cache is thread-safe (one lock around the table, indexes are immutable, builds happen
  outside the lock) and holds at most 64 knowledge bases (least recently used goes first).

Cost of this design: the exact-word search reads all of the user's chunks from Chroma on
every query. Measured on this laptop with a fake embedding: 0.9 ms per query for 100 chunks,
7 ms for 500, 15 ms for 2,000; building the index after a change takes 14 / 72 / 287 ms once.
A user's knowledge base is typically well under 500 chunks (the demo persona has 21).

## 9. When the embedding provider fails

`retrieve` catches the typed errors of `app/utils/errors.py` and the provider's own errors
around the one embedding call, and then:

- returns the exact-word hits with `degraded=True`, `mode_used="lexical"`,
  `degraded_code` (the typed error's code: `ai_service_unavailable`, `ai_rate_limited`,
  `ai_auth_failed`, `configuration_error`) and a `degraded_message` that is safe to show;
- logs one warning with the error code and type (never the query);
- does **not** raise, so a fit analysis continues with what exact words can find;
- also works with no API key at all: the knowledge base is then opened read-only.

`search_evidence` returns an `EvidenceList`: a normal `list[Evidence]` whose `.degraded` and
`.degraded_message` say the same. Errors that are not provider failures (a bug) still raise.

The limit: with only exact words, paraphrased evidence is not found, and a long query may
return nothing. That is why the flag exists: "no evidence" from a degraded search is not a
finding.

## 10. Operating it

| Situation | Do |
|---|---|
| Embedding provider outage | Nothing: searches degrade by themselves. To stop paying for failing calls, set `RETRIEVAL_MODE=lexical` |
| Suspected problem with hybrid ranking | `RETRIEVAL_MODE=semantic` gives the previous search |
| Tokenizer or scoring changed | Raise `INDEX_VERSION` in `app/rag/lexical.py` (cached indexes are then rebuilt) |
| Check quality after a change | `uv run python -m evals.retrieval.run --embeddings offline` and `uv run pytest tests/test_retrieval_eval.py` |

Hybrid search needs no migration and no re-indexing: the exact-word index is built in memory
from the chunks that are already in Chroma.

## 11. Known limits

- **Not measured with a real embedding model.** Everything in EVALUATION.md §10 was measured
  with deterministic offline stand-ins. Whether hybrid beats real semantic search on
  paraphrases and across German and English is open.
- **No calibrated "nothing found" in the default mode** (§7).
- **Negation is invisible to retrieval.** "I wrote no React code" is returned for "React" by
  every mode (7 or 8 of 8 such cases). The grader has to reject it.
- **Long synonym lists** ("Kubernetes container orchestration k8s Helm") rarely pass the
  coverage floor, so for the query planner's style of query the exact-word search often stays
  silent and the result is the embedding result.
- **No stemming** also means "incident" does not match "incidents" by exact words; the
  embedding search has to find it.
- **Callers do not yet show the degraded flag.** `app/agent/deps.py`, the evidence node and
  the `search_my_experience` tool still treat the result as a plain list.
