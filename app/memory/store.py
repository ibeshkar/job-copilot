# What: long-term memory: the user's profile, preferences, confirmed facts, style rules and
#       cached company research, saved in a LangGraph Store (`data/runtime/memory.db`).
# Why: these facts must survive restarts and be shared by every job and chat. The checkpointer
#      only remembers one conversation (thread); the Store remembers the user across all of them.
# Used by: app/services/onboarding.py, app/services/my_data.py (Memory page: edit, delete,
#          delete all), the API, the graphs (style rules, facts),
#          app/services/company.py (research cache),
#          the copilot's system prompt and the Memory page.

import contextlib
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar

from langgraph.store.base import BaseStore
from langgraph.store.sqlite import SqliteStore
from pydantic import BaseModel, Field

from app.agent.state import StyleRule
from app.config import get_settings
from app.identity import current_namespace
from app.validation.models import (
    FactInput,
    PreferencesInput,
    ProfileInput,
    StyleRuleInput,
    check_input,
    validate_input,
)

# Every namespace starts with the owner's namespace key (app/identity.py). "local" is the
# user that owned all memories before accounts existed.
DEFAULT_USER_ID = "local"
_MAIN_KEY = "main"
_SEARCH_LIMIT = 1000  # store.search() returns only 10 items by default

M = TypeVar("M", bound=BaseModel)


class Profile(BaseModel):
    """Who the user is and what they are looking for (onboarding step 1).

    This is the *stored* shape and is deliberately lenient, so a profile saved before the
    validation rules existed still loads. Every save goes through `ProfileInput`
    (app/validation/models.py); `profile_problems()` lists what an old profile must fix.
    """

    name: str
    target_roles: list[str] = Field(default_factory=list)
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] = "junior"
    locations: list[str] = Field(default_factory=list)
    work_authorisation: str = ""  # e.g. "EU citizen", "Needs visa sponsorship"
    languages: list[str] = Field(default_factory=list)  # e.g. ["English C1", "German A2"]
    salary_expectations: str | None = None
    # Contact details for the cover letter header (never written by the LLM).
    email: str = ""
    phone: str = ""  # E.164, e.g. "+4915112345678"; shown with validators.format_phone
    linkedin: str = ""
    city: str = ""  # e.g. "Berlin, Germany"


class Preferences(BaseModel):
    """How the user wants their applications written (onboarding step 3)."""

    tone: Literal["formal", "friendly", "concise"] = "friendly"
    letter_length: Literal["short", "medium", "long"] = "medium"
    letter_language: str = "Same as the job posting"
    deal_breakers: list[str] = Field(default_factory=list)


class Fact(BaseModel):
    """A fact about the user they confirmed in a claim check, e.g. "Led a 3-person team"."""

    text: str
    job_id: int | None = None  # the job whose claim check produced it
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


_registry_lock = threading.Lock()
_stores: dict[Path, SqliteStore] = {}  # one per database file
_opening: dict[Path, threading.Lock] = {}  # one per file: held while `get_store` opens it


def get_store() -> BaseStore:
    """The app's long-term memory store: one connection per database file and process,
    shared by all threads.

    The connection is opened like the checkpointer's (app/agent/checkpoint.py →
    `connect_sqlite`: WAL, a bounded busy timeout, usable from any thread) and in autocommit
    mode, as `SqliteStore` expects. `SqliteStore` runs every operation under its own lock,
    which is what makes sharing the connection between threads safe. `close_store()` closes
    it (API shutdown, between tests).

    Opened the way `get_checkpointer` opens its file: one thread opens it, the others wait
    and share it. (`functools.lru_cache`, used before, lets several threads run the function
    at once: each opened a connection, all but one leaked, and their WAL switches could
    collide with "database is locked". tests/test_checkpointing.py races eight threads.)
    """
    path = Path(get_settings().memory_db_path).resolve()
    with _registry_lock:
        store = _stores.get(path)
        if store is not None:
            return store
        opening = _opening.setdefault(path, threading.Lock())
    with opening:
        with _registry_lock:
            store = _stores.get(path)
        if store is None:
            from app.agent import checkpoint

            store = SqliteStore(checkpoint.connect_sqlite(path, autocommit=True))
            store.setup()  # creates the tables now, while only this thread knows the store
            with _registry_lock:
                _stores[path] = store
    return store


def close_store() -> None:
    """Close every memory-store connection this process opened; the next `get_store()`
    reopens. Closing twice is harmless."""
    with _registry_lock:
        stores = list(_stores.values())
        _stores.clear()
    for store in stores:
        # An error here means "already closed or broken": nothing is left to release.
        with store.lock, contextlib.suppress(sqlite3.Error):
            store.conn.close()


def _ns(kind: str, user_id: str | None) -> tuple[str, ...]:
    """Namespace for one kind of memory, e.g. ("local", "profile").

    Without an explicit `user_id` the namespace of the current user is used
    (app/identity.py), so one user's memories are never read for another.
    """
    return (user_id or current_namespace(), kind)


# ---------------------------------------------------------------- profile and preferences


def get_profile(store: BaseStore | None = None, user_id: str | None = None) -> Profile | None:
    """Return the saved profile, or None if onboarding hasn't been done yet."""
    item = (store or get_store()).get(_ns("profile", user_id), _MAIN_KEY)
    return Profile.model_validate(item.value) if item else None


def save_profile(
    profile: Profile, store: BaseStore | None = None, user_id: str | None = None
) -> Profile:
    """Validate, normalise and save (or overwrite) the user's profile.

    Returns:
        The profile as saved (trimmed, email in lower case, phone in E.164, …).

    Raises:
        InvalidInputError: a field breaks a rule; nothing is saved.
    """
    clean = Profile.model_validate(validate_input(ProfileInput, profile.model_dump()).model_dump())
    (store or get_store()).put(_ns("profile", user_id), _MAIN_KEY, clean.model_dump(mode="json"))
    return clean


def profile_problems(profile: Profile | None) -> dict[str, str]:
    """{field: message} for a saved profile that breaks today's rules ({} if it's fine)."""
    if profile is None:
        return {}
    return check_input(ProfileInput, profile.model_dump())[1]


def delete_profile(store: BaseStore | None = None, user_id: str | None = None) -> None:
    """Forget the profile (the onboarding wizard is shown again)."""
    (store or get_store()).delete(_ns("profile", user_id), _MAIN_KEY)


def get_preferences(store: BaseStore | None = None, user_id: str | None = None) -> Preferences:
    """Return the saved preferences, or the defaults if none are saved."""
    item = (store or get_store()).get(_ns("preferences", user_id), _MAIN_KEY)
    return Preferences.model_validate(item.value) if item else Preferences()


def save_preferences(
    preferences: Preferences, store: BaseStore | None = None, user_id: str | None = None
) -> None:
    """Validate and save (or overwrite) the user's preferences.

    Raises:
        InvalidInputError: a field breaks a rule; nothing is saved.
    """
    clean = validate_input(PreferencesInput, preferences.model_dump())
    (store or get_store()).put(
        _ns("preferences", user_id), _MAIN_KEY, clean.model_dump(mode="json")
    )


def delete_preferences(store: BaseStore | None = None, user_id: str | None = None) -> None:
    """Forget the preferences (the defaults apply again)."""
    (store or get_store()).delete(_ns("preferences", user_id), _MAIN_KEY)


# ---------------------------------------------------------------- facts and style rules


def _add(kind: str, value: BaseModel, store: BaseStore | None, user_id: str | None) -> str:
    key = str(uuid.uuid4())
    (store or get_store()).put(_ns(kind, user_id), key, value.model_dump(mode="json"))
    return key


def _list(kind: str, model: type[M], store: BaseStore | None, user_id: str | None) -> dict[str, M]:
    items = (store or get_store()).search(_ns(kind, user_id), limit=_SEARCH_LIMIT)
    parsed = {item.key: model.model_validate(item.value) for item in items}
    # Oldest first, so the Memory page shows them in the order they were learned.
    return dict(sorted(parsed.items(), key=lambda kv: kv[1].created_at))


def add_fact(fact: Fact, store: BaseStore | None = None, user_id: str | None = None) -> str:
    """Remember a confirmed fact. Returns its key (needed to delete it).

    Raises:
        InvalidInputError: the text is empty, too short or too long.
    """
    text = validate_input(FactInput, {"text": fact.text}).text
    return _add("facts", fact.model_copy(update={"text": text}), store, user_id)


def list_facts(store: BaseStore | None = None, user_id: str | None = None) -> dict[str, Fact]:
    """Return all confirmed facts as {key: Fact}, oldest first."""
    return _list("facts", Fact, store, user_id)


def update_fact(
    key: str, text: str, store: BaseStore | None = None, user_id: str | None = None
) -> None:
    """Change the wording of a fact; keeps its job and date.

    Raises:
        KeyError: the fact is gone.
        InvalidInputError: the new text breaks a rule.
    """
    text = validate_input(FactInput, {"text": text}).text
    store = store or get_store()
    item = store.get(_ns("facts", user_id), key)
    if item is None:
        raise KeyError(key)
    fact = Fact.model_validate(item.value).model_copy(update={"text": text})
    store.put(_ns("facts", user_id), key, fact.model_dump(mode="json"))


def delete_fact(key: str, store: BaseStore | None = None, user_id: str | None = None) -> None:
    """Forget one fact."""
    (store or get_store()).delete(_ns("facts", user_id), key)


def add_style_rule(
    rule: StyleRule, store: BaseStore | None = None, user_id: str | None = None
) -> str:
    """Remember a writing style rule. Returns its key (needed to undo or delete it).

    Raises:
        InvalidInputError: the rule is empty, too short or too long.
    """
    text = validate_input(StyleRuleInput, {"rule": rule.rule}).rule
    return _add("style_rules", rule.model_copy(update={"rule": text}), store, user_id)


def list_style_rules(
    store: BaseStore | None = None, user_id: str | None = None
) -> dict[str, StyleRule]:
    """Return all style rules as {key: StyleRule}, oldest first."""
    return _list("style_rules", StyleRule, store, user_id)


def update_style_rule(
    key: str, text: str, store: BaseStore | None = None, user_id: str | None = None
) -> None:
    """Change the wording of a style rule. Raises KeyError if it's gone.

    Banned words the new wording no longer mentions are dropped, so rewording "Avoid
    'passionate'" into "Keep sentences short" stops the guard from checking "passionate".
    """
    text = validate_input(StyleRuleInput, {"rule": text}).rule
    store = store or get_store()
    item = store.get(_ns("style_rules", user_id), key)
    if item is None:
        raise KeyError(key)
    rule = StyleRule.model_validate(item.value)
    kept = [p for p in rule.avoid_phrases if p.lower() in text.lower()]
    rule = rule.model_copy(update={"rule": text, "avoid_phrases": kept})
    store.put(_ns("style_rules", user_id), key, rule.model_dump(mode="json"))


def delete_style_rule(key: str, store: BaseStore | None = None, user_id: str | None = None) -> None:
    """Forget one style rule."""
    (store or get_store()).delete(_ns("style_rules", user_id), key)


def delete_all_memories(store: BaseStore | None = None, user_id: str | None = None) -> None:
    """Delete everything remembered about the user ("Delete all my data")."""
    store = store or get_store()
    owner = user_id or current_namespace()
    while items := store.search((owner,), limit=_SEARCH_LIMIT):
        for item in items:
            store.delete(item.namespace, item.key)


# ---------------------------------------------------------------- company research cache
# Not a memory about the user, but it belongs to the user's data, is shared by all pages, and
# must survive restarts. Keeping it here means "Delete all my data" removes it too.


def save_company_research(
    job_id: int, research: dict, store: BaseStore | None = None, user_id: str | None = None
) -> None:
    """Remember the company research for one job (JSON-safe dict)."""
    (store or get_store()).put(_ns("company_research", user_id), str(job_id), research)


def get_company_research(
    job_id: int, store: BaseStore | None = None, user_id: str | None = None
) -> dict | None:
    """The saved company research for one job, or None."""
    item = (store or get_store()).get(_ns("company_research", user_id), str(job_id))
    return item.value if item else None


def delete_company_research(
    job_id: int, store: BaseStore | None = None, user_id: str | None = None
) -> None:
    """Forget the company research for one job (when the job is deleted)."""
    (store or get_store()).delete(_ns("company_research", user_id), str(job_id))
