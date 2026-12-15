# What: typed application settings loaded from `.env`, plus the model price table.
# Why: one place to read keys, model choice and file paths, so no other module touches
#      os.environ directly and secrets never get hard-coded.
# Used by: almost every module; app/services/usage.py (prices).

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Prices in US dollars per 1 million tokens, keyed by OpenRouter model id ("provider/model").
# These change often: check https://openrouter.ai/models before trusting the cost numbers.
MODEL_PRICING: dict[str, dict[str, float]] = {
    "openai/gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "openai/gpt-4.1-mini": {"input": 0.40, "output": 1.60},
    "openai/gpt-4.1-nano": {"input": 0.10, "output": 0.40},
    "openai/gpt-4o": {"input": 2.50, "output": 10.00},
    # Other providers, through the same OpenRouter key (prices checked 2026-11-04).
    "anthropic/claude-haiku-5.5": {"input": 0.10, "output": 0.50},
    "google/gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50},
    "openai/text-embedding-3-small": {"input": 0.02, "output": 0.0},
}
# Chat models the server can be configured with (embedding models can't chat); shown read-only
# on the web app's Settings page.
CHAT_MODELS = [m for m in MODEL_PRICING if "embedding" not in m]
# The most output tokens each chat model can return in one answer (OpenRouter model pages).
MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {
    "openai/gpt-4o-mini": 16_384,
    "openai/gpt-4.1-mini": 32_768,
    "openai/gpt-4.1-nano": 32_768,
    "openai/gpt-4o": 16_384,
    "anthropic/claude-haiku-5.5": 128_000,
    "google/gemini-3.1-flash-lite": 65_536,
}
# Extra request fields per model, sent unchanged to OpenRouter. Claude Haiku 5.5 reasons by
# default, and its hidden reasoning used up the answer's token budget (a cut-off fit analysis).
MODEL_EXTRA_BODY: dict[str, dict] = {
    "anthropic/claude-haiku-5.5": {"reasoning": {"enabled": False}},
}
# Written by the developer settings page of the old Streamlit app (removed). It overrode the
# model settings from `.env`; it is no longer read. The API warns at startup while it exists.
LEGACY_OVERRIDES_FILE = "dev_settings.json"  # in runtime_dir


def price_for(model: str) -> dict[str, float] | None:
    """The $/1M-token prices for a model id, or None if it isn't in MODEL_PRICING.

    Providers often answer with a dated name ("openai/gpt-4o-mini-2024-07-18") or without the
    "openai/" prefix, so the longest table entry the name starts with wins.
    """
    if model in MODEL_PRICING:
        return MODEL_PRICING[model]
    candidates = []
    for key in MODEL_PRICING:
        short = key.split("/", 1)[-1]
        if model.startswith(key) or model.startswith(short):
            candidates.append(key)
    if not candidates:
        return None
    return MODEL_PRICING[max(candidates, key=len)]


# ---------------------------------------------------------------- workflow budgets
# Limits for ONE user action (app/agent/budget.py), by the action's name as it is logged
# (`track_run(action)`). "*" holds the defaults; an action's entry overrides single limits.
# The env var WORKFLOW_BUDGETS (JSON with the same shape) overrides these again, e.g.
# WORKFLOW_BUDGETS='{"*": {"max_cost_usd": 0.2}, "chat": {"max_model_calls": 8}}'.
# A model call is one HTTP request to the provider (retries and schema repairs included).
WORKFLOW_BUDGET_LIMITS = (
    "max_model_calls",  # requests to the model, retries and repairs included
    "max_total_tokens",  # input + output tokens
    "max_cost_usd",  # estimated from MODEL_PRICING (models without a price count as $0)
    "max_seconds",  # wall-clock time of the whole action
    "max_repairs",  # "your answer didn't match the schema, try again" requests
    "max_judge_calls",  # LLM fact-checker calls (the output guard)
    "max_regenerations",  # automatic rewrites after the fact-checker complained
)
WORKFLOW_BUDGET_DEFAULTS: dict[str, dict[str, float]] = {
    "*": {
        "max_model_calls": 20,
        "max_total_tokens": 120_000,
        "max_cost_usd": 0.50,
        "max_seconds": 240,
        "max_repairs": 3,
        "max_judge_calls": 4,
        "max_regenerations": 1,
    },
    # Fit analysis: extraction, requirements, query planning, up to 3 search rounds with up
    # to 4 grading batches each, the assessment: at most ~18 calls on a 15-requirement job.
    "analyse_fit": {"max_model_calls": 40, "max_total_tokens": 250_000, "max_seconds": 420},
    "retry": {"max_model_calls": 40, "max_total_tokens": 250_000, "max_seconds": 420},
    "draft": {"max_model_calls": 12, "max_seconds": 300},
    "redraft": {"max_model_calls": 12, "max_seconds": 300},
    "chat": {"max_model_calls": 16, "max_seconds": 300},
    "interview": {"max_model_calls": 8},
    "help_bot": {"max_model_calls": 4, "max_total_tokens": 60_000, "max_seconds": 120},
    "learn_style": {"max_model_calls": 4, "max_seconds": 120},
}


# ---------------------------------------------------------------- input validation limits
# Every length and range the validators in app/validation/ check. Change them here only; the
# UI hints ("max 100 characters") and the error messages read the same numbers.

# Profile
NAME_MIN_CHARS, NAME_MAX_CHARS = 2, 100
PLACE_MAX_CHARS = 100  # a city, country or location
LIST_MAX_ITEMS = 10  # target roles, locations, languages, deal-breakers
LIST_ITEM_MIN_CHARS, LIST_ITEM_MAX_CHARS = 2, 80
SHORT_TEXT_MAX_CHARS = 200  # work authorisation, next action, a recipient line, a subject
URL_MAX_CHARS = 2_000
PHONE_DEFAULT_REGION = "DE"  # numbers without +/00 are read as German numbers
# Expected salary, as yearly gross after converting monthly / hourly figures.
SALARY_MIN_YEARLY, SALARY_MAX_YEARLY = 10_000, 500_000
# Currencies the salary field accepts, with the marks that identify them. The first is the default.
SALARY_CURRENCIES: dict[str, tuple[str, ...]] = {
    "EUR": ("€", "eur", "euro"),
    "USD": ("$", "usd"),
    "GBP": ("£", "gbp"),
    "CHF": ("chf",),
}
LETTER_LANGUAGE_MAX_CHARS = 50

# Job posting (pasted text or a link)
JOB_TEXT_MIN_CHARS = 200  # shorter than a few sentences can't be a real posting
JOB_TEXT_MAX_CHARS = 30_000  # docs/SECURITY.md
JOB_TITLE_MAX_CHARS = 200
COMPANY_MAX_CHARS = 200

# Free text the user writes
NOTES_MAX_CHARS = 5_000
TRACKER_NOTE_MAX_CHARS = 500  # one note the copilot adds
CONTEXT_MIN_CHARS, CONTEXT_MAX_CHARS = 10, 2_000  # "Add context and re-check"
CLAIM_MIN_CHARS, CLAIM_MAX_CHARS = 5, 500
FACT_MIN_CHARS, FACT_MAX_CHARS = 5, 500
STYLE_RULE_MIN_CHARS, STYLE_RULE_MAX_CHARS = 5, 300
PARAGRAPH_MAX_CHARS = 2_000  # one cover letter paragraph
LETTER_MAX_PARAGRAPHS = 8
CLOSING_MAX_CHARS = 100
CV_BULLET_MAX_CHARS = 400
CV_MAX_BULLETS = 15
FEEDBACK_COMMENT_MAX_CHARS = 300  # the 👎 comment
INSTRUCTION_MAX_CHARS = 500  # "Regenerate a section: what should change?"
FOCUS_MAX_CHARS = 200  # company research focus
CHAT_MIN_CHARS, CHAT_MAX_CHARS = 2, 4_000  # docs/SECURITY.md
ANSWER_MIN_CHARS, ANSWER_MAX_CHARS = 10, 4_000  # a 3-minute spoken answer ≈ 2,500 characters

# Uploads
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB per file (docs/SECURITY.md)
MAX_FILES_PER_UPLOAD = 10
UPLOAD_EXTENSIONS = (".pdf", ".docx", ".md", ".txt")
MIN_DOCUMENT_CHARS = 20  # less than this isn't a document worth searching


class Settings(BaseSettings):
    """All runtime settings. Each field maps to an env var of the same name in upper case."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        # `OPENROUTER_API_KEY=` (empty) in .env should count as "not set", not as "".
        env_ignore_empty=True,
        extra="ignore",
    )

    # LLM access goes through OpenRouter, which speaks the OpenAI API format, so the
    # `langchain-openai` client works with a different base URL.
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Other API keys: SecretStr hides the value in logs and reprs.
    tavily_api_key: SecretStr | None = None

    # Observability
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "job-copilot"
    # EU accounts need https://eu.api.smith.langchain.com; a key from the other region gets 403
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    # True = LangSmith traces show the run structure, tokens and timing but not the texts
    # (CV data, job postings). See docs/SECURITY.md.
    langsmith_hide_inputs: bool = False

    # Model settings, server-wide (only from .env)
    default_model: str = "openai/gpt-4o-mini"
    temperature: float = 0.2
    max_tokens: int = 1500
    embedding_model: str = "openai/text-embedding-3-small"

    # Evidence search (docs/RETRIEVAL.md). "hybrid" = exact words (BM25) and embeddings, fused;
    # "semantic" = embeddings only (the behaviour before hybrid search); "lexical" = exact
    # words only, which needs no embedding provider (the fallback during a provider outage).
    retrieval_mode: Literal["hybrid", "semantic", "lexical"] = "hybrid"
    # A chunk found by embeddings needs at least this cosine relevance. Off (0) by default:
    # the scale differs per embedding model and no floor has been calibrated against the live
    # model yet (docs/RETRIEVAL.md, "Thresholds"). With 0 the embedding search always returns
    # its nearest chunks, as it did before hybrid search.
    retrieval_min_semantic_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    # A chunk found by exact words must contain at least this share of the query's information.
    retrieval_min_lexical_coverage: float = Field(default=0.5, ge=0.0, le=1.0)

    # Cost guard (§9): the sidebar warns at 80% of this many tokens per browser session.
    session_token_budget: int = 200_000
    # Ask OpenRouter at startup whether the key works (§10). Tests switch this off.
    startup_key_check: bool = True

    # Outbound call policy (docs/RELIABILITY.md). One logical model call = its attempts, the
    # waits between them and its schema repairs, all inside `llm_call_deadline_seconds`.
    # Our code is the only retry owner: the provider SDK's own retries are switched off.
    llm_call_deadline_seconds: float = Field(default=120.0, gt=0)
    llm_attempt_timeout_seconds: float = Field(default=60.0, gt=0)  # most one request may take
    llm_max_attempts: int = Field(default=3, ge=1)  # requests per call for transient errors
    llm_max_repairs: int = Field(default=1, ge=0)  # extra requests after a malformed answer
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    # Web search (Tavily): the same rules, smaller numbers.
    search_deadline_seconds: float = Field(default=20.0, gt=0)
    search_attempt_timeout_seconds: float = Field(default=10.0, gt=0)
    search_max_attempts: int = Field(default=2, ge=1)
    # Per-action limits, merged over WORKFLOW_BUDGET_DEFAULTS (see there for the shape).
    workflow_budgets: dict[str, dict[str, float]] = Field(default_factory=dict)

    # Where SQLite databases, Chroma and logs live (gitignored)
    runtime_dir: Path = PROJECT_ROOT / "data" / "runtime"

    # Offline mode (JOBCOPILOT_OFFLINE=true): deterministic local stand-ins for the model,
    # embeddings and web providers (app/offline/). For the demo, CI and acceptance tests;
    # nothing leaves the machine and nothing costs money. Results are labelled as fixtures.
    offline_mode: bool = Field(default=False, validation_alias="JOBCOPILOT_OFFLINE")

    # Web API (app/api/). Sessions are opaque random tokens in an HttpOnly cookie.
    # New accounts: the first registration always works (it claims pre-accounts local data);
    # later ones only if ALLOW_REGISTRATION=true, otherwise use `python -m app.cli create-user`.
    allow_registration: bool = False
    session_days: int = 14
    # Run background runs inside the request instead of a worker thread (tests).
    runs_inline: bool = False
    # Send the session cookie over HTTPS only. Switch off only for plain-http local testing.
    cookie_secure: bool = True
    # Origins allowed to call the API with credentials. Empty = same-origin only (the
    # reference deployment serves the web app and the API from one origin).
    cors_origins: list[str] = Field(default_factory=list)
    # Fernet key that encrypts stored OAuth tokens (see docs/GMAIL.md). Required for Gmail.
    token_encryption_key: SecretStr | None = None

    # Gmail application tracking (app/gmail/, docs/GMAIL.md). Read-only access. The live Google
    # flow needs these three plus TOKEN_ENCRYPTION_KEY; offline mode needs none of them.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None  # e.g. https://host/api/v1/gmail/oauth/callback
    # How often the background sync checks each connected mailbox.
    gmail_sync_interval_minutes: int = Field(default=15, ge=1, le=1440)
    # The background sync thread of the API process. Switch off to sync only on "Sync now".
    gmail_scheduler_enabled: bool = True
    # Where the browser lands after Google's redirect (a path of the web app, never a full URL).
    gmail_return_path: str = "/gmail"

    # Job discovery (app/discovery/, docs/DISCOVERY.md). No keys: Arbeitnow and the Greenhouse
    # Job Board API are public. One search may take this long in total (all sources, retries
    # and waits included); provider pages are reused for the cache time.
    discovery_search_deadline_seconds: float = Field(default=25.0, ge=1.0, le=120.0)
    discovery_cache_seconds: float = Field(default=600.0, ge=0.0, le=86_400.0)
    discovery_arbeitnow_pages: int = Field(default=3, ge=1, le=5)
    discovery_max_results: int = Field(default=200, ge=1, le=500)
    # Daily saved-search runs (app/discovery/scheduler.py). The thread of the API process
    # runs each "Check daily" search once a day at the user's local time, plus a few minutes
    # of jitter so not every search asks the providers at 07:00 sharp.
    discovery_scheduler_enabled: bool = True
    discovery_max_daily_searches: int = Field(default=5, ge=1, le=20)
    discovery_daily_jitter_minutes: int = Field(default=10, ge=0, le=60)
    # Adzuna (app/discovery/adapters/adzuna.py): the server's own free key from
    # developer.adzuna.com. Without both values the source shows "Not configured". The free
    # plan allows about 1,000 calls a month; the app stops at `adzuna_monthly_calls`.
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_country: str = Field(default="de", pattern=r"^[a-z]{2}$")
    adzuna_monthly_calls: int = Field(default=900, ge=0, le=100_000)
    adzuna_pages: int = Field(default=1, ge=1, le=5)  # 50 results per page
    # Bundesagentur für Arbeit (app/discovery/adapters/arbeitsagentur.py): opt-in per user.
    arbeitsagentur_pages: int = Field(default=1, ge=1, le=3)  # 50 results per page
    arbeitsagentur_min_interval_seconds: float = Field(default=1.0, ge=0.0, le=30.0)

    @property
    def has_adzuna_key(self) -> bool:
        """True when both Adzuna values are set (the source is "Not configured" otherwise)."""
        key = self.adzuna_app_key
        return bool(self.adzuna_app_id) and key is not None and bool(key.get_secret_value())

    @property
    def has_llm_key(self) -> bool:
        """True when an OpenRouter key is configured, so LLM features can run."""
        return self.openrouter_api_key is not None

    @property
    def has_tavily_key(self) -> bool:
        """True when company research (Tavily) can run."""
        return self.tavily_api_key is not None

    @property
    def ai_available(self) -> bool:
        """True when AI steps can run: offline mode (local stand-in, app/offline/) or a key.

        Gates that only ask "can this run?" use this; anything about the paid key itself
        (the startup key check, "key configured" status) stays on `has_llm_key`.
        """
        return self.offline_mode or self.has_llm_key

    @property
    def search_available(self) -> bool:
        """True when web search can run: offline mode (fixture results) or a Tavily key."""
        return self.offline_mode or self.has_tavily_key

    @property
    def app_db_path(self) -> Path:
        """SQLite file for the tracker tables (jobs, drafts, usage, ...)."""
        return self.runtime_dir / "app.db"

    @property
    def chroma_dir(self) -> Path:
        """Folder of the persistent Chroma vector store (the knowledge base)."""
        return self.runtime_dir / "chroma"

    @property
    def memory_db_path(self) -> Path:
        """SQLite file for the LangGraph Store (long-term memory: profile, preferences, ...)."""
        return self.runtime_dir / "memory.db"

    @property
    def app_db_url(self) -> str:
        """SQLAlchemy URL for the app database."""
        return f"sqlite:///{self.app_db_path}"


@lru_cache
def get_settings() -> Settings:
    """Return the settings, loaded once per process.

    Order of priority: environment > `.env` > defaults.
    Also makes sure the runtime folder exists, because the database and logs are written there.
    """
    settings = Settings()
    settings.runtime_dir.mkdir(parents=True, exist_ok=True)
    return settings


def legacy_overrides_file(settings: Settings) -> Path | None:
    """The old Streamlit developer-settings file, if it is still in the runtime folder.

    It is ignored: the model comes only from `.env`. The API logs a warning at startup so the
    operator knows `.env` now applies and can delete the file.
    """
    path = settings.runtime_dir / LEGACY_OVERRIDES_FILE
    return path if path.exists() else None
