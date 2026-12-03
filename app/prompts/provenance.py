# What: remembers which prompts (id + version) were rendered during one user action, together
#       with the model, the provider and a run id. `collect()` opens the record, the prompt
#       registry adds to it on every render, and the code that saves a draft reads it.
# Why: a saved draft or a rating must be traceable to what produced it (docs/PROMPTS.md). A
#      context variable carries the record through the graph, so no node has to pass it on:
#      LangGraph copies the context into the threads that run nodes, and the copy points at the
#      same record object.
# Used by: app/services/observability.py (`track_run` opens it), app/prompts/registry.py
#          (records renders), app/services/applications.py and app/db/repo.py (store it on
#          drafts, finished interviews and usage rows).

import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import NamedTuple

GATEWAY_OPENROUTER = "openrouter"
OFFLINE = "offline"  # JOBCOPILOT_OFFLINE: a local stand-in answered, no provider was called


def provider_of(model: str | None) -> str | None:
    """The provider part of an OpenRouter model id: "openai/gpt-4o-mini" → "openai".

    None if the id has no provider part (then we don't know it and don't guess).
    """
    if not model or "/" not in model:
        return None
    return model.split("/", 1)[0] or None


@dataclass(frozen=True)
class Provenance:
    """What produced an AI output: a snapshot of one run, safe to store."""

    run_id: str  # uuid4 hex; also sent to LangSmith as the metadata field `app_run_id`
    action: str  # e.g. "draft", "redraft", "interview"
    model: str | None  # the model id the app asked for, e.g. "openai/gpt-4o-mini"
    provider: str | None  # "openai"
    gateway: str | None  # "openrouter", or "offline"
    prompt_release: str  # the release label, e.g. "2026-12-01.1+3fa9c2d1"
    prompt_versions: dict[str, str]  # only the prompts rendered so far: {"draft_writer": "…"}
    generated_at: datetime


@dataclass
class RunRecord:
    """The live record of one action. Prompt renders are added while the action runs."""

    action: str
    model: str | None
    provider: str | None
    gateway: str | None
    prompt_release: str
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    prompt_versions: dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, prompt_id: str, version: str) -> None:
        """Note that a prompt was rendered (graph nodes may do this from several threads)."""
        with self._lock:
            self.prompt_versions[prompt_id] = version

    def snapshot(self) -> Provenance:
        """The record as it stands now, as an immutable value."""
        with self._lock:
            versions = dict(sorted(self.prompt_versions.items()))
        return Provenance(
            run_id=self.run_id,
            action=self.action,
            model=self.model,
            provider=self.provider,
            gateway=self.gateway,
            prompt_release=self.prompt_release,
            prompt_versions=versions,
            generated_at=datetime.now(UTC),
        )


class PromptRef(NamedTuple):
    """One rendered prompt: its stable id and content-derived version."""

    prompt_id: str  # e.g. "draft_writer"
    version: str  # e.g. "6e596b5db434"


_current: ContextVar[RunRecord | None] = ContextVar("job_copilot_prompt_run", default=None)
_last: ContextVar[PromptRef | None] = ContextVar("job_copilot_last_prompt", default=None)


@contextmanager
def collect(
    action: str,
    *,
    model: str | None,
    prompt_release: str,
    gateway: str | None = GATEWAY_OPENROUTER,
    provider: str | None = None,
) -> Iterator[RunRecord]:
    """Open the record for one action; every prompt rendered inside the block is added to it.

    A block inside another block gets its own record (e.g. a salary estimate that runs inside
    a chat turn), and the outer one continues afterwards.

    Example:
        with collect("draft", model="openai/gpt-4o-mini", prompt_release="2026-12-01.1") as run:
            graph.invoke(...)
        run.prompt_versions  # → {"draft_writer": "9c1f…", "output_guard": "77ab…"}
    """
    record = RunRecord(
        action=action,
        model=model,
        provider=provider or provider_of(model),
        gateway=gateway,
        prompt_release=prompt_release,
    )
    token = _current.set(record)
    try:
        yield record
    finally:
        # ValueError: a streaming generator was closed from another context; the variable
        # dies with that context anyway.
        with suppress(ValueError):
            _current.reset(token)


def record_render(prompt_id: str, version: str) -> None:
    """Called by the registry on every render: notes the prompt as the last one rendered in
    this context and, inside `collect()`, adds it to the running action's record."""
    _last.set(PromptRef(prompt_id, version))
    record = _current.get()
    if record is not None:
        record.record(prompt_id, version)


def last_render() -> PromptRef | None:
    """The prompt most recently rendered in this context (thread, task or graph node), or None.

    For code that sends the messages a builder just returned and wants to label that one
    model call with its prompt (per-call metrics):

        messages = draft_writer_messages(...)
        ref = last_render()  # PromptRef("draft_writer", "6e596b5db434")

    Read it right after the builder call, in the same thread: a later render in the same
    context replaces it, and a context that rendered nothing sees the value it was copied with.
    """
    return _last.get()


def current_run() -> RunRecord | None:
    """The live record of the action that is running, or None."""
    return _current.get()


def current_provenance() -> Provenance | None:
    """A snapshot of the running action's provenance, or None outside any action."""
    record = _current.get()
    return record.snapshot() if record is not None else None
