# What: the exact-word half of evidence search: a tokenizer that keeps skill spellings such as
#       "C++", "C#", ".NET", "Node.js" and "CI/CD" apart from ordinary words, a small BM25 index
#       over one user's chunks, and a thread-safe cache of those indexes.
# Why: embeddings find equivalent wording but blur exact tokens: "ISO 27001" and "ISO 9001", "B1"
#      and "B2", "C" and "C#" look alike to them. A certificate, a tool name or a job title has
#      to match literally. The index is rebuilt whenever the user's documents change, so it can
#      never quote text that is no longer in the knowledge base.
# Used by: app/rag/retriever.py (the lexical arm of `retrieve`), app/rag/ingest.py (drops a
#          cached index when documents are removed), evals/retrieval/, tests/test_retrieval_*.py.

import hashlib
import math
import re
import threading
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

# Part of every cache key. Raise it when `tokenize` or the scoring changes, so indexes built
# by older code are not reused.
INDEX_VERSION = 1

# BM25 constants (the usual defaults): K1 limits how much a repeated word adds, B how strongly
# long chunks are penalised. Our chunks all have about the same length, so B matters little.
BM25_K1 = 1.5
BM25_B = 0.75

MAX_CACHED_INDEXES = 64

# ---------------------------------------------------------------- tokenizer

# German umlauts are written out ("Geschäftsführer" = "Geschaeftsfuehrer"); other accents are
# dropped ("résumé" = "resume"). Case is kept here because "IT" and "it" differ (see below).
_UMLAUTS = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "ẞ": "SS"}
)
_POSSESSIVE = re.compile(r"(?<=[^\W_])['’]s\b")

# One letter-or-digit run, or a name that is spelled with a symbol: "c++" / "g++", a single
# letter and "#" ("c#", "f#"), or two letters around "&" ("r&d", "m&a").
_SEGMENT = (
    r"(?:[^\W_]+\+\+"
    r"|(?<![^\W_])[A-Za-z]\#"
    r"|(?<![^\W_])[A-Za-z]&[A-Za-z](?![^\W_])"
    r"|[^\W_]+)"
)
# Segments joined by "." "/" or "-" form one chain: "node.js", "ci/cd", "req-2024-0815",
# "full-stack". A dot in front (".net") belongs to the chain when nothing precedes it.
_CHAIN = re.compile(rf"(?:(?<![^\W_.])\.(?=[A-Za-z]))?{_SEGMENT}(?:[./-]{_SEGMENT})*")
_SEPARATOR = re.compile(r"([./-])")
# "iso27001", "jr10432": letters glued to a number. Also indexed as its two halves, so the
# spellings "ISO 27001", "ISO-27001" and "ISO27001" all find each other. Short forms such as
# "b2", "s3", "ec2", "k8s" or "python3" are single names and stay whole.
_GLUED_ID = re.compile(r"([a-z]{2,})(\d{3,})")

MAX_JOINED_SEGMENTS = 4  # longer chains are paths or URLs, not names

# Other spellings of names that contain a symbol.
_ALIASES = {"csharp": "c#", "cpp": "c++", "dotnet": ".net", "fsharp": "f#"}

# Common words carry no evidence. The list is deliberately short and holds no word that is
# also a skill ("go", "c", "r" stay searchable).
STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have he her his how
    i if in into is it its me my no not of on or our she so some such than that the their then
    these they this those to was we were what when where which who will with would you your
    also any all about over
    ab aber als am an auch auf aus bei bin bis bzw da das dass dem den der des die durch ein
    eine einem einen einer eines er es fuer hat hatte haben ich im in ist kann koennen mein
    meine mit nach nicht noch nur oder sehr sich sie sind sowie ueber um und unser unter vom von
    vor war waren werden wie wir wird wurde wurden zu zum zur
    """.split()  # noqa: SIM905 (a word list is easier to read and review as plain text)
)
# Written in capitals these are names, not the stopwords "it", "or", "es", "us": information
# technology, operations research, Elasticsearch, the United States.
_CAPITALISED_NAMES = frozenset({"IT", "OR", "ES", "US"})
# Abbreviations whose letters are joined by dots or slashes: "e.g.", "i.e.", "z.B.", "d.h.",
# "u.a.", "(m/w/d)".
_ABBREVIATIONS = frozenset({"eg", "ie", "zb", "dh", "ua", "mwd", "wmd", "mfd"})


@dataclass(frozen=True)
class Term:
    """One searchable unit of a text.

    A plain word has one part ("python"). A chain has its parts and a joined spelling:
    "CI/CD" → parts ("ci", "cd"), joined "cicd"; "ISO27001" → parts ("iso", "27001"), joined
    "iso27001". A chunk contains the term if it has the joined spelling or all the parts.
    """

    parts: tuple[str, ...]
    joined: str | None = None

    @property
    def tokens(self) -> tuple[str, ...]:
        """Everything that is written to (or looked up in) the index for this term."""
        return self.parts if self.joined is None else (*self.parts, self.joined)


def _fold(text: str) -> str:
    """Light normalisation that keeps case: compatibility forms, umlauts written out, other
    accents removed, possessive "'s" dropped."""
    text = unicodedata.normalize("NFKC", text).translate(_UMLAUTS)
    decomposed = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _POSSESSIVE.sub("", text)


def _is_stopword(raw: str) -> bool:
    return raw.lower() in STOPWORDS and raw not in _CAPITALISED_NAMES


def _chain_term(raw: str) -> Term | None:
    """Turn one chain of the text into a term, or None if nothing searchable is left."""
    leading_dot = raw.startswith(".")
    pieces = _SEPARATOR.split(raw[1:] if leading_dot else raw)
    segments, separators = pieces[0::2], pieces[1::2]

    if len(segments) == 1:
        token = ("." if leading_dot else "") + segments[0].lower()
        token = _ALIASES.get(token, token)
        if _is_stopword(segments[0]) and not leading_dot:
            return None
        glued = _GLUED_ID.fullmatch(token)
        if glued:
            return Term(parts=(glued.group(1), glued.group(2)), joined=token)
        return Term(parts=(token,))

    lowered = [segment.lower() for segment in segments]
    if all(segment.isdigit() for segment in lowered):
        # A version or decimal stays whole ("3.11"); a date or range is just its numbers.
        if set(separators) == {"."}:
            return Term(parts=(raw.lower(),))
        return Term(parts=tuple(lowered))

    plain = all(segment.isalnum() for segment in lowered)
    joined = "".join(lowered) if plain and len(lowered) <= MAX_JOINED_SEGMENTS else None
    if joined is not None and all(len(segment) == 1 for segment in lowered):
        # "e.g", "m/w/d", "a/b": only the joined spelling means anything.
        return None if joined in _ABBREVIATIONS else Term(parts=(), joined=joined)

    parts = []
    for index, segment in enumerate(segments):
        if _is_stopword(segment):
            continue
        # The part after a dot keeps the dot: "asp.net" contains ".net", "node.js" ".js".
        dotted = (index > 0 and separators[index - 1] == ".") or (index == 0 and leading_dot)
        parts.append(("." if dotted else "") + lowered[index])
    if joined is not None:
        joined = _ALIASES.get(joined, joined)
    if not parts and joined is None:
        return None
    return Term(parts=tuple(parts), joined=joined)


def analyze(text: str) -> list[Term]:
    """Split a text into searchable terms, in order (repeats are kept).

    English and German; case-insensitive; no stemming, so "Java" never matches "JavaScript"
    and "AWS" is not cut down to "aw".

    Examples:
        "C++ and C#"      → c++ · c#
        ".NET 8, Node.js" → .net · 8 · node+.js (joined "nodejs")
        "CI/CD"           → ci+cd (joined "cicd"), the same for "CI-CD"
        "ISO 27001"       → iso · 27001 ; "ISO27001" → iso+27001 (joined "iso27001")
        "IT-Projektleiterin" → it+projektleiterin (joined "itprojektleiterin")
    """
    terms = []
    for match in _CHAIN.finditer(_fold(text)):
        term = _chain_term(match.group())
        if term is not None:
            terms.append(term)
    return terms


def tokenize(text: str) -> list[str]:
    """The tokens of a text as they are stored in the index (parts and joined spellings)."""
    return [token for term in analyze(text) for token in term.tokens]


# ---------------------------------------------------------------- index


@dataclass(frozen=True)
class IndexedChunk:
    """One chunk of the knowledge base, as read from the vector store."""

    chunk_id: str  # "<doc_name>#<index>", the id that fit assessments and claims cite
    doc_name: str
    doc_type: str
    text: str


@dataclass(frozen=True)
class LexicalHit:
    """A chunk found by exact words."""

    chunk: IndexedChunk
    score: float  # BM25: only comparable within one query
    coverage: float  # 0..1: how much of the query's information is literally in the chunk
    relevance: float  # 0..1: the BM25 score scaled by the query, for display


def chunk_order(chunk_id: str) -> tuple[str, int]:
    """Sort key that puts "cv.md#10" after "cv.md#9"."""
    name, _, index = chunk_id.rpartition("#")
    return (name, int(index)) if name and index.isdigit() else (chunk_id, -1)


def fingerprint(chunks: Iterable[IndexedChunk]) -> str:
    """A hash of the chunks' ids, types and full texts.

    Two knowledge bases have the same fingerprint only if they hold the same chunks, so a
    document that was replaced by one with as many chunks (the ids stay "cv.md#0" …) still
    changes it.
    """
    digest = hashlib.blake2b(digest_size=16)
    for chunk in sorted(chunks, key=lambda c: chunk_order(c.chunk_id)):
        for field in (chunk.chunk_id, chunk.doc_name, chunk.doc_type, chunk.text):
            data = field.encode("utf-8", errors="replace")
            digest.update(len(data).to_bytes(4, "big"))
            digest.update(data)
    return digest.hexdigest()


class LexicalIndex:
    """BM25 over one user's chunks. Built once, never changed afterwards (safe to share
    between threads)."""

    def __init__(self, chunks: Sequence[IndexedChunk]) -> None:
        self.chunks: tuple[IndexedChunk, ...] = tuple(
            sorted(chunks, key=lambda c: chunk_order(c.chunk_id))
        )
        self._frequencies = [Counter(tokenize(chunk.text)) for chunk in self.chunks]
        self._lengths = [sum(counts.values()) for counts in self._frequencies]
        self._average_length = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        postings: dict[str, list[int]] = {}
        for position, counts in enumerate(self._frequencies):
            for token in counts:
                postings.setdefault(token, []).append(position)
        self._postings = postings

    def __len__(self) -> int:
        return len(self.chunks)

    def idf(self, token: str) -> float:
        """How rare a token is in this knowledge base (never negative, also for one chunk).

        ln(1 + (N − n + 0.5) / (n + 0.5)): the form used by Lucene. The classic Okapi form
        goes negative when a word is in more than half of the chunks, which for a one-page
        CV means most words.
        """
        total, containing = len(self.chunks), len(self._postings.get(token, ()))
        return math.log(1.0 + (total - containing + 0.5) / (containing + 0.5))

    def _bm25(self, position: int, tokens: Iterable[str]) -> float:
        counts = self._frequencies[position]
        length_ratio = self._lengths[position] / self._average_length
        norm = BM25_K1 * (1.0 - BM25_B + BM25_B * length_ratio)
        score = 0.0
        for token in tokens:
            frequency = counts.get(token, 0)
            if frequency:
                score += self.idf(token) * frequency * (BM25_K1 + 1.0) / (frequency + norm)
        return score

    def _coverage(self, position: int, terms: Iterable[Term]) -> float:
        """Share of the query's information that is literally in the chunk (0..1).

        Every term weighs as much as its parts are rare. A term counts fully if the chunk
        has its joined spelling ("frontend" for "front-end"), else by the parts it has: a
        chunk about "ISO 9001" covers little of "ISO 27001".
        """
        counts = self._frequencies[position]
        total = covered = 0.0
        for term in terms:
            weights = [self.idf(part) for part in term.parts]
            weight = sum(weights) if weights else self.idf(term.joined or "")
            total += weight
            if term.joined is not None and term.joined in counts:
                covered += weight
            else:
                covered += sum(
                    w for part, w in zip(term.parts, weights, strict=True) if part in counts
                )
        return covered / total if total else 0.0

    def search(
        self,
        query: str,
        k: int,
        *,
        doc_types: Sequence[str] | None = None,
        min_coverage: float = 0.0,
    ) -> list[LexicalHit]:
        """The chunks that best match the words of `query`, best first.

        Args:
            query: free text; tokenized like the chunks.
            k: how many hits to return at most.
            doc_types: only these kinds of documents.
            min_coverage: drop chunks that contain less than this share of the query (see
                `_coverage`). 0 keeps every chunk that shares a word with the query.

        Returns:
            At most `k` hits. Empty if the query has no searchable word or nothing matches.
        """
        terms = list(dict.fromkeys(analyze(query)))
        tokens = list(dict.fromkeys(token for term in terms for token in term.tokens))
        if not tokens or not self.chunks or k <= 0:
            return []

        positions = sorted({p for token in tokens for p in self._postings.get(token, ())})
        if doc_types is not None:
            allowed = set(doc_types)
            positions = [p for p in positions if self.chunks[p].doc_type in allowed]
        ideal = sum(self.idf(token) for token in tokens)

        hits = []
        for position in positions:
            coverage = self._coverage(position, terms)
            if coverage < min_coverage:
                continue
            score = self._bm25(position, tokens)
            hits.append(
                LexicalHit(
                    chunk=self.chunks[position],
                    score=score,
                    coverage=coverage,
                    relevance=min(1.0, score / ideal) if ideal else 0.0,
                )
            )
        # Equal scores keep document order, so results never depend on dict ordering.
        hits.sort(key=lambda hit: (-hit.score, chunk_order(hit.chunk.chunk_id)))
        return hits[:k]


# ---------------------------------------------------------------- cache


class LexicalIndexCache:
    """Keeps the newest index per knowledge base, so a search doesn't tokenize everything again.

    The key says WHICH knowledge base (one user's collection), the fingerprint WHAT is in it.
    An entry is used only if both match the collection that was just read, so one user's index
    is never served for another user's search and a changed knowledge base is always rebuilt.
    Safe to use from many threads.
    """

    def __init__(self, max_entries: int = MAX_CACHED_INDEXES) -> None:
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: OrderedDict[Hashable, tuple[str, LexicalIndex]] = OrderedDict()
        self.builds = 0  # how many indexes were built (tests and diagnostics)

    def get(
        self, key: Hashable, content_fingerprint: str, build: Callable[[], LexicalIndex]
    ) -> LexicalIndex:
        """The index for `key` if it was built from exactly this content, else a new one.

        Args:
            key: identifies the knowledge base, e.g. (collection id, INDEX_VERSION).
            content_fingerprint: `fingerprint(...)` of the chunks that were just read.
            build: creates the index from those chunks; called only on a miss.
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0] == content_fingerprint:
                self._entries.move_to_end(key)
                return entry[1]
        # Built outside the lock: a slow build for one user must not block every other search.
        # Two threads may build the same index at once; both results are equal.
        index = build()
        with self._lock:
            self.builds += 1
            self._entries[key] = (content_fingerprint, index)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return index

    def forget(self, key: Hashable) -> None:
        """Drop the index of one knowledge base (its documents were removed)."""
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __contains__(self, key: Hashable) -> bool:
        with self._lock:
            return key in self._entries


# The process-wide cache used by app/rag/retriever.py.
INDEX_CACHE = LexicalIndexCache()


def collection_key(vectorstore: Any) -> Hashable | None:
    """The cache key of a vector store's collection: its unique id plus the index version.

    Chroma gives every collection its own UUID (a deleted and re-created collection gets a new
    one), and every user has their own collection (see `app.rag.ingest.collection_name`).
    Returns None if the store's collection was deleted.
    """
    try:
        return (str(vectorstore._collection.id), INDEX_VERSION)
    except ValueError:  # langchain-chroma: "Chroma collection not initialized"
        return None


def forget_collection(vectorstore: Any) -> None:
    """Drop the cached index of a store whose documents were changed or deleted.

    Searches are correct without this call (they compare fingerprints). It exists so the text
    of deleted documents does not stay in memory until the next search.
    """
    key = collection_key(vectorstore)
    if key is not None:
        INDEX_CACHE.forget(key)
