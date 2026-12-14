# What: the work behind the "What I know about you" page: read everything the app remembers
#       (profile, preferences, confirmed facts, style rules, documents), edit or delete single
#       items, and "Delete all my data".
# Why: users must stay in control of their data (docs/SECURITY.md §2). Deleting
#      everything touches five places (memory store, knowledge base, app database, saved
#      workflow runs, log file); one tested function makes sure none is forgotten.
# Used by: app/api/routers/profile.py and insights.py, tests/test_my_data.py.

from collections.abc import Callable
from dataclasses import dataclass

from app.agent.state import StyleRule
from app.config import get_settings
from app.db import repo
from app.memory import store
from app.memory.store import Fact, Preferences, Profile
from app.rag.ingest import clear_knowledge_base, delete_document_chunks
from app.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass
class DocumentInfo:
    """One file in the knowledge base."""

    filename: str
    doc_type: str
    chunk_count: int


@dataclass
class MyData:
    """Everything the app remembers about the user, for the Memory page."""

    profile: Profile | None
    preferences: Preferences
    facts: dict[str, Fact]  # key → fact
    style_rules: dict[str, StyleRule]  # key → rule
    documents: list[DocumentInfo]

    @property
    def is_empty(self) -> bool:
        return not (self.profile or self.facts or self.style_rules or self.documents)


def load() -> MyData:
    """Read everything remembered about the user."""
    with repo.session_scope() as session:
        documents = [
            DocumentInfo(d.filename, d.doc_type, d.chunk_count)
            for d in repo.list_documents(session)
        ]
    return MyData(
        profile=store.get_profile(),
        preferences=store.get_preferences(),
        facts=store.list_facts(),
        style_rules=store.list_style_rules(),
        documents=documents,
    )


# ---------------------------------------------------------------- single items
# Thin wrappers, so the page talks to one service instead of three storage modules.


def save_profile(profile: Profile) -> Profile:
    """Validate and save the profile. Raises InvalidInputError (nothing saved) if it's wrong."""
    return store.save_profile(profile)


def profile_problems(profile: Profile | None) -> dict[str, str]:
    """{field: message} for a saved profile that breaks today's rules (old data)."""
    return store.profile_problems(profile)


def delete_profile() -> None:
    store.delete_profile()


def save_preferences(preferences: Preferences) -> None:
    """Validate and save. Raises InvalidInputError (nothing saved) if a field is wrong."""
    store.save_preferences(preferences)


def reset_preferences() -> None:
    store.delete_preferences()


def set_tone(tone: str) -> None:
    """Change only the tone (the sidebar selector); the other preferences stay as they are.

    Raises:
        pydantic.ValidationError: `tone` is not formal, friendly or concise.
    """
    current = store.get_preferences()
    store.save_preferences(Preferences.model_validate({**current.model_dump(), "tone": tone}))


def update_fact(key: str, text: str) -> None:
    """Reword a fact. Empty text deletes it.

    Raises:
        InvalidInputError: the new wording is too short or too long (nothing changes).
    """
    if text.strip():
        store.update_fact(key, text.strip())
    else:
        store.delete_fact(key)


def delete_fact(key: str) -> None:
    store.delete_fact(key)


def update_style_rule(key: str, text: str) -> None:
    """Reword a style rule. Empty text deletes it.

    Raises:
        InvalidInputError: the new wording is too short or too long (nothing changes).
    """
    if text.strip():
        store.update_style_rule(key, text.strip())
    else:
        store.delete_style_rule(key)


def delete_style_rule(key: str) -> None:
    store.delete_style_rule(key)


def add_style_rule(text: str) -> str:
    """Add a rule the user typed on the Memory page. Returns its key.

    Raises:
        InvalidInputError: the rule is empty, too short or too long.
    """
    return store.add_style_rule(StyleRule(rule=text, source="explicit"))


def delete_document(filename: str) -> int:
    """Remove a file from the knowledge base. Returns how many chunks were removed."""
    removed = delete_document_chunks(filename)
    with repo.session_scope() as session:
        repo.delete_document(session, filename)
    logger.info("Deleted document %s (%d chunks)", filename, removed)
    return removed


# ---------------------------------------------------------------- delete everything

# Callables that delete a feature's data for the current user. Feature packages append here
# when they are imported (app/gmail, app/ats, app/discovery), so this module needn't know them.
DELETE_HOOKS: list[Callable[[], None]] = []


def _delete_my_regression_candidates() -> None:
    """Remove the anonymised case candidates made from the current user's ratings that wait
    for review in the runtime folder (app/services/regression_cases.py)."""
    from app.services import regression_cases

    regression_cases.delete_candidates_for_current_user()


DELETE_HOOKS.append(_delete_my_regression_candidates)


def _checkpointer():
    """The checkpointer holding all saved job runs, interviews and chats: the one connection
    every graph of this process shares (app/agent/checkpoint.py)."""
    from app.agent.checkpoint import get_checkpointer

    return get_checkpointer()


def _own_thread_ids(session) -> set[str]:
    """Every checkpoint thread of the current user: job runs, mock interviews and chats."""
    from sqlmodel import select

    from app.agent.interview_graph import interview_thread_id
    from app.db.models import ChatThread
    from app.identity import LOCAL_USER, current_user_id

    user_id = current_user_id()
    threads: set[str] = set()
    for job in repo.list_jobs(session):
        if job.thread_id:
            threads.add(job.thread_id)
        threads.add(interview_thread_id(job.id))
    owned_chats = session.exec(select(ChatThread)).all()
    threads |= {chat.id for chat in owned_chats if chat.user_id == user_id}
    if user_id == LOCAL_USER.id:
        # Chats from before accounts existed have no owner row; they are the local user's.
        checkpointer = _checkpointer()
        known = {chat.id for chat in owned_chats}
        if checkpointer is not None:
            for item in checkpointer.list(None):
                thread_id = item.config["configurable"]["thread_id"]
                if thread_id.startswith("chat-") and thread_id not in known:
                    threads.add(thread_id)
    return threads


def _delete_threads(thread_ids: set[str]) -> int:
    """Delete saved workflow runs and chats from the checkpointer. Returns how many."""
    checkpointer = _checkpointer()
    if checkpointer is None:
        return 0
    for thread_id in thread_ids:
        checkpointer.delete_thread(thread_id)
    return len(thread_ids)


def delete_all_data() -> None:
    """Delete everything the app stores about the current user ("Delete all my data").

    Removes: long-term memory (profile, preferences, facts, style rules, company research),
    the knowledge base (all chunks), the user's database rows (jobs, drafts, documents, usage,
    feedback, interviews, board history, chats, runs) and every saved workflow run and chat.
    Other users' data is untouched. Server settings (the model in .env) are not about the
    user and stay as they are. The account itself stays; imported mailbox, CV-review and
    discovery data is removed by the hooks those features register in `DELETE_HOOKS`.
    """
    from sqlmodel import select

    from app.db.models import ChatFeedback, ChatThread, Run, User
    from app.identity import current_user_id

    user_id = current_user_id()
    with repo.session_scope() as session:
        thread_ids = _own_thread_ids(session)
    for hook in DELETE_HOOKS:
        hook()
    store.delete_all_memories()
    clear_knowledge_base()
    with repo.session_scope() as session:
        repo.delete_all_rows(session)
        for model in (ChatFeedback, ChatThread, Run):
            for row in session.exec(select(model).where(model.user_id == user_id)).all():
                session.delete(row)
        other_users = session.exec(select(User).where(User.id != user_id)).first()
    threads = _delete_threads(thread_ids)
    # The log can contain job titles, so a single-user install empties it too. With several
    # accounts the log is shared and stays; it never holds CV text or prompts (app/utils/logging).
    log_file = get_settings().runtime_dir / "app.log"
    if other_users is None and log_file.exists():
        log_file.write_text("")
    logger.info("All data of user %d deleted (%d saved threads)", user_id, threads)
