# What: a `GmailClient` over the committed synthetic mailbox
#       (data/fixtures/gmail/mailbox.json), for offline mode and tests.
# Why: the whole Gmail journey (preview, import, sync, review, undo, disconnect) must run with
#      no Google account and no network. The fixture answers in the same shapes as Gmail
#      (message resources with base64 parts and attachment stubs, paged lists, history records,
#      an expired history cursor) and goes through the same parser as the real client.
# Used by: app/gmail/service.py (`make_client` in offline mode), tests/test_gmail_*.py.
#
# The mailbox has "steps": step 0 is what exists when the mailbox is connected; each later
# step is mail that arrives afterwards (delivered through history, like real new mail).

import base64
import json
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT
from app.gmail.classify import domain_of
from app.gmail.client import (
    METADATA_HEADERS,
    HistoryPage,
    Label,
    MailMessage,
    MessagePage,
    MessageRef,
    Profile,
    parse_message,
)
from app.gmail.errors import HistoryExpiredError, MessageGoneError
from app.gmail.models import ORIGIN_FIXTURE

MAILBOX_PATH = PROJECT_ROOT / "data" / "fixtures" / "gmail" / "mailbox.json"
_GROUP = re.compile(r"\{([^}]*)\}")
# In a fixture body, "[[date+2]]" is the message's day plus two days ("December 16"), so a
# demo invitation names a day that is still ahead whenever the demo runs.
_DATE_TOKEN = re.compile(r"\[\[date\+(\d{1,2})\]\]")
_TERM = re.compile(r'"([^"]+)"|(\S+)')


@lru_cache
def load_mailbox(path: Path = MAILBOX_PATH) -> dict[str, Any]:
    """The synthetic mailbox as committed (read once)."""
    return json.loads(path.read_text(encoding="utf-8"))


def max_step(mailbox: dict[str, Any] | None = None) -> int:
    return max(int(m.get("step", 0)) for m in (mailbox or load_mailbox())["messages"])


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FixtureGmailClient:
    """The synthetic mailbox as of `step`, with dates counted back from `anchor`.

    `calls` records every read as (method, detail), so tests can assert what was fetched.
    """

    data_origin = ORIGIN_FIXTURE

    def __init__(
        self,
        *,
        step: int = 0,
        anchor: datetime | None = None,
        mailbox: dict[str, Any] | None = None,
    ) -> None:
        self._mailbox = mailbox or load_mailbox()
        self._step = step
        self._anchor = (anchor or datetime.now(UTC)).astimezone(UTC)
        self._floor = int(self._mailbox.get("history_floor", 1000))
        ordered = sorted(
            self._mailbox["messages"], key=lambda m: (int(m.get("step", 0)), -self._age(m))
        )
        # History ids grow with arrival order: first by step, then by date.
        self._history_ids = {m["id"]: self._floor + 10 * (i + 1) for i, m in enumerate(ordered)}
        self._messages = {m["id"]: m for m in ordered}
        self.calls: list[tuple[str, str]] = []

    # ------------------------------------------------------------ helpers

    def _age(self, message: dict[str, Any]) -> float:
        hours, minutes = (int(part) for part in str(message.get("time", "09:00")).split(":"))
        return float(message["days_ago"]) - (hours * 60 + minutes) / 1440

    def _date(self, message: dict[str, Any]) -> datetime:
        hours, minutes = (int(part) for part in str(message.get("time", "09:00")).split(":"))
        day = (self._anchor - timedelta(days=int(message["days_ago"]))).replace(
            hour=hours, minute=minutes, second=0, microsecond=0
        )
        return day

    def _body(self, message: dict[str, Any]) -> str:
        day = self._date(message)
        return _DATE_TOKEN.sub(
            lambda m: (
                f"{(day + timedelta(days=int(m.group(1)))):%B} "
                f"{(day + timedelta(days=int(m.group(1)))).day}"
            ),
            message["body"],
        )

    def _visible(self) -> list[dict[str, Any]]:
        return [m for m in self._messages.values() if int(m.get("step", 0)) <= self._step]

    def _resource(self, message: dict[str, Any], *, full: bool) -> dict[str, Any]:
        """The message as Gmail's API would return it (users.messages resource)."""
        headers = [
            {"name": "From", "value": message["from"]},
            {"name": "To", "value": message["to"]},
            {"name": "Subject", "value": message["subject"]},
            {"name": "Date", "value": self._date(message).strftime("%a, %d %b %Y %H:%M:%S +0000")},
        ]
        payload: dict[str, Any] = {
            "mimeType": "multipart/mixed",
            "headers": [h for h in headers if h["name"] in METADATA_HEADERS],
        }
        if full:
            parts: list[dict[str, Any]] = [
                {
                    "mimeType": "text/plain",
                    "filename": "",
                    "body": {"data": _b64(self._body(message))},
                }
            ]
            if message.get("html"):
                parts.append(
                    {
                        "mimeType": "text/html",
                        "filename": "",
                        "body": {"data": _b64(message["html"])},
                    }
                )
            for index, attachment in enumerate(message.get("attachments") or []):
                parts.append(
                    {
                        "mimeType": attachment["mimeType"],
                        "filename": attachment["filename"],
                        "body": {
                            "attachmentId": f"att-{message['id']}-{index}",
                            "size": attachment.get("size", 0),
                        },
                    }
                )
            payload["parts"] = parts
        return {
            "id": message["id"],
            "threadId": message["threadId"],
            "labelIds": list(message.get("labelIds") or []),
            "internalDate": str(int(self._date(message).timestamp() * 1000)),
            "historyId": str(self._history_ids[message["id"]]),
            "snippet": re.sub(r"\s+", " ", self._body(message))[:160],
            "payload": payload,
        }

    def _matches(self, message: dict[str, Any], query: str) -> bool:
        """Evaluate the subset of Gmail search syntax that app/gmail/queries.py produces."""
        is_sent = "SENT" in (message.get("labelIds") or [])
        if "-in:sent" in query:
            if is_sent:
                return False
        elif "in:sent" in query and not is_sent:
            return False
        stamp = self._date(message).timestamp()
        after = re.search(r"\bafter:(\d+)", query)
        before = re.search(r"\bbefore:(\d+)", query)
        if after and stamp < int(after.group(1)):
            return False
        if before and stamp >= int(before.group(1)):
            return False
        text = f"{message['subject']}\n{self._body(message)}"
        sender = domain_of(message["from"].rsplit("<", 1)[-1])
        for group in _GROUP.findall(query):
            terms = [quoted or bare for quoted, bare in _TERM.findall(group)]
            if not any(self._term_matches(term, text, sender) for term in terms):
                return False
        return True

    @staticmethod
    def _term_matches(term: str, text: str, sender_domain: str) -> bool:
        if term.startswith("from:"):
            wanted = term[5:].lower()
            return sender_domain == wanted or sender_domain.endswith("." + wanted)
        # Gmail matches whole words, not parts of words.
        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.I) is not None

    # ------------------------------------------------------------ GmailClient

    def get_profile(self) -> Profile:
        self.calls.append(("profile", ""))
        newest = max((self._history_ids[m["id"]] for m in self._visible()), default=self._floor)
        return Profile(email=self._mailbox["profile"]["emailAddress"], history_id=str(newest + 5))

    def list_labels(self) -> list[Label]:
        self.calls.append(("labels", ""))
        labels = self._mailbox["labels"]
        return [Label(id=item["id"], name=item["name"], type=item["type"]) for item in labels]

    def list_messages(
        self, *, query: str, label_id: str | None, page_token: str | None, max_results: int
    ) -> MessagePage:
        self.calls.append(("list", query))
        found = [
            m
            for m in self._visible()
            if self._matches(m, query) and (not label_id or label_id in (m.get("labelIds") or []))
        ]
        found.sort(key=self._date, reverse=True)  # newest first, like Gmail
        start = int(page_token or 0)
        page = found[start : start + max_results]
        more = start + max_results < len(found)
        return MessagePage(
            messages=tuple(MessageRef(id=m["id"], thread_id=m["threadId"]) for m in page),
            next_page_token=str(start + max_results) if more else None,
        )

    def get_message(self, message_id: str, *, full: bool) -> MailMessage:
        self.calls.append(("get_full" if full else "get_metadata", message_id))
        message = self._messages.get(message_id)
        if message is None or int(message.get("step", 0)) > self._step:
            raise MessageGoneError(message_id)
        return parse_message(self._resource(message, full=full), full=full)

    def list_history(
        self,
        *,
        start_history_id: str,
        label_id: str | None,
        page_token: str | None,
        max_results: int,
    ) -> HistoryPage:
        self.calls.append(("history", start_history_id))
        start = int(start_history_id)
        if start < self._floor:
            raise HistoryExpiredError("history cursor too old")
        duplicates = set(self._mailbox.get("duplicate_history") or [])
        records: list[tuple[int, str]] = []
        for message in self._visible():
            if label_id and label_id not in (message.get("labelIds") or []):
                continue
            history_id = self._history_ids[message["id"]]
            records.append((history_id, message["id"]))
            if message["id"] in duplicates:
                records.append((history_id + 1, message["id"]))  # delivered twice
        records = sorted(r for r in records if r[0] > start)
        offset = int(page_token or 0)
        page = records[offset : offset + max_results]
        more = offset + max_results < len(records)
        return HistoryPage(
            message_ids=tuple(message_id for _id, message_id in page),
            next_page_token=str(offset + max_results) if more else None,
            history_id=None if more else self.get_profile().history_id,
        )
