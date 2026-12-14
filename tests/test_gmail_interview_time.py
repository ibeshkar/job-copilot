# What: the local rules that find an interview's start in an invitation
#       (app/gmail/interview_time.py): English and German formats, the zone, the year, and
#       every unclear case that must propose nothing.
# Why: a wrong proposal would put a wrong date on the user's card; none is better than a guess.

from datetime import UTC, datetime

import pytest

from app.gmail.interview_time import DEFAULT_ZONE, find_interview_time

SENT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)  # a Sunday


@pytest.mark.parametrize(
    ("text", "expected", "zone"),
    [
        # English
        ("We'd like to invite you to a video interview on December 16 at 10:00 CET.",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), "Europe/Berlin"),
        ("Interview: Tuesday, Dec 16th, 2:30 pm (UTC)",
         datetime(2026, 12, 16, 14, 30, tzinfo=UTC), "UTC"),
        ("Your interview is at 10:00 CET on Tuesday, December 16.",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), "Europe/Berlin"),
        ("Interview on 16 December · 10:00",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), DEFAULT_ZONE),
        ("See you on January 5 at 9:00 CET",  # next year: the message is from December
         datetime(2027, 1, 5, 8, 0, tzinfo=UTC), "Europe/Berlin"),
        # German
        ("Einladung: am 16.12. um 10 Uhr bei uns im Büro.",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), DEFAULT_ZONE),
        ("Wir laden Sie am Dienstag, den 16. Dezember 2026 um 14:30 Uhr ein.",
         datetime(2026, 12, 16, 13, 30, tzinfo=UTC), DEFAULT_ZONE),
        ("Termin: 16.12.2026, 10:00 Uhr MEZ",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), "Europe/Berlin"),
        ("Android 14.1. Bitte kommen Sie am 16.12. um 10:30 Uhr.",  # a version is no date
         datetime(2026, 12, 16, 9, 30, tzinfo=UTC), DEFAULT_ZONE),
        # The same time named twice is still one proposal.
        ("Interview on December 16 at 10:00 CET. Reminder: December 16 at 10:00 CET.",
         datetime(2026, 12, 16, 9, 0, tzinfo=UTC), "Europe/Berlin"),
    ],
)  # fmt: skip
def test_a_stated_time_is_proposed(text: str, expected: datetime, zone: str) -> None:
    found = find_interview_time(text, SENT)

    assert found is not None
    assert found.at == expected and found.at.tzinfo is not None
    assert found.timezone == zone


def test_summer_time_is_taken_from_the_zone() -> None:
    found = find_interview_time("Interview am 16.06. um 10 Uhr", datetime(2026, 6, 1, tzinfo=UTC))

    assert found is not None and found.at == datetime(2026, 6, 16, 8, 0, tzinfo=UTC)  # CEST


@pytest.mark.parametrize(
    "text",
    [
        "Please reply with two time slots that suit you next week.",  # no date at all
        "Bitte nennen Sie uns zwei Termine in der kommenden Woche.",
        "Would December 16 at 10:00 or December 17 at 14:00 work?",  # two different times
        "Am 16.12. um 10 Uhr oder am 17.12. um 14 Uhr?",
        "We can meet on December 16.",  # a day without a time
        "We will call you at 10:00.",  # a time without a day
        "Let's talk next Tuesday at 10:00.",  # a relative day
        "Thank you for the interview on December 1 at 10:00.",  # already past
        "Interview on 31.02. um 10 Uhr",  # no such day
        "Interview on December 16 at 25:00",  # no such time
        "",
    ],
)
def test_an_unclear_message_proposes_nothing(text: str) -> None:
    assert find_interview_time(text, SENT) is None
