# What: tests for the search criteria of job discovery and the rules that match a listing.
# Why: Arbeitnow and Greenhouse have no search parameters, so the app filters locally. The
#      rules must give the documented answers (docs/DISCOVERY.md, "Matching") and must flag
#      a detail a listing does not state instead of guessing it.

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.discovery import derive, matching
from app.discovery.matching import EXAMPLE_CRITERIA, SearchCriteria

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
KOTLIN = "We write everything in Kotlin and have moved most screens to Jetpack Compose."


def _match(criteria: SearchCriteria = EXAMPLE_CRITERIA, **listing):
    fields = {
        "title": "Senior Android Engineer",
        "location": "Berlin",
        "remote": "onsite",
        "seniority": derive.seniority(listing.get("title", "Senior Android Engineer")),
        "language": None,
        "posted_at": NOW - timedelta(days=3),
        "description": KOTLIN,
        "tags": (),
        **listing,
    }
    return matching.match(criteria, now=NOW, **fields)


# ---------------------------------------------------------------- the example query


def test_the_example_query_is_read_as_role_level_places_and_any_of_two_keywords() -> None:
    read = matching.interpret(EXAMPLE_CRITERIA)

    assert read.role_terms == ("android", "engineer") and read.seniority == "senior"
    assert matching.describe(EXAMPLE_CRITERIA) == (
        "Senior Android Engineer · Berlin or remote in Germany · Kotlin or Jetpack Compose"
    )


def test_a_matching_listing_says_why_it_matched() -> None:
    found = _match()

    assert found.matched == [
        "role",
        "seniority: senior",
        "keyword: Kotlin",
        "keyword: Jetpack Compose",
        "location: Berlin",
    ]
    assert found.unknown == [] and found.score > 0


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        ({"title": "Senior iOS Engineer"}, "another role"),
        ({"title": "Junior Android Engineer"}, "another level"),
        ({"title": "Werkstudent Android Engineer"}, "an internship"),
        ({"location": "Munich"}, "another city, not remote"),
        ({"location": "Paris", "remote": "remote"}, "remote, but outside Germany"),
        ({"description": "Java and RxJava."}, "neither Kotlin nor Jetpack Compose"),
        ({"title": "Senior Android Sales Manager"}, "the role noun is missing"),
    ],
)
def test_the_example_query_rejects(listing: dict, why: str) -> None:
    assert _match(**listing) is None, why


@pytest.mark.parametrize(
    ("listing", "reason"),
    [
        ({"title": "Senior Android Developer"}, "role"),  # Engineer = Developer
        ({"title": "Senior Android Entwickler (m/w/d)"}, "role"),
        ({"title": "Lead Android Engineer"}, "seniority: lead"),  # senior accepts lead
        ({"location": "Hamburg", "remote": "remote"}, "remote in Germany"),  # a German city
        ({"location": "Deutschland", "remote": "remote"}, "remote in Germany"),
        ({"location": "Berlin, Germany (Hybrid)", "remote": "hybrid"}, "location: Berlin"),
        ({"description": "", "tags": ("Jetpack Compose",)}, "keyword: Jetpack Compose"),
    ],
)
def test_the_example_query_accepts(listing: dict, reason: str) -> None:
    found = _match(**listing)

    assert found is not None and reason in found.matched


def test_an_exact_level_scores_above_an_accepted_higher_level() -> None:
    assert _match().score > _match(title="Lead Android Engineer").score


# ---------------------------------------------------------------- missing information


@pytest.mark.parametrize(
    ("listing", "unknown"),
    [
        ({"title": "Android Engineer"}, "seniority"),
        ({"location": "Remote", "remote": "remote"}, "remote region"),
        ({"location": None}, "location"),
        ({"description": ""}, "keywords"),  # an alert email has no description
    ],
)
def test_a_detail_the_listing_does_not_state_is_flagged_not_guessed(listing, unknown) -> None:
    kept = _match(**listing)
    strict = _match(EXAMPLE_CRITERIA.model_copy(update={"include_unknown": False}), **listing)

    assert kept is not None and kept.unknown == [unknown]
    assert kept.score < _match().score  # a complete match ranks higher
    assert strict is None  # "include unknown" switched off hides it


def test_language_date_and_work_mode_filters_apply_only_when_the_listing_states_them() -> None:
    criteria = SearchCriteria(
        role="Android Engineer", language="de", posted_within_days=7, work_modes=["remote"]
    )

    german = _match(criteria, language="de", remote="remote")
    english = _match(criteria, language="en", remote="remote")
    old = _match(criteria, language="de", remote="remote", posted_at=NOW - timedelta(days=8))
    onsite = _match(criteria, language="de", remote="onsite")
    silent = _match(criteria, language=None, remote="unknown", posted_at=None)

    assert german.matched == ["role", "work mode: remote", "language: de"]
    assert english is None and old is None and onsite is None
    assert silent.unknown == ["work mode", "language", "posting date"]


def test_a_source_says_which_filter_it_cannot_fully_apply() -> None:
    criteria = SearchCriteria(role="Android", language="en", remote_in=["Germany"])

    assert "no language field" in matching.source_gaps("arbeitnow", criteria)[0]
    assert any("no remote field" in gap for gap in matching.source_gaps("greenhouse", criteria))
    assert matching.source_gaps("arbeitnow", SearchCriteria(role="Android")) == []
    assert matching.source_gaps("saved", SearchCriteria(keywords_any=["Kotlin"])) == [
        "Alert emails carry no description, so keywords are checked against the title only."
    ]


# ---------------------------------------------------------------- words


def test_keywords_match_whole_words_without_case_or_accents() -> None:
    text = derive.fold("We use JavaScript, C++, .NET and Köln-based Jetpack  Compose")

    assert not matching.has_term("Java", text) and matching.has_term("javascript", text)
    assert matching.has_term("C++", text) and not matching.has_term("C", text)
    assert matching.has_term(".net", text) and matching.has_term("koln", text)
    assert matching.has_term("Jetpack Compose", text) and not matching.has_term("", text)


def test_all_of_the_required_keywords_must_appear() -> None:
    criteria = SearchCriteria(role="Android", keywords_all=["Kotlin", "Coroutines"])

    assert _match(criteria) is None
    assert _match(criteria, description="Kotlin with Coroutines") is not None


def test_place_names_match_in_german_and_english() -> None:
    assert matching.place_matches("Munich", "München, Bayern")
    assert matching.place_matches("Köln", "Cologne")
    assert not matching.place_matches("Berlin", "Bernau, Brandenburg")
    assert matching.region_of_remote("Germany", "Remote, Deutschland") is True
    assert matching.region_of_remote("Germany", "Leipzig") is True
    assert matching.region_of_remote("Germany", "Remote, Canada") is False
    assert matching.region_of_remote("Germany", "Remote (EMEA)") is None  # does not say


def test_seniority_and_work_mode_come_from_short_fields_only() -> None:
    assert derive.seniority("Sr. Android Engineer") == "senior"
    assert derive.seniority("Praktikum Android") == "intern"
    assert derive.seniority("Staff Engineer, Mobile") == "lead"
    assert derive.seniority("International Android Engineer") is None  # not "intern"
    assert derive.remote_mode("Android Engineer", "Berlin (Home-Office)") == "remote"
    assert derive.remote_mode("Android Engineer", "Berlin") == "unknown"
    assert derive.remote_mode("Android Engineer", "Berlin", flag=False) == "onsite"


def test_language_is_detected_only_when_the_text_is_clearly_one_language() -> None:
    dutch = (
        "Wat ga je doen? Als engineer werk je binnen een van onze teams aan de ontwikkeling "
        "van de app. Je bent verantwoordelijk voor het ontwerp en je werkt samen met het team "
        "dat de app voor onze klanten bouwt. Wij bieden je een goed salaris en ruimte om te "
        "leren, en je krijgt de kans om met ons te groeien in een team dat bij je past."
    )
    french = (
        "Vous rejoignez notre équipe pour développer une application pour nos clients dans "
        "toute la France. Vous travaillez avec les équipes produit et vous êtes responsable "
        "de la qualité du code. Nous offrons un cadre de travail agréable, des horaires "
        "flexibles et une équipe qui vous accompagne dans votre évolution sur le long terme."
    )

    assert derive.detect_language(dutch) == "nl"  # not "en", although it has "in", "is", "we"
    assert derive.detect_language(french) == "fr"
    assert derive.detect_language("Kotlin, Compose, Berlin.") is None  # too short to tell
    assert derive.detect_language(dutch[:160] + " " + french[:160]) is None  # mixed


# ---------------------------------------------------------------- the criteria themselves


def test_the_same_criteria_in_another_order_are_the_same_search() -> None:
    one = SearchCriteria(role="Android Engineer", keywords_any=["Kotlin", "Jetpack Compose"])
    two = SearchCriteria(role="android  engineer", keywords_any=["jetpack compose", "KOTLIN"])
    other = SearchCriteria(role="Android Engineer", keywords_all=["Kotlin", "Jetpack Compose"])

    assert matching.criteria_hash(one) == matching.criteria_hash(two)
    assert matching.criteria_hash(one) != matching.criteria_hash(other)


def test_criteria_are_cleaned_and_bounded() -> None:
    criteria = SearchCriteria(
        role="  Senior\tAndroid  Engineer ", keywords_any=["Kotlin", " kotlin ", "", "Kotlin"]
    )

    assert criteria.role == "Senior Android Engineer"
    assert criteria.keywords_any == ["Kotlin", "kotlin"]
    for bad in (
        {"role": "x" * 121},
        {"keywords_any": ["x" * 61]},
        {"keywords_all": [str(n) for n in range(11)]},
        {"language": "german"},
        {"posted_within_days": 0},
        {"seniority": "boss"},
        {"work_modes": ["anywhere"]},
    ):
        with pytest.raises(ValidationError):
            SearchCriteria(**bad)


def test_an_empty_search_matches_everything() -> None:
    assert (
        _match(SearchCriteria(), title="Bäcker (m/w/d)", location=None, description="") is not None
    )
    assert matching.describe(SearchCriteria()) == "All newest listings"
