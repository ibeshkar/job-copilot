# What: finds the one date and time an interview invitation names ("December 16 at 10:00 CET",
#       "16.12. um 10 Uhr", "am 16. Dezember um 14:30 Uhr"), by fixed local rules. No model.
# Why: the Inbox proposes the interview's time; the user confirms it, which sets the card's next
#      action. Only the resulting datetime and timezone are kept (on the evidence row), never
#      the text around it. Anything unclear proposes nothing: no time, no date, a relative date
#      ("next Tuesday"), two different times ("Monday or Tuesday"), a date in the past or more
#      than a year after the message.
# Used by: app/gmail/sync.py (`inspect`, for interview invitations only).

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Without a stated zone the time is read as German local time (the app's market; documented in
# docs/GMAIL.md). The proposal says which zone it used, and the user confirms it.
DEFAULT_ZONE = "Europe/Berlin"

_ZONES = {
    "cet": "Europe/Berlin",
    "cest": "Europe/Berlin",
    "mez": "Europe/Berlin",
    "mesz": "Europe/Berlin",
    "berlin": "Europe/Berlin",
    "german time": "Europe/Berlin",
    "deutscher zeit": "Europe/Berlin",
    "utc": "UTC",
    "gmt": "UTC",
}

_MONTHS = {
    "january": 1, "jan": 1, "januar": 1, "jänner": 1,
    "february": 2, "feb": 2, "februar": 2,
    "march": 3, "mar": 3, "märz": 3, "maerz": 3, "mär": 3,
    "april": 4, "apr": 4,
    "may": 5, "mai": 5,
    "june": 6, "jun": 6, "juni": 6,
    "july": 7, "jul": 7, "juli": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12, "dezember": 12, "dez": 12,
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_WEEKDAY = (
    r"(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|sday|urday)?|"
    r"montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag"
)

# Dates. Each pattern names its groups day, month (a number or a name) and an optional year.
_DATES = (
    # December 16, Dec 16th, December 16 2026, December 16, 2026
    re.compile(
        rf"\b(?P<mname>{_MONTH})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<year>20\d\d))?",
        re.I,
    ),
    # 16 December, 16th Dec 2026, 16. Dezember (2026)
    re.compile(
        rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?P<mname>{_MONTH})\b\.?(?:\s+(?P<year>20\d\d))?",
        re.I,
    ),
    # 16.12. / 16.12.2026 / 16.12.26
    re.compile(r"(?<![\d.])(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>(?:20)?\d\d)?(?![\d])"),
)

# Times: 10:00, 10.30 Uhr, 10 Uhr, 2 pm, 2:30 p.m., 14h
_TIME = re.compile(
    r"(?<![\d.:])(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))?\s*"
    r"(?P<suffix>uhr\b|h\b|a\.?m\.?|p\.?m\.?)?(?![\d])",
    re.I,
)
_ZONE = re.compile(
    r"^\s*\(?\s*(?P<zone>cest|cet|mesz|mez|utc|gmt|german time|deutscher zeit|"
    r"\(?berlin\)?|europe/berlin)\b",
    re.I,
)
# Between a date and its time: "at", "um", ",", "–", "from", "ab", a weekday …
_JOIN = re.compile(r"^[\s,·|\-–—]*(?:(?:at|um|ab|from|von|starting at|beginning at)\s+)?$", re.I)
# Or before it: "at 10:00 CET on December 16", "um 10 Uhr am 16.12."
_TIME_BEFORE = re.compile(
    r"(?<![\d.:])(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))?\s*"
    r"(?P<suffix>uhr\b|h\b|a\.?m\.?|p\.?m\.?)?\s*"
    r"(?:\(?(?P<zone>cest|cet|mesz|mez|utc|gmt)\)?\s*)?"
    r"[,·]?\s*(?:on|am|,)?\s*(?:(?:" + _WEEKDAY + r"),?\s*(?:the|den)?\s*)?$",
    re.I,
)
# Before a date: an optional weekday ("Tuesday, December 16"; "am Dienstag, 16.12.").
_MAX_GAP = 25  # characters between a date and its time

# Words that make a time not a fixed appointment.
_TENTATIVE = re.compile(
    r"\b(or|oder|alternativ(?:ely)?|bis spätestens|until|deadline|by (?:the )?end)\b", re.I
)


@dataclass(frozen=True)
class InterviewTime:
    """A proposed interview start: the moment (UTC) and the zone it was stated in."""

    at: datetime  # timezone-aware, UTC
    timezone: str  # IANA name, e.g. "Europe/Berlin"


def _month(match: re.Match[str]) -> int | None:
    named = match.groupdict().get("mname")
    if named:
        return _MONTHS.get(named.lower().rstrip("."))
    number = match.groupdict().get("month")
    return int(number) if number else None


def _hour(match: re.Match[str]) -> tuple[int, int] | None:
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    suffix = (match.group("suffix") or "").lower().replace(".", "")
    if not match.group("minute") and not suffix:
        return None  # "16" alone is not a time
    if suffix in ("am", "pm"):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _year(raw: str | None, month: int, day: int, sent: date) -> int | None:
    if raw:
        year = int(raw)
        return year + 2000 if year < 100 else year
    # No year: this year's day, or next year's when this year's is more than half a year
    # before the message ("January 5" in a December mail). A day a few weeks back is in the
    # past (the caller drops it), not next year.
    try:
        this_year = date(sent.year, month, day)
    except ValueError:
        return None
    return sent.year + 1 if (sent - this_year).days > 183 else sent.year


def _candidates(text: str, sent: date) -> list[tuple[datetime, str]]:
    found: list[tuple[datetime, str]] = []
    taken: list[tuple[int, int]] = []
    for pattern in _DATES:
        for match in pattern.finditer(text):
            if any(start < match.end() and match.start() < end for start, end in taken):
                continue  # the same date read by another pattern
            month, day = _month(match), int(match.group("day"))
            if month is None or not 1 <= month <= 12 or not 1 <= day <= 31:
                continue
            year = _year(match.group("year"), month, day, sent)
            if year is None:
                continue
            try:
                day_value = date(year, month, day)
            except ValueError:
                continue
            taken.append((match.start(), match.end()))
            clock = _time_after(text, match.end()) or _time_before(text, match.start())
            if clock is None:
                continue
            (hour, minute), zone = clock
            local = datetime.combine(day_value, time(hour, minute), tzinfo=ZoneInfo(zone))
            found.append((local.astimezone(UTC), zone))
    return found


def _zone_name(raw: str | None) -> str:
    return _ZONES.get(raw.strip("()").lower(), DEFAULT_ZONE) if raw else DEFAULT_ZONE


def _time_after(text: str, end: int) -> tuple[tuple[int, int], str] | None:
    """The time right after a date ("December 16 at 10:00 CET", "16.12. um 10 Uhr")."""
    tail = text[end : end + _MAX_GAP + 12]
    clock = _TIME.search(tail)
    if clock is None or clock.start() > _MAX_GAP or not _JOIN.match(tail[: clock.start()]):
        return None
    hour = _hour(clock)
    if hour is None:
        return None
    zone = _ZONE.match(tail[clock.end() :])
    return hour, _zone_name(zone.group("zone") if zone else None)


def _time_before(text: str, start: int) -> tuple[tuple[int, int], str] | None:
    """The time right before a date ("at 10:00 CET on Tuesday, December 16")."""
    head = text[max(0, start - _MAX_GAP - 20) : start]
    clock = _TIME_BEFORE.search(head)
    if clock is None:
        return None
    hour = _hour(clock)
    if hour is None:
        return None
    return hour, _zone_name(clock.group("zone"))


def find_interview_time(text: str, sent_at: datetime) -> InterviewTime | None:
    """The one interview time `text` names, or None when there is none or it is unclear.

    Args:
        text: the subject and the readable body of an interview invitation, in memory only.
        sent_at: the message's date; a time before it, or more than a year after it, is not
            a proposal.
    """
    if not text:
        return None
    flat = re.sub(r"\s+", " ", text)
    sent = sent_at.astimezone(UTC)
    found = _candidates(flat, sent.date())
    moments = {moment for moment, _zone in found}
    if len(moments) != 1:
        return None  # nothing, or two different times ("Monday or Tuesday")
    moment, zone = found[0]
    if moment < sent or moment > sent + timedelta(days=366):
        return None
    if _TENTATIVE.search(flat) and len(found) > 1:
        return None
    return InterviewTime(at=moment, timezone=zone)
