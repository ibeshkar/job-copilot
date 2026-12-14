# What: thumbs up / down (and an optional note) on one copilot answer: save, replace, remove,
#       and read a thread's ratings for the chat page.
# Why: a rating is only useful when it says exactly what was rated. The answer is named by the
#      id of its checkpointed message (stable, never the position in the thread), and the row
#      copies what produced the answer from that message: model, provider, gateway, prompt
#      release and versions, and the run id (stamped by app/agent/copilot_graph.py). Ratings
#      are per user: another user's thread answers "not found", as everywhere in the chat.
# Used by: app/api/routers/chat.py, app/services/copilot.py (thread deletion),
#          app/services/my_data.py ("Delete all my data").

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlmodel import select

from app.db import repo
from app.db.models import ChatFeedback, utc_now
from app.identity import current_user_id
from app.services import chat_api, copilot
from app.utils.errors import InvalidInputError, NotFoundError
from app.validation import validators as V

NOTE_MAX_CHARS = 500
Rating = Literal["up", "down"]


@dataclass(frozen=True)
class AnswerRating:
    message_id: str
    rating: Rating
    note: str
    updated_at: datetime


def _answer(thread_id: str, message_id: str) -> copilot.ChatTurn:
    """The copilot answer with this id in one of the current user's chats.

    Raises:
        NotFoundError: not the user's chat, or no answer has this id (a user message included).
    """
    chat_api.require_thread(thread_id)
    for turn in copilot.get_history(thread_id):
        if turn.role == "assistant" and turn.id and turn.id == message_id:
            return turn
    raise NotFoundError(f"Answer {message_id} not found")


def _out(row: ChatFeedback) -> AnswerRating:
    return AnswerRating(row.message_id, row.rating, row.note, row.updated_at)  # type: ignore[arg-type]


def rate(thread_id: str, message_id: str, rating: Rating, note: str = "") -> AnswerRating:
    """Save the current user's rating of one answer; rating it again replaces the first.

    Raises:
        NotFoundError: see `_answer`.
        InvalidInputError: the note is too long or the rating unknown.
    """
    if rating not in ("up", "down"):
        raise InvalidInputError({"rating": "Choose up or down."})
    try:
        note = V.free_text(note, label="the note", max_chars=NOTE_MAX_CHARS, required=False)
    except ValueError as exc:
        raise InvalidInputError({"note": str(exc)}) from exc
    answer = _answer(thread_id, message_id)
    made = answer.provenance or {}
    versions = made.get("prompt_versions")
    produced = {
        "model": made.get("model"),
        "provider": made.get("provider"),
        "gateway": made.get("gateway"),
        "prompt_release": made.get("prompt_release"),
        "prompt_versions_json": (
            json.dumps(versions, sort_keys=True) if isinstance(versions, dict) else None
        ),
        "run_id": made.get("run_id"),
    }
    user_id = current_user_id()
    with repo.session_scope() as session:
        row = session.exec(
            select(ChatFeedback).where(
                ChatFeedback.user_id == user_id,
                ChatFeedback.thread_id == thread_id,
                ChatFeedback.message_id == message_id,
            )
        ).first()
        if row is None:
            row = ChatFeedback(
                user_id=user_id, thread_id=thread_id, message_id=message_id, rating=rating
            )
        row.rating = rating
        row.note = note
        row.updated_at = utc_now()
        for key, value in produced.items():
            setattr(row, key, value)
        session.add(row)
        session.commit()
        session.refresh(row)
        return _out(row)


def clear(thread_id: str, message_id: str) -> None:
    """Remove the current user's rating of one answer (nothing happens if there is none).

    Raises:
        NotFoundError: see `_answer`.
    """
    _answer(thread_id, message_id)
    with repo.session_scope() as session:
        for row in session.exec(
            select(ChatFeedback).where(
                ChatFeedback.user_id == current_user_id(),
                ChatFeedback.thread_id == thread_id,
                ChatFeedback.message_id == message_id,
            )
        ).all():
            session.delete(row)


def ratings(thread_id: str) -> dict[str, AnswerRating]:
    """The current user's ratings in one thread, by message id (the caller checked the thread)."""
    with repo.session_scope() as session:
        rows = session.exec(
            select(ChatFeedback).where(
                ChatFeedback.user_id == current_user_id(), ChatFeedback.thread_id == thread_id
            )
        ).all()
        return {row.message_id: _out(row) for row in rows}


def delete_for_thread(thread_id: str) -> None:
    """Remove the current user's ratings in a thread that is being deleted."""
    with repo.session_scope() as session:
        for row in session.exec(
            select(ChatFeedback).where(
                ChatFeedback.user_id == current_user_id(), ChatFeedback.thread_id == thread_id
            )
        ).all():
            session.delete(row)
