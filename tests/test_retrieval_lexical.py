# What: tests for the exact-word search (app/rag/lexical.py): the tokenizer, the BM25 index,
#       the coverage floor and the index cache.
# Why: a tokenizer that merges "C#" into "C", or a cache that serves an old index, would put
#      wrong evidence in front of the user without any error. These are plain unit tests: no
#      vector store, no embeddings.
# Used by: pytest.

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.rag.lexical import (
    IndexedChunk,
    LexicalIndex,
    LexicalIndexCache,
    Term,
    analyze,
    chunk_order,
    fingerprint,
    tokenize,
)


def _chunk(chunk_id: str, text: str, doc_type: str = "cv") -> IndexedChunk:
    return IndexedChunk(
        chunk_id=chunk_id, doc_name=chunk_id.split("#")[0], doc_type=doc_type, text=text
    )


def _index(*texts: str) -> LexicalIndex:
    return LexicalIndex([_chunk(f"cv.md#{i}", text) for i, text in enumerate(texts)])


def _ids(index: LexicalIndex, query: str, **kwargs) -> list[str]:
    return [hit.chunk.chunk_id for hit in index.search(query, 10, **kwargs)]


# ---------------------------------------------------------------- tokenizer


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("C++", ["c++"]),
        ("C#", ["c#"]),
        ("C", ["c"]),
        ("C++, C# and C", ["c++", "c#", "c"]),
        ("F#", ["f#"]),
        (".NET", [".net"]),
        (".NET 8", [".net", "8"]),
        ("Node.js", ["node", ".js", "nodejs"]),
        ("ASP.NET Core", ["asp", ".net", "aspnet", "core"]),
        ("CI/CD", ["ci", "cd", "cicd"]),
        ("AWS", ["aws"]),
        ("ISO 27001", ["iso", "27001"]),
        ("ISO27001", ["iso", "27001", "iso27001"]),
        ("ISO/IEC 27001:2022", ["iso", "iec", "isoiec", "27001", "2022"]),
        ("B2", ["b2"]),
        ("B2B", ["b2b"]),
        ("Python 3.11", ["python", "3.11"]),
        ("REQ-2024-0815", ["req", "2024", "0815", "req20240815"]),
        ("JR10432", ["jr", "10432", "jr10432"]),
        ("R&D", ["r&d"]),
        ("S3, EC2, k8s", ["s3", "ec2", "k8s"]),
        ("Senior Data Engineer", ["senior", "data", "engineer"]),
    ],
)
def test_skill_tokens_stay_intact(text: str, expected: list[str]) -> None:
    assert tokenize(text) == expected


def test_tokenizer_is_case_insensitive() -> None:
    assert tokenize("AWS aws Aws") == ["aws", "aws", "aws"]
    assert tokenize("KUBERNETES") == tokenize("kubernetes")
    assert tokenize(".net") == tokenize(".NET")


def test_punctuation_around_a_skill_does_not_change_it() -> None:
    assert tokenize("(C#)") == ["c#"]
    assert tokenize("Tools: C#.") == ["tools", "c#"]
    assert tokenize("C++, Rust, Go.") == ["c++", "rust", "go"]
    assert tokenize("We use .NET.") == ["use", ".net"]


def test_no_stemming_distinct_skills_stay_distinct() -> None:
    """A stemmer would merge these pairs; exact search must not."""
    assert set(tokenize("Java")).isdisjoint(tokenize("JavaScript"))
    assert set(tokenize("C")).isdisjoint(tokenize("C++"))
    assert set(tokenize("C")).isdisjoint(tokenize("C#"))
    assert set(tokenize("C#")).isdisjoint(tokenize("C++"))
    assert set(tokenize("B2")).isdisjoint(tokenize("B2B"))
    assert set(tokenize("B1")).isdisjoint(tokenize("B2"))
    assert tokenize("AWS") == ["aws"]  # not cut down to "aw"
    assert tokenize("Kubernetes") == ["kubernetes"]
    assert set(tokenize("Go")).isdisjoint(tokenize("Google"))


def test_spelling_variants_of_one_name_share_a_token() -> None:
    assert (
        "cicd" in tokenize("CI/CD") and "cicd" in tokenize("CI-CD") and "cicd" in tokenize("CICD")
    )
    assert "nodejs" in tokenize("Node.js") and "nodejs" in tokenize("NodeJS")
    assert "frontend" in tokenize("front-end") and "frontend" in tokenize("Frontend")
    assert "c#" in tokenize("CSharp") and ".net" in tokenize("dotnet") and "c++" in tokenize("cpp")
    assert "jr10432" in tokenize("JR-10432") and "jr10432" in tokenize("JR10432")
    assert {"iso", "27001"} <= set(tokenize("ISO-27001")) & set(tokenize("ISO27001"))


def test_german_text_umlauts_and_stopwords() -> None:
    assert tokenize("Geschäftsführer") == ["geschaeftsfuehrer"]
    assert tokenize("Geschaeftsfuehrer") == ["geschaeftsfuehrer"]
    assert tokenize("Straße") == ["strasse"]
    assert tokenize("Führung eines Teams von 6 Entwicklern und Entwicklerinnen") == [
        "fuehrung",
        "teams",
        "6",
        "entwicklern",
        "entwicklerinnen",
    ]
    assert tokenize("IT-Projektleiterin") == ["it", "projektleiterin", "itprojektleiterin"]
    assert tokenize("Softwareentwickler (m/w/d), z.B. für Java") == ["softwareentwickler", "java"]


def test_stopwords_never_swallow_a_skill() -> None:
    assert tokenize("it is in the team") == ["team"]
    assert tokenize("IT support") == ["it", "support"]  # in capitals it is a field, not a pronoun
    assert tokenize("Go, C and R") == ["go", "c", "r"]
    assert tokenize("e.g. the A/B test") == ["ab", "test"]


def test_accents_and_possessives() -> None:
    assert tokenize("résumé") == ["resume"]
    assert tokenize("Bachelor's degree") == ["bachelor", "degree"]


def test_analyze_groups_the_parts_of_a_compound() -> None:
    assert analyze("CI/CD") == [Term(parts=("ci", "cd"), joined="cicd")]
    assert analyze("Python") == [Term(parts=("python",))]
    assert analyze("the of and") == []
    assert analyze("") == []


# ---------------------------------------------------------------- index


def test_exact_token_finds_only_the_chunk_that_has_it() -> None:
    index = _index(
        "Wrote the gateway in C++17 for trucks.",
        "Designed the REST API in C# on ASP.NET Core.",
        "The crane software was written in C by a supplier.",
        "Supported 12 B2B customer workshops.",
        "French: B2 (DELF B2, 2018)",
    )

    assert _ids(index, "C#") == ["cv.md#1"]
    assert _ids(index, "C++") == ["cv.md#0"]
    assert _ids(index, "C") == ["cv.md#2"]
    assert _ids(index, "B2") == ["cv.md#4"]
    assert _ids(index, "B2B") == ["cv.md#3"]
    assert _ids(index, ".NET") == ["cv.md#1"]


def test_search_is_case_insensitive_and_handles_spelling_variants() -> None:
    index = _index(
        "Rebuilt the CI/CD pipeline.", "ISO/IEC 27001 Lead Implementer", "Node.js services"
    )

    assert _ids(index, "ci/cd") == ["cv.md#0"]
    assert _ids(index, "CICD") == ["cv.md#0"]
    assert _ids(index, "iso 27001") == ["cv.md#1"]
    assert _ids(index, "ISO27001") == ["cv.md#1"]
    assert _ids(index, "nodejs") == ["cv.md#2"]


def test_better_matches_rank_first_and_ties_keep_document_order() -> None:
    index = _index(
        "Kafka consumers in Python.",
        "Kafka and more Kafka: partitioning Kafka topics.",
        "Nothing about streaming here.",
        "Kafka consumers in Python.",
    )

    hits = index.search("Kafka", 10)

    assert [h.chunk.chunk_id for h in hits] == ["cv.md#1", "cv.md#0", "cv.md#3"]
    assert hits[0].score > hits[1].score == hits[2].score
    assert all(0.0 <= h.relevance <= 1.0 and h.coverage == 1.0 for h in hits)


def test_scores_are_never_negative_even_for_a_word_in_every_chunk() -> None:
    """Classic Okapi idf is negative for a word in most chunks; a one-chunk CV is the norm."""
    one_chunk = _index("Python developer with SQL.")
    hits = one_chunk.search("Python", 5)
    assert len(hits) == 1 and hits[0].score > 0

    everywhere = _index("Python one", "Python two", "Python three")
    assert all(hit.score > 0 for hit in everywhere.search("Python", 5))


def test_coverage_floor_rejects_a_near_miss() -> None:
    """Sharing "ISO" with the query is not evidence of another ISO standard."""
    index = _index(
        "ISO/IEC 27001 Lead Implementer, 2022.",
        "Took part in the ISO 9001 quality audit.",
        "Built a planning service.",
    )

    assert _ids(index, "ISO 13485", min_coverage=0.5) == []
    assert _ids(index, "ISO 27001", min_coverage=0.5) == ["cv.md#0"]
    # Without the floor, any chunk that shares a word is returned.
    assert set(_ids(index, "ISO 13485")) == {"cv.md#0", "cv.md#1"}


def test_query_without_searchable_words_or_matches_returns_nothing() -> None:
    index = _index("Python developer.")

    assert index.search("", 5) == []
    assert index.search("the and of", 5) == []
    assert index.search("Haskell", 5) == []
    assert index.search("Python", 0) == []
    assert LexicalIndex([]).search("Python", 5) == []


def test_doc_type_filter() -> None:
    index = LexicalIndex(
        [_chunk("cv.md#0", "Python", "cv"), _chunk("readme.md#0", "Python", "project")]
    )

    assert _ids(index, "Python", doc_types=["project"]) == ["readme.md#0"]
    assert _ids(index, "Python", doc_types=["letter"]) == []


def test_chunk_order_sorts_numerically() -> None:
    ids = ["cv.md#10", "cv.md#9", "a.md#0", "cv.md#2"]
    assert sorted(ids, key=chunk_order) == ["a.md#0", "cv.md#2", "cv.md#9", "cv.md#10"]
    assert chunk_order("user-note") == ("user-note", -1)


# ---------------------------------------------------------------- fingerprint and cache


def test_fingerprint_changes_with_any_change_of_content() -> None:
    base = [_chunk("cv.md#0", "Python"), _chunk("cv.md#1", "SQL")]

    assert fingerprint(base) == fingerprint(list(reversed(base)))  # order does not matter
    assert fingerprint(base) != fingerprint(base[:1])  # a chunk removed
    assert fingerprint(base) != fingerprint([*base, _chunk("cv.md#2", "Go")])  # one added
    # Same ids and same count, other text: the case a count-based check would miss.
    assert fingerprint(base) != fingerprint(
        [_chunk("cv.md#0", "Python"), _chunk("cv.md#1", "NoSQL")]
    )
    assert fingerprint(base) != fingerprint(
        [_chunk("cv.md#0", "Python", "project"), _chunk("cv.md#1", "SQL")]
    )
    # Field borders are part of the hash: ("ab", "c") is not ("a", "bc").
    assert fingerprint([_chunk("a#0", "bc")]) != fingerprint([_chunk("a#0b", "c")])


def test_cache_reuses_an_index_only_for_the_same_key_and_content() -> None:
    cache = LexicalIndexCache()
    alice = [_chunk("cv.md#0", "ISO 27001 auditor")]
    bob = [_chunk("cv.md#0", "Florist and gardener")]

    first = cache.get("kb-alice", fingerprint(alice), lambda: LexicalIndex(alice))
    again = cache.get("kb-alice", fingerprint(alice), lambda: pytest.fail("must not rebuild"))
    assert again is first and cache.builds == 1

    # Another knowledge base with the same chunk ids gets its own index.
    other = cache.get("kb-bob", fingerprint(bob), lambda: LexicalIndex(bob))
    assert other is not first and cache.builds == 2
    assert other.search("ISO", 5) == []

    # Even if a bug handed Bob Alice's key, the content check refuses Alice's index.
    leaked = cache.get("kb-alice", fingerprint(bob), lambda: LexicalIndex(bob))
    assert leaked.search("ISO", 5) == [] and cache.builds == 3


def test_cache_rebuilds_when_the_content_changes_and_forgets_on_request() -> None:
    cache = LexicalIndexCache()
    old = [_chunk("cv.md#0", "Python")]
    new = [_chunk("cv.md#0", "Rust")]

    cache.get("kb", fingerprint(old), lambda: LexicalIndex(old))
    index = cache.get("kb", fingerprint(new), lambda: LexicalIndex(new))
    assert _ids(index, "Rust") == ["cv.md#0"] and _ids(index, "Python") == []
    assert len(cache) == 1  # the old index is replaced, not kept beside the new one

    cache.forget("kb")
    assert "kb" not in cache and len(cache) == 0
    cache.forget("kb")  # forgetting twice is fine


def test_cache_drops_the_least_recently_used_entry() -> None:
    cache = LexicalIndexCache(max_entries=2)
    chunks = [_chunk("cv.md#0", "Python")]
    for key in ("a", "b"):
        cache.get(key, fingerprint(chunks), lambda: LexicalIndex(chunks))
    cache.get("a", fingerprint(chunks), lambda: pytest.fail("cached"))  # "a" is now the newest
    cache.get("c", fingerprint(chunks), lambda: LexicalIndex(chunks))

    assert "a" in cache and "c" in cache and "b" not in cache


def test_cache_is_safe_under_concurrent_use() -> None:
    """Many threads, two knowledge bases, changing content: every caller gets an index built
    from exactly the content it asked for."""
    cache = LexicalIndexCache()
    contents = {
        ("alice", version): [_chunk("cv.md#0", f"alice secret{version} ISO 27001")]
        for version in range(3)
    } | {
        ("bob", version): [_chunk("cv.md#0", f"bob flowers{version} gardening")]
        for version in range(3)
    }
    start = threading.Barrier(8)

    def worker(seed: int) -> list[str]:
        start.wait()
        problems = []
        for step in range(200):
            user = ("alice", "bob")[(seed + step) % 2]
            version = (seed * 7 + step) % 3
            chunks = contents[(user, version)]
            index = cache.get(f"kb-{user}", fingerprint(chunks), lambda c=chunks: LexicalIndex(c))
            if index.chunks != tuple(chunks):
                problems.append(f"{user} v{version} got {index.chunks[0].text!r}")
        return problems

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(8)))

    assert [problem for result in results for problem in result] == []
    assert len(cache) == 2
