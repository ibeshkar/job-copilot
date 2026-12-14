# What: the "Quick skills check" of a job listing: which of the listing's skills appear, word
#       for word, in the user's own indexed documents, and where.
# Why: Find jobs shows at a glance whether a role fits, without a paid model run. It is a
#      *word* match, so it says so: every ✓ cites the chunk (document name and line) it came
#      from, a skill without a literal match is "not found in your documents", never a guess,
#      and the full, evidence-based fit analysis stays one click away. No model or embedding
#      is called: the knowledge base is opened without an embedding function and searched
#      with the exact-word index (app/rag/lexical.py).
# Used by: app/discovery/service.py (`skills_check`), the endpoint
#          GET /discovery/listings/{id}/skills-check (app/api/routers/discovery.py).
#
# A listing's skills are its tags (minus words that are not skills, such as "Remote") plus the
# terms of SKILL_VOCABULARY that appear in its title or description. The result is cached per
# user, listing content and knowledge-base fingerprint, so a changed CV is checked again and a
# repeated view costs one read of the user's chunks.

import hashlib
import json
import re
import threading
from collections import OrderedDict
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.rag.lexical import INDEX_VERSION, IndexedChunk, LexicalIndex, Term, analyze, fingerprint

# Raise when the vocabulary or the matching changes, so cached results are not reused.
SKILLS_VERSION = 1

MAX_SKILLS = 12  # shown per listing: tags first, then vocabulary terms in text order
SNIPPET_MAX_CHARS = 160
MAX_CACHED_RESULTS = 512

# Tags that describe the job, not a skill.
NOT_SKILLS = frozenset(
    """
    remote hybrid onsite on-site office full-time fulltime part-time parttime permanent
    contract freelance internship intern junior mid senior lead principal staff manager
    engineering development software it backend frontend fullstack full-stack mobile
    germany berlin munich hamburg europe english german deutsch
    working-student werkstudent vollzeit teilzeit festanstellung home-office homeoffice
    """.split()  # noqa: SIM905 (a word list is easier to review as plain text)
)

# Skills looked for in a listing's title and text. Names that are also ordinary English or
# German words ("Go", "R", "C", "React", "Rest", "Room", "Spark") are left out, so prose such
# as "the rest of the team" is not read as a skill; a listing's own tags can still name them.
# fmt: off
SKILL_VOCABULARY: tuple[str, ...] = (
    # languages
    "Kotlin", "Java", "Swift", "Objective-C", "Dart", "Python", "TypeScript", "JavaScript",
    "Golang", "Rust", "Scala", "Ruby", "PHP", "C++", "C#", ".NET", "SQL", "Elixir", "Haskell",
    # mobile
    "Android", "iOS", "Jetpack Compose", "Coroutines", "Kotlin Multiplatform", "Flutter",
    "React Native", "SwiftUI", "UIKit", "Hilt", "Dagger", "Retrofit", "RxJava", "WorkManager",
    "Gradle", "Firebase", "Espresso",
    # web and backend
    "Angular", "Vue", "Next.js", "Node.js", "Django", "Flask", "FastAPI", "Spring Boot",
    "GraphQL", "gRPC", "Kafka", "RabbitMQ",
    # data
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Airflow", "dbt", "Pandas",
    "TensorFlow", "PyTorch",
    # infrastructure and practice
    "Docker", "Kubernetes", "Terraform", "AWS", "GCP", "Azure", "Linux", "CI/CD",
    "GitHub Actions", "Jenkins", "Git", "Microservices", "TDD", "Scrum", "Kanban",
)
# fmt: on


@dataclass(frozen=True)
class SkillEvidence:
    chunk_id: str
    doc_name: str
    snippet: str  # the line of the chunk that contains the skill (plain text, trimmed)


@dataclass(frozen=True)
class SkillResult:
    skill: str
    source: Literal["tag", "title", "description"]
    status: Literal["found", "not_found"]
    evidence: SkillEvidence | None = None


@dataclass(frozen=True)
class SkillsCheck:
    skills: tuple[SkillResult, ...]
    chunks_indexed: int  # 0: the user has no indexed documents


def _key(terms: Sequence[Term]) -> tuple[str, ...]:
    return tuple(token for term in terms for token in (term.joined or "+".join(term.parts),))


def _contains_phrase(text_terms: Sequence[Term], phrase: Sequence[Term]) -> bool:
    """True when `phrase` occurs in `text_terms` as consecutive terms."""
    wanted, have = _key(phrase), _key(text_terms)
    if not wanted:
        return False
    size = len(wanted)
    return any(have[i : i + size] == wanted for i in range(len(have) - size + 1))


def _is_skill_tag(tag: str) -> bool:
    """False for tags that describe the job, not a skill ("Full Time", "Remote", "Berlin")."""
    words = _SEPARATORS.sub("-", tag.strip().lower())
    if not words or len(words) > 40:
        return False
    return words not in NOT_SKILLS and words.replace("-", "") not in NOT_SKILLS


def listing_skills(title: str, description: str, tags: Sequence[str]) -> list[tuple[str, str]]:
    """The listing's skills as (name, where it was found), tags first, without repeats
    (judged by their words, so "kotlin" after the tag "Kotlin" is not listed twice)."""
    seen: set[tuple[str, ...]] = set()
    out: list[tuple[str, str]] = []

    def add(name: str, source: str) -> None:
        key = _key(analyze(name))
        if key and key not in seen and len(out) < MAX_SKILLS:
            seen.add(key)
            out.append((name, source))

    for tag in tags:
        if _is_skill_tag(tag):
            add(tag.strip(), "tag")
    title_terms, text_terms = analyze(title), analyze(description)
    found: list[tuple[int, str, str]] = []  # (position, name, source) to keep text order
    for name in SKILL_VOCABULARY:
        phrase = analyze(name)
        if _contains_phrase(title_terms, phrase):
            found.append((-1, name, "title"))
        elif _contains_phrase(text_terms, phrase):
            found.append((_first_position(text_terms, phrase), name, "description"))
    for _position, name, source in sorted(found, key=lambda item: item[0]):
        add(name, source)
    return out


def _first_position(text_terms: Sequence[Term], phrase: Sequence[Term]) -> int:
    wanted, have = _key(phrase), _key(text_terms)
    size = len(wanted)
    for i in range(len(have) - size + 1):
        if have[i : i + size] == wanted:
            return i
    return len(have)


_SPACES = re.compile(r"\s+")
_SEPARATORS = re.compile(r"[\s_]+")
# A list marker at the start of a quoted line ("• Built…", "- Built…") is not part of it.
_BULLET = re.compile(r"^[•·▪◦‣*–—-]+\s*")


def _snippet(text: str, skill: str) -> str:
    """The first line of `text` that has every word of `skill`, trimmed for display."""
    wanted = {token for term in analyze(skill) for token in term.tokens}
    best = ""
    for line in text.splitlines():
        tokens = {token for term in analyze(line) for token in term.tokens}
        if wanted and wanted <= tokens:
            best = line
            break
    if not best:
        best = text
    best = _BULLET.sub("", _SPACES.sub(" ", best).strip())
    if len(best) > SNIPPET_MAX_CHARS:
        best = best[: SNIPPET_MAX_CHARS - 1].rstrip() + "…"
    return best


def check(skills: Sequence[tuple[str, str]], chunks: Sequence[IndexedChunk]) -> SkillsCheck:
    """Look each skill up, word for word, in `chunks` (one user's knowledge base).

    A skill is found when one chunk contains all of its words (BM25 with full coverage); the
    best such chunk is cited.
    """
    index = LexicalIndex(chunks)
    results = []
    for name, source in skills:
        hits = index.search(name, 1, min_coverage=1.0)
        if hits:
            chunk = hits[0].chunk
            evidence = SkillEvidence(
                chunk_id=chunk.chunk_id, doc_name=chunk.doc_name, snippet=_snippet(chunk.text, name)
            )
            results.append(SkillResult(name, source, "found", evidence))  # type: ignore[arg-type]
        else:
            results.append(SkillResult(name, source, "not_found"))  # type: ignore[arg-type]
    return SkillsCheck(skills=tuple(results), chunks_indexed=len(chunks))


def listing_fingerprint(title: str, description: str, tags: Sequence[str]) -> str:
    """A hash of what the skills are read from, so an updated listing is checked again."""
    data = json.dumps([title, description, list(tags)], ensure_ascii=False).encode("utf-8")
    return hashlib.blake2b(data, digest_size=16).hexdigest()


class SkillsCheckCache:
    """Results per (user, listing, listing content, knowledge base content). Thread-safe."""

    def __init__(self, max_entries: int = MAX_CACHED_RESULTS) -> None:
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: OrderedDict[Hashable, SkillsCheck] = OrderedDict()
        self.hits = 0

    @staticmethod
    def key(
        user_id: int, listing_id: int, listing_print: str, chunks: Sequence[IndexedChunk]
    ) -> Hashable:
        return (
            user_id,
            listing_id,
            listing_print,
            fingerprint(chunks),
            INDEX_VERSION,
            SKILLS_VERSION,
        )

    def get(self, key: Hashable) -> SkillsCheck | None:
        with self._lock:
            found = self._entries.get(key)
            if found is not None:
                self._entries.move_to_end(key)
                self.hits += 1
            return found

    def put(self, key: Hashable, value: SkillsCheck) -> None:
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self.hits = 0


CACHE = SkillsCheckCache()
