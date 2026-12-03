# What: optional tailoring of a CV to one job: finds skill terms in a job posting the user
#       saved and sorts them into "already in your CV" and "not in your CV".
# Why: tailoring is separate from parseability, and it is where a tool is tempted to invent
#      experience. This module only ever produces a list of terms; the service turns the
#      missing ones into questions ("Do you have experience with Kotlin?"). A skill enters a
#      CV revision only after the user confirmed it, and then as an edit they can still reject.
# Used by: app/ats/service.py, app/ats/grounding.py (the skill list), tests/test_ats_*.py.
#
# The posting is untrusted text. It is only searched for the fixed terms below; nothing from
# it is executed, fetched or sent to a model here.

import json
import re

# Skill terms looked for in a posting. A fixed list keeps the result deterministic and
# explainable; a term that is not listed is not found (docs/ATS.md, limitations).
SKILL_TERMS: tuple[str, ...] = (
    # languages
    "Python", "Java", "Kotlin", "Swift", "JavaScript", "TypeScript", "Go", "Golang", "Rust",
    "C++", "C#", "Scala", "Ruby", "PHP", "R", "SQL", "Bash", "Dart", "Objective-C", "MATLAB",
    # mobile and web
    "Android", "iOS", "Jetpack Compose", "SwiftUI", "Flutter", "React Native", "React",
    "Angular", "Vue", "Next.js", "Node.js", "HTML", "CSS", "GraphQL", "REST", "gRPC",
    # backend and frameworks
    "Spring Boot", "Spring", "Django", "Flask", "FastAPI", ".NET", "Rails", "Laravel",
    "Hibernate", "Microservices",
    # data and ML
    "Apache Airflow", "Airflow", "Kafka", "Spark", "dbt", "Snowflake", "BigQuery", "Redshift",
    "Databricks", "Hadoop", "Flink", "Pandas", "NumPy", "PyTorch", "TensorFlow", "scikit-learn",
    "LangChain", "LangGraph", "RAG", "LLM", "Machine Learning", "Deep Learning", "NLP",
    "Computer Vision", "Data Modeling", "ETL", "Tableau", "Power BI", "Looker",
    # databases
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Oracle", "SQLite", "Cassandra",
    "DynamoDB",
    # cloud and operations
    "AWS", "Azure", "GCP", "Google Cloud", "Docker", "Kubernetes", "Terraform", "Ansible",
    "Helm", "Jenkins", "GitHub Actions", "GitLab CI", "CI/CD", "Linux", "Git", "Prometheus",
    "Grafana", "Datadog",
    # ways of working and business tools
    "Scrum", "Kanban", "Agile", "Jira", "Confluence", "TDD", "SAP", "Salesforce", "Excel",
    "Figma",
    # languages spoken (common in German postings)
    "English", "German", "Englisch", "Deutsch", "French", "Französisch", "Spanish",
)  # fmt: skip

# Short or ambiguous terms are matched with their exact capitalisation only.
_CASE_SENSITIVE = {
    "Go", "R", "REST", "Spring", "Rust", "Swift", "Dart", "Ruby", "Oracle", "Excel", "Agile",
    "Git", "Vue", "Helm", "RAG", "SAP", "Spark", "React",
}  # fmt: skip
# A longer term hides the shorter one inside it ("Apache Airflow" → not also "Airflow").
_CONTAINED_IN = {
    "Airflow": "Apache Airflow",
    "Spring": "Spring Boot",
    "React": "React Native",
    "Java": "JavaScript",
    "Go": "Golang",
}
_WORD_CHAR = r"A-Za-z0-9À-ÿ+#"
MAX_POSTING_CHARS = 60_000
MAX_TERMS = 40


def _pattern(term: str) -> re.Pattern[str]:
    flags = 0 if term in _CASE_SENSITIVE else re.IGNORECASE
    return re.compile(rf"(?<![{_WORD_CHAR}]){re.escape(term)}(?![{_WORD_CHAR}])", flags)


_PATTERNS: dict[str, re.Pattern[str]] = {term: _pattern(term) for term in SKILL_TERMS}


def has_term(term: str, text: str) -> bool:
    """True if `text` names the skill (whole word; short terms need the same capitals)."""
    pattern = _PATTERNS.get(term) or _pattern(term)
    return bool(pattern.search(text))


def posting_text(raw_text: str, posting_json: str | None) -> str:
    """The text of a saved posting: the pasted or imported text, else the stored summary."""
    text = raw_text or ""
    if not text.strip() and posting_json:
        try:
            posting = json.loads(posting_json)
        except ValueError:
            posting = {}
        if isinstance(posting, dict):
            text = f"{posting.get('raw_text') or ''}\n{posting.get('summary') or ''}"
    return text[:MAX_POSTING_CHARS]


def job_terms(text: str) -> list[str]:
    """The listed skill terms a posting names, in the order they first appear.

    Example: job_terms("Senior Android Engineer: Kotlin, Jetpack Compose") →
        ["Android", "Kotlin", "Jetpack Compose"]
    """
    found: list[tuple[int, str]] = []
    for term, pattern in _PATTERNS.items():
        match = pattern.search(text)
        if match is None:
            continue
        longer = _CONTAINED_IN.get(term)
        if longer and _PATTERNS[longer].search(text):
            # Count the short term only where it also stands on its own.
            without = _PATTERNS[longer].sub(" ", text)
            match = pattern.search(without)
            if match is None:
                continue
        found.append((match.start(), term))
    return [term for _position, term in sorted(found)][:MAX_TERMS]


def split_terms(terms: list[str], cv_text: str, confirmed: list[str]) -> dict[str, list[str]]:
    """Sort a posting's terms by where the user's approved facts mention them.

    Returns {"in_cv": […], "confirmed": […], "absent": […]}: in the CV text; only in facts the
    user confirmed earlier; in neither (these become questions).
    """
    confirmed_text = "\n".join(confirmed)
    result: dict[str, list[str]] = {"in_cv": [], "confirmed": [], "absent": []}
    for term in terms:
        if has_term(term, cv_text):
            result["in_cv"].append(term)
        elif has_term(term, confirmed_text):
            result["confirmed"].append(term)
        else:
            result["absent"].append(term)
    return result
