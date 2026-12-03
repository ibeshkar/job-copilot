# What: the plain-text tools every offline stand-in shares: reading the data blocks of a
#       rendered prompt, splitting text into sentences and bullet items, turning words into
#       comparable terms (lower case, light stemming, a small English/German synonym table)
#       and measuring how much of a requirement a piece of evidence really contains.
# Why: the offline model is a rule engine, not a language model. Its answers must follow from
#      the text it is given (the posting, the CV snippets, the approved claims), so every rule
#      is built on the same small, deterministic vocabulary. Nothing here is random, reads a
#      clock or depends on Python's per-process `hash()`.
# Used by: app/offline/*.py.

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.offline.errors import OfflineUnsupportedError
from app.prompts.trust import WRAPPER_NAMES, decode

# ---------------------------------------------------------------- reading a prompt

_BLOCK = re.compile(
    r"<(" + "|".join(sorted(WRAPPER_NAMES, key=len, reverse=True)) + r")>\n(.*?)\n</\1>",
    re.DOTALL,
)


def message_text(message: BaseMessage) -> str:
    """A message's content as one string (content can be a list of parts)."""
    content = message.content
    if isinstance(content, str):
        return content
    return " ".join(
        str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content
    )


def read_blocks(text: str) -> dict[str, str]:
    """The application's data blocks in a rendered prompt, decoded: {"job_posting": "…"}.

    Only real tags count. Outside text is entity-encoded before it is wrapped, so a posting
    that contains "<approved_claims>" arrives as "&lt;approved_claims&gt;" and stays part of
    the block it was put in. The first block of each name wins.
    """
    found: dict[str, str] = {}
    for name, content in _BLOCK.findall(text):
        found.setdefault(name, decode(content))
    return found


@dataclass
class Prompt:
    """What a structured request asks, as the stand-in sees it."""

    schema: str  # the name of the answer schema, for error messages
    system: str
    human: str
    blocks: dict[str, str] = field(default_factory=dict)

    @classmethod
    def read(cls, schema: str, messages: Iterable[BaseMessage]) -> "Prompt":
        """Split the messages into the instructions and the data blocks of the human part.

        Blocks are read from human messages only: a system prompt may show an example block
        (the few-shot posting of the requirement extraction), which is not the data.
        """
        messages = list(messages)
        system = "\n".join(message_text(m) for m in messages if isinstance(m, SystemMessage))
        human = "\n\n".join(message_text(m) for m in messages if isinstance(m, HumanMessage))
        return cls(schema=schema, system=system, human=human, blocks=read_blocks(human))

    def block(self, name: str) -> str:
        """The content of a data block.

        Raises:
            OfflineUnsupportedError: the prompt has no such block, so this is not the prompt
                the rule was written for.
        """
        if name not in self.blocks:
            raise OfflineUnsupportedError(self.schema, f"the prompt has no <{name}> block")
        return self.blocks[name]

    def get(self, name: str, default: str = "") -> str:
        return self.blocks.get(name, default)

    @property
    def size(self) -> int:
        """Characters of the whole prompt (for the token estimate)."""
        return len(self.system) + len(self.human)


def estimate_tokens(text: str | int) -> int:
    """A plausible token count for a text: one token per four characters, at least one."""
    size = text if isinstance(text, int) else len(text)
    return max(1, size // 4)


# ---------------------------------------------------------------- vocabulary


def wordset(words: str) -> frozenset[str]:
    """A whitespace-separated word list as a set."""
    return frozenset(words.split())


STOPWORDS = wordset(
    """
    a an and or the of in on at to for from by with without as is are was were be been being am
    this that these those it its we our us you your they their i my me he she his her not no
    yes if then than so such can could will would should may might must have has had do does
    did done using use used uses into over under about across per via also just more most
    some any all each every other etc eg ie who what which when where how why while during
    both between within up out off very well new own same
    der die das den dem des ein eine einer eines einem einen und oder mit ohne für von zu zum
    zur im in am auf an aus bei als ist sind war waren sein wird werden wurde hat haben wir
    unser unsere du dein deine sie ihr ihre ich mein meine es nicht kein keine auch sowie
    dass wenn dann nach über unter durch um bis sich man noch nur sehr mehr wie was wer wo
    """
)

# Words that say nothing about WHICH skill a requirement asks for (as typed; `GENERIC` below
# holds them as comparable terms).
_GENERIC_WORDS = wordset(
    """
    experience year knowledge good strong solid excellent great deep proven hands least plus
    bonus ideally nice required requirement skill ability able understanding familiar
    familiarity background working work professional practical relevant similar related
    level high several including least minimum senior junior mid role position candidate
    want need looking look expect offer value gut gute guten sehr erste mehrjährig
    fundiert sicher umgang idealerweise wünschenswert vorteil bereich mindestens
    """
)

# Lower-cased phrases that are one concept, replaced before the text is split into words.
_PHRASES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), f" {token} ")
    for pattern, token in [
        (r"machine[\s-]learning|maschinelle[sn]?\s+lernen", "ml"),
        (r"deep[\s-]learning", "deeplearning"),
        (r"computer[\s-]vision", "computervision"),
        (r"computer[\s-]science|informatik", "computerscience"),
        (r"vector[\s-]?(?:databases?|dbs?|stores?)|vektordatenbank(?:en)?", "vectordb"),
        (r"(?:vector|semantic)[\s-]search|vektorsuche", "vectorsearch"),
        (r"retrieval[\s-]augmented[\s-]generation", "rag"),
        (r"large[\s-]language[\s-]models?", "llm"),
        (r"natural[\s-]language[\s-]processing", "nlp"),
        (r"artificial[\s-]intelligence|künstliche[rn]?\s+intelligenz", "ai"),
        (r"ci\s?/\s?cd|continuous[\s-]integration", "cicd"),
        (r"github[\s-]actions", "githubactions"),
        (r"scikit[\s-]learn|sklearn", "scikitlearn"),
        (r"node\.js", "nodejs"),
        (r"power[\s-]bi", "powerbi"),
        (r"jetpack[\s-]compose", "jetpackcompose"),
        (r"prompt[\s-]engineering", "promptengineering"),
        (r"open[\s-]ai", "openai"),
        (r"react[\s-]native", "reactnative"),
        (r"spring[\s-]boot", "springboot"),
        (r"rest(?:ful)?[\s-]apis?", "rest api"),
        (r"full[\s-]stack", "fullstack"),
        (r"front[\s-]end", "frontend"),
        (r"back[\s-]end", "backend"),
    ]
)

# One spelling per concept, English and German ("k8s" and "Kubernetes" are the same skill).
ALIASES: dict[str, str] = {
    "k8s": "kubernetes", "js": "javascript", "ts": "typescript", "postgres": "postgresql",
    "golang": "go", "llms": "llm", "ki": "ai", "apis": "api", "embeddings": "embedding",
    "chunks": "chunking", "chunk": "chunking", "chunked": "chunking",
    "databases": "database", "datenbank": "database", "datenbanken": "database",
    "deutsch": "german", "deutschkenntnisse": "german", "englisch": "english",
    "englischkenntnisse": "english", "französisch": "french", "spanisch": "spanish",
    "tschechisch": "czech", "erfahrung": "experience", "erfahrungen": "experience",
    "berufserfahrung": "experience", "kenntnisse": "knowledge", "kenntnis": "knowledge",
    "jahr": "year", "jahre": "year", "jahren": "year", "years": "year", "yrs": "year",
    "entwicklung": "develop", "entwickeln": "develop", "entwickelt": "develop",
    "developed": "develop", "developing": "develop", "development": "develop",
    "developer": "develop", "entwickler": "develop", "entwicklerin": "develop",
    "built": "build", "building": "build", "gebaut": "build", "aufgebaut": "build",
    "led": "lead", "leading": "lead", "geleitet": "lead", "leitung": "lead", "führung": "lead",
    "wrote": "write", "written": "write", "geschrieben": "write",
    "tests": "test", "testing": "test", "testen": "test", "getestet": "test",
    "abschluss": "degree", "studium": "degree", "hochschulabschluss": "degree",
    "kommunikation": "communication", "automated": "automate", "automation": "automate",
    "automatisiert": "automate", "automatisierung": "automate", "analytics": "analysis",
    "analyse": "analysis", "datenanalyse": "analysis", "daten": "data",
    "programmierung": "programming", "programmieren": "programming",
    "pipelines": "pipeline", "dashboards": "dashboard", "microservices": "microservice",
    "kunden": "customer", "customers": "customer", "containers": "container",
    "agil": "agile", "evaluations": "evaluation", "evaluating": "evaluation",
    "evaluate": "evaluation", "evals": "evaluation", "statistik": "statistics",
}  # fmt: skip

# What a term in the CANDIDATE's text also shows. "ChromaDB" in a CV is evidence for "vector
# databases"; the reverse is not true, so requirements are never widened with this table.
BROADER: dict[str, tuple[str, ...]] = {
    "chromadb": ("vectordb", "vectorsearch"), "pgvector": ("vectordb", "vectorsearch"),
    "pinecone": ("vectordb", "vectorsearch"), "faiss": ("vectordb", "vectorsearch"),
    "qdrant": ("vectordb", "vectorsearch"), "weaviate": ("vectordb", "vectorsearch"),
    "embedding": ("vectorsearch",), "rag": ("llm", "retrieval", "vectorsearch"),
    "langchain": ("llm",), "langgraph": ("llm", "agent"), "openai": ("llm",),
    "promptengineering": ("llm",), "llm": ("ai",), "deepeval": ("evaluation", "llm"),
    "ragas": ("evaluation", "llm"), "scikitlearn": ("ml",), "xgboost": ("ml",),
    "pytorch": ("ml", "deeplearning"), "tensorflow": ("ml", "deeplearning"),
    "keras": ("ml", "deeplearning"), "deeplearning": ("ml", "ai"), "ml": ("ai",),
    "computervision": ("ml",), "nlp": ("ml", "ai"), "fastapi": ("api", "backend", "python"),
    "flask": ("api", "backend", "python"), "django": ("backend", "python", "web"),
    "streamlit": ("python",), "pandas": ("python", "data"), "numpy": ("python",),
    "pydantic": ("python",), "jupyter": ("python",), "docker": ("container",),
    "kubernetes": ("container",), "aws": ("cloud",), "gcp": ("cloud",), "azure": ("cloud",),
    "s3": ("aws", "cloud"), "ec2": ("aws", "cloud"), "postgresql": ("sql", "database"),
    "mysql": ("sql", "database"), "sqlite": ("sql", "database"), "sql": ("database",),
    "mongodb": ("database", "nosql"), "githubactions": ("cicd",), "jenkins": ("cicd",),
    "react": ("frontend", "javascript"), "vue": ("frontend", "javascript"),
    "angular": ("frontend", "javascript"), "typescript": ("javascript",),
    "nodejs": ("javascript", "backend"), "spring": ("java", "backend"),
    "springboot": ("java", "backend"), "airflow": ("pipeline",), "dbt": ("sql", "data"),
    "powerbi": ("dashboard",), "tableau": ("dashboard",), "jetpackcompose": ("android",),
    "swiftui": ("ios",),
}  # fmt: skip

LANGUAGE_NAMES: dict[str, str] = {
    "english": "English", "german": "German", "french": "French", "spanish": "Spanish",
    "italian": "Italian", "dutch": "Dutch", "polish": "Polish", "czech": "Czech",
    "portuguese": "Portuguese", "swedish": "Swedish", "danish": "Danish",
}  # fmt: skip

# Terms that name a concrete skill or tool. A requirement that names one is only met by
# evidence that contains it (or something from BROADER that shows it).
SKILLS = frozenset(
    {
        *BROADER,
        *(term for broader in BROADER.values() for term in broader),
        *LANGUAGE_NAMES,
        "python", "java", "javascript", "kotlin", "swift", "go", "rust", "ruby", "php", "scala",
        "c++", "c#", "html", "css", "android", "ios", "terraform", "ansible", "linux", "git",
        "gitlab", "redis", "elasticsearch", "kafka", "rabbitmq", "spark", "hadoop", "snowflake",
        "bigquery", "databricks", "cuda", "tensorrt", "mlflow", "kubeflow", "mlops", "devops",
        "chunking", "rest", "graphql", "grpc", "microservice", "excel", "jira", "scrum", "agile",
        "figma", "sap", "salesforce", "gradle", "coroutines", "xcode", "flutter", "reactnative",
        "statistics", "etl", "fullstack", "selenium", "pytest", "junit", "oracle", "mssql",
        "nosql", "matlab", "tailwind", "nextjs", "webpack", "nginx", "prometheus", "grafana",
        "retrofit", "room", "dagger", "hilt", "mvvm", "firebase", "transformer", "cnn",
    }
)  # fmt: skip

# Upper-case tokens that look like acronyms but are not skills.
_NOT_TECH = wordset(
    "cv eu it hr ceo cto cfo gmbh ag se ug kg ltd inc llc usa uk us de bsc msc phd mba ba ma "
    "b2b b2c a1 a2 b1 b2 c1 c2 mwd wmd fmx faq pdf ok id iso"
)

_TOKEN = re.compile(r"[a-zäöüß][a-zäöüß0-9]*[+#]*|[0-9]+[a-zäöüß0-9]*")
_SUFFIXES = ("ungen", "ings", "ing", "ung", "ed", "es", "en", "er", "s", "e")
_MIN_STEM = 4


def _stem(word: str) -> str:
    """A light stemmer for English and German: "building" → "build", "Systeme" → "system".

    Suffixes are cut again and again while at least four letters stay, so related forms meet
    at one stem ("engineering", "engineers" and "engineer" all become "engin").
    """
    for _ in range(3):
        if word.endswith("ies") and len(word) - 3 >= _MIN_STEM - 1:
            word = word[:-3] + "y"
            continue
        for suffix in _SUFFIXES:
            if not word.endswith(suffix) or len(word) - len(suffix) < _MIN_STEM:
                continue
            if suffix == "s" and word.endswith(("ss", "us", "is")):
                continue
            word = word[: -len(suffix)]
            break
        else:
            break
    return word


@lru_cache(maxsize=50_000)
def canonical(token: str) -> str:
    """One lower-case token as its comparable term: alias first, then the stem."""
    token = ALIASES.get(token, token)
    if token in SKILLS or token.isdigit():
        return token
    stemmed = _stem(token)
    return ALIASES.get(stemmed, stemmed)


GENERIC = frozenset(_GENERIC_WORDS | {canonical(word) for word in _GENERIC_WORDS})


def _prepared(text: str) -> str:
    lowered = text.lower()
    for pattern, replacement in _PHRASES:
        lowered = pattern.sub(replacement, lowered)
    return lowered


def phrase_forms(text: str) -> dict[str, str]:
    """Multi-word concepts of a text as written: {"jetpackcompose": "Jetpack Compose"}."""
    forms: dict[str, str] = {}
    for pattern, replacement in _PHRASES:
        match = pattern.search(text)
        if match:
            for token in replacement.split():
                forms.setdefault(canonical(token), " ".join(match.group(0).split()))
    return forms


def all_terms(text: str) -> list[str]:
    """Every word of a text as a comparable term, in order, stop words included."""
    return [canonical(token) for token in _TOKEN.findall(_prepared(text))]


def terms(text: str) -> list[str]:
    """The content words of a text as comparable terms, in order (no stop words).

    Example: "Built a RAG chatbot with LangChain" → ["build", "rag", "chatbot", "langchain"].
    """
    return [
        term
        for token in _TOKEN.findall(_prepared(text))
        if token not in STOPWORDS and (term := canonical(token)) not in STOPWORDS
    ]


def shown_terms(text: str) -> set[str]:
    """The terms a candidate's text shows: its own words plus what they imply (BROADER)."""
    shown = set(terms(text))
    for term in list(shown):
        shown.update(BROADER.get(term, ()))
    return shown


_INNER_CAPITAL = re.compile(r"\b[A-Za-z]*[a-z0-9][A-Z][A-Za-z0-9]*\b|\b[A-Z]{2,}[A-Za-z0-9]*\b")


def tech_terms(text: str) -> set[str]:
    """Terms that name a concrete skill: known skill words, plus words written like product
    names or acronyms ("TensorRT", "ASPICE"), which no word list can know in advance."""
    found = {term for term in terms(text) if term in SKILLS}
    unphrased = text
    for pattern, _ in _PHRASES:  # "CI/CD" is already one known term, not two acronyms
        unphrased = pattern.sub(" ", unphrased)
    for word in _INNER_CAPITAL.findall(unphrased):
        lowered = word.lower()
        if lowered not in _NOT_TECH and lowered not in STOPWORDS and len(lowered) > 1:
            found.add(canonical(lowered))
    return found - GENERIC


def content_terms(text: str) -> set[str]:
    """Content terms without the generic requirement words ("experience", "strong", …)."""
    return {term for term in terms(text) if term not in GENERIC and not term.isdigit()}


def overlap(needles: set[str], haystack: set[str]) -> float:
    """The share of `needles` found in `haystack` (0.0 for no needles)."""
    return len(needles & haystack) / len(needles) if needles else 0.0


# ---------------------------------------------------------------- sentences and bullets

_BULLET = re.compile(r"^\s*(?:[-*•–·▪]|\d{1,2}[.)])\s+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9\"“(])")
_ABBREVIATIONS = (
    "e.g.", "i.e.", "z.b.", "etc.", "s.r.o.", "dr.", "mr.", "ms.", "mrs.", "incl.", "approx.",
    "ca.", "bzw.", "vs.", "inkl.", "u.a.", "d.h.", "no.", "nr.",
)  # fmt: skip
_MARKUP = re.compile(r"\*\*|__|`|^\s{0,3}#{1,6}\s+|\[([^\]]+)\]\([^)]+\)")


def plain(text: str) -> str:
    """One line of Markdown as plain text: no bold marks, no bullet, links as their label."""
    text = _BULLET.sub("", text)
    text = _MARKUP.sub(lambda m: m.group(1) or "", text)
    return " ".join(text.split())


def split_sentences(text: str) -> list[str]:
    """Split prose into sentences, keeping "e.g." and similar abbreviations inside one."""
    sentences: list[str] = []
    for piece in _SENTENCE_END.split(text.strip()):
        piece = piece.strip()
        if not piece:
            continue
        if sentences and sentences[-1].lower().endswith(_ABBREVIATIONS):
            sentences[-1] = f"{sentences[-1]} {piece}"
        else:
            sentences.append(piece)
    return sentences


def items(text: str) -> list[str]:
    """A text as its bullet items, headings and paragraphs (wrapped lines joined), plain.

    Example: "- Built **X**,\\n  a chatbot.\\n- Led a team" → ["Built X, a chatbot.", "Led a team"].
    """
    found: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            found.append(plain(" ".join(current)))
            current.clear()

    for line in text.splitlines():
        if not line.strip():
            flush()
        elif _BULLET.match(line) or _HEADING.match(line):
            flush()
            current.append(line)
            if _HEADING.match(line):
                flush()
        else:
            current.append(line.strip())
    flush()
    return [item for item in found if item]


def segments(text: str) -> list[str]:
    """The smallest quotable pieces of a text: each sentence of each item."""
    return [sentence for item in items(text) for sentence in split_sentences(item)]


_NEGATED = re.compile(
    r"\bnot yet\b|\bno (?:\w+ ){0,2}experience\b|\bnever (?:used|worked)\b|\bbeyond tutorials\b"
    r"|\b(?:want|plan(?:ning)?|hope) to learn\b|\bnoch nicht\b|\bnoch keine\b"
    r"|\bkeine?\w* (?:\w+ ){0,2}(?:erfahrung|kenntnisse)\b|\bbisher nicht\b",
    re.IGNORECASE,
)


def is_negated(segment: str) -> bool:
    """True if the candidate's own text says they do NOT have what it mentions
    ("Not yet: Spark, Kubernetes"). Such a line is no evidence for the skills it lists."""
    return bool(_NEGATED.search(segment))


def positive_terms(text: str) -> set[str]:
    """The terms a candidate's text shows, leaving out lines that say "not yet"."""
    shown: set[str] = set()
    for item in items(text):
        if not is_negated(item):
            shown |= shown_terms(item)
    return shown


def word_count(text: str) -> int:
    return len(text.split())


def clip_words(text: str, limit: int) -> str:
    """At most `limit` words of a text, cut at a comma or clause end when there is one."""
    words = text.split()
    if len(words) <= limit:
        return text.strip()
    kept = " ".join(words[:limit])
    cut = max(kept.rfind(", "), kept.rfind("; "), kept.rfind(" ("))
    if cut > len(kept) // 2:
        kept = kept[:cut]
    return kept.rstrip(" ,;:(")


# ---------------------------------------------------------------- languages and years

CEFR_RANK = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "native": 7}
_LEVEL_WORDS: tuple[tuple[str, str], ...] = (
    (r"native|mother tongue|muttersprach\w*", "native"),
    (r"business fluent|fluent|proficient|verhandlungssicher|fließend\w*|sehr gute?\w*", "C1"),
    (r"good|gute?\w*|conversational|intermediate", "B2"),
    (r"basic|grundkenntnisse|beginner|some", "A2"),
)
_CEFR = re.compile(r"\b([ABC][12])\b")
_LANGUAGE_WORDS = [*LANGUAGE_NAMES, *(k for k, v in ALIASES.items() if v in LANGUAGE_NAMES)]
_LANGUAGE = re.compile(r"\b(" + "|".join(_LANGUAGE_WORDS) + r")\b", re.IGNORECASE)
_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:years?|yrs?|jahren?|jahre)\b", re.IGNORECASE)


def level_in(text: str) -> str:
    """The language level a short text states: a CEFR code, a level word, or "unknown"."""
    if match := _CEFR.search(text):
        return match.group(1)
    lowered = text.lower()
    for pattern, level in _LEVEL_WORDS:
        if re.search(rf"\b(?:{pattern})\b", lowered):
            return level
    return "unknown"


def language_levels(text: str) -> dict[str, str]:
    """Human languages a text mentions with the level stated next to each.

    Example: "English: C1 (professional). German A2" → {"English": "C1", "German": "A2"}.
    The level is looked for between this language's name and the next one.
    """
    found: dict[str, str] = {}
    matches = list(_LANGUAGE.finditer(text))
    for index, match in enumerate(matches):
        name = LANGUAGE_NAMES[canonical(match.group(1).lower())]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        after = text[match.end() : min(end, match.end() + 60)].split("\n")[0]
        level = level_in(after)
        if level == "unknown":  # "fluent German": the level stands before the name
            start = matches[index - 1].end() if index else 0
            before = text[max(start, match.start() - 30) : match.start()]
            level = level_in(re.split(r"[.;,\n]", before)[-1])
        if name not in found or found[name] == "unknown":
            found[name] = level
    return found


def years_in(text: str) -> list[int]:
    """Every "N years" figure in a text: "3+ years of Python, 2 Jahre SQL" → [3, 2]."""
    return [int(n) for n in _YEARS.findall(text)]


def looks_german(text: str) -> bool:
    """True if a text is written mostly in German (by its most common small words)."""
    words = re.findall(r"[a-zäöüß]+", text.lower())
    german = sum(w in _GERMAN_MARKERS for w in words)
    english = sum(w in _ENGLISH_MARKERS for w in words)
    return german > english


_GERMAN_MARKERS = wordset(
    "und der die das mit für wir sie ihr ihre du dein deine ist sind bei einen eine oder nicht "
    "sowie über unser unsere zum zur wird werden ich mich meine"
)
_ENGLISH_MARKERS = wordset(
    "and the with for we you your our is are at of to in or not will have has this that i my"
)
