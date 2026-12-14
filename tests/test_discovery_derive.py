# What: tests for turning a posting's HTML into the plain text Find jobs shows
#       (app/discovery/derive.py: plain_text, description_text).
# Why: inline tags used to become spaces ("<strong>Kotlin</strong>, Java" → "Kotlin , Java")
#      and a posting that opens with "About the role" showed that heading twice under the
#      detail pane's own "About the role". Hermetic: pure functions, no network, no model.

import pytest

from app.discovery import derive


def test_inline_tags_leave_no_space_before_punctuation() -> None:
    markup = (
        "<p>We work with <strong>Android</strong>, <strong>Kotlin</strong>, "
        "<em>Jetpack Compose</em> and <a href='https://example.com'>coroutines</a>.</p>"
    )
    assert derive.description_text(markup, 500) == (
        "We work with Android, Kotlin, Jetpack Compose and coroutines."
    )


@pytest.mark.parametrize(
    ("markup", "expected"),
    [
        ("<p>Tools : Gradle , Git ; CI !</p>", "Tools: Gradle, Git; CI!"),
        ("<p>Kotlin ( <b>Compose</b> ) and more</p>", "Kotlin (Compose) and more"),
        ("<p>Ready ?</p>", "Ready?"),
        # A dot that starts a word stays where it is.
        ("<p>We use C# and .NET daily.</p>", "We use C# and .NET daily."),
        # Inline tags inside a word do not split it.
        ("<p>Fron<span>tend</span> work</p>", "Frontend work"),
    ],
)
def test_spaces_around_punctuation_are_tidied(markup: str, expected: str) -> None:
    assert derive.description_text(markup, 500) == expected


def test_block_tags_still_break_lines_and_inline_tags_still_separate_words() -> None:
    markup = "<h3>Team</h3><p>Six engineers</p><ul><li>Kotlin</li><li>Swift</li></ul>"
    assert derive.description_text(markup, 500) == "Team\nSix engineers\nKotlin\nSwift"
    # <td> is not inline: its neighbours stay apart.
    assert derive.plain_text("<table><tr><td>Kotlin</td><td>Senior</td></tr></table>", 500) == (
        "Kotlin Senior"
    )


@pytest.mark.parametrize(
    "heading",
    [
        "<h2>About the role</h2>",
        "<p><strong>About the role:</strong></p>",
        "<h3>About this job</h3>",
        "<h2>Über die Rolle</h2>",
        "&lt;h2&gt;About the role&lt;/h2&gt;",  # entity-encoded, as Greenhouse sends it
    ],
)
def test_an_opening_about_the_role_heading_is_dropped_once(heading: str) -> None:
    markup = f"{heading}<p>You will build our Android app.</p><h2>About the role</h2><p>Again.</p>"
    text = derive.description_text(markup, 500)
    assert text == "You will build our Android app.\nAbout the role\nAgain."


def test_a_description_that_is_only_the_heading_or_starts_otherwise_is_kept() -> None:
    assert derive.description_text("<h2>About the role</h2>", 500) == "About the role"
    assert derive.description_text("<p>About the role we offer: build apps.</p>", 500) == (
        "About the role we offer: build apps."
    )
    # plain_text itself keeps headings: only a posting's description drops it.
    assert (
        derive.plain_text("<h2>About the role</h2><p>Build.</p>", 500) == "About the role\nBuild."
    )


def test_scripts_are_dropped_and_deeper_markup_is_removed_not_decoded() -> None:
    markup = "<p>Hello<script>alert(1)</script> world</p>&amp;lt;b&amp;gt;x&amp;lt;/b&amp;gt;"
    text = derive.description_text(markup, 500)
    assert "alert" not in text and "<" not in text
    assert text.startswith("Hello world")
