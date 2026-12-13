# What: builds the generated files of the redesign's mockup fixture: the Arbeitnow feed page
#       (arbeitnow_page_1.json) and the two-page synthetic CV (Android_Engineer_CV.pdf).
# Why: the redesign (docs/design/) compares every page with six reference images. The seed
#      in app/offline/seed_mockup.py loads data with the same *structure* as those images;
#      these two files are its job search results and its CV. Every person, employer and
#      school here is invented; addresses use example.com and the phone number is not
#      assigned. The CV keeps its contact details only in the page header and mixes date
#      formats on purpose, so CV Studio has those two problems to show.
# Run: uv run python data/fixtures/mockup/build_fixtures.py
#      (rewrites the files next to this script; they are committed, the seed only reads them)
# Used by: app/offline/seed_mockup.py, tests/test_offline_seed_mockup.py.

import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

HERE = Path(__file__).resolve().parent
FONT_DIR = HERE.parents[2] / "app" / "assets" / "fonts"
FONT, FONT_BOLD = "LiberationSans", "LiberationSans-Bold"
PAGE_W, PAGE_H = A4

# ---------------------------------------------------------------- the job feed

# (company, title, location, remote, tags, hours_ago, what the team builds)
LISTINGS: list[tuple[str, str, str, bool, list[str], int, str]] = [
    ("Wellenreiter Mode SE", "Senior Android Engineer", "Berlin", False,
     ["Android", "Kotlin", "Jetpack Compose"], 2,
     "our fashion marketplace app: catalogue, checkout and order tracking"),
    ("Kontor Bank AG", "Senior Android Engineer (m/w/d)", "Berlin", False,
     ["Android", "Kotlin"], 4, "the account, card and savings screens of a mobile-only bank"),
    ("Lieferfalke GmbH", "Senior Android Engineer, Customer App", "Berlin", False,
     ["Android", "Kotlin"], 20, "the customer app for food and grocery delivery"),
    ("Kassenfuchs GmbH", "Senior Android Developer", "Berlin", False,
     ["Android", "Jetpack Compose"], 26, "the merchant app that runs on our card terminals"),
    ("Handelsplatz Invest GmbH", "Lead Android Engineer", "Berlin", False,
     ["Android", "Kotlin", "Jetpack Compose"], 40, "trading and portfolio screens of a broker app"),
    ("Sternwarte Games GmbH", "Senior Android Engineer", "Germany", True,
     ["Remote", "Android", "Kotlin"], 46, "casual puzzle games with a shared Kotlin engine"),
    ("Fahrradkurier Digital GmbH", "Senior Android Engineer", "Germany", True,
     ["Remote", "Android", "Kotlin"], 70, "the rider app of a bicycle courier network"),
    ("Mietwerk Proptech GmbH", "Senior Android Entwickler (m/w/d)", "Berlin", False,
     ["Android", "Kotlin"], 75, "die Mieter-App für Schadensmeldungen und Dokumente"),
    ("Funkturm Media GmbH", "Senior Android Engineer (Kotlin Multiplatform)", "Berlin", False,
     ["Android", "Kotlin"], 96, "a podcast player shared with iOS through KMP"),
    ("Blauwal Versicherung AG", "Senior Android Engineer", "Remote, Germany", True,
     ["Remote", "Android", "Jetpack Compose"], 118, "claims self-service for an insurer"),
    ("Sonnendeck Energy GmbH", "Senior Android Engineer", "Berlin", False,
     ["Android", "Jetpack Compose"], 122, "an app that steers home batteries and heat pumps"),
    ("Pixelhafen Studios GmbH", "Lead Android Developer", "Berlin", False,
     ["Android", "Kotlin"], 140, "client apps for museums and city guides"),
    ("Wegweiser Navigation GmbH", "Senior Android Engineer", "Germany", True,
     ["Remote", "Android", "Kotlin"], 150, "offline maps and turn-by-turn navigation"),
    ("Kiezkasse eG", "Senior Android Engineer", "Berlin", False,
     ["Android", "Kotlin"], 165, "the banking app of a cooperative bank"),
    ("Morgentau Health GmbH", "Senior Android Engineer", "Berlin", False,
     ["Android", "Jetpack Compose"], 190, "a medication reminder app used with pharmacies"),
    ("Kranichflug Reisen GmbH", "Senior Android Engineer", "Berlin", False,
     ["Android", "Kotlin"], 210, "booking and boarding passes for a travel app"),
    # Shown to the search, but not matches: another platform, another role, another country.
    ("Kontor Bank AG", "Senior iOS Engineer", "Berlin", False,
     ["iOS", "Swift"], 5, "the iOS version of a mobile-only bank"),
    ("Lieferfalke GmbH", "Backend Engineer (Go)", "Berlin", False,
     ["Go", "Backend"], 30, "order routing services for a delivery platform"),
    ("Lumière Mobilité SAS", "Senior Android Engineer", "Paris", False,
     ["Android", "Kotlin"], 50, "a ride-sharing app in France"),
]  # fmt: skip


def _slug(text: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "-" for c in text)
    return "-".join(part for part in out.split("-") if part)


def _description(company: str, title: str, builds: str, tags: list[str]) -> str:
    stack = ", ".join(f"<strong>{escape(t)}</strong>" for t in tags if t not in ("Remote",))
    if "Entwickler" in title:
        return (
            f"<h2>Über die Rolle</h2><p>Du entwickelst {escape(builds)} weiter. Unser Stack: "
            f"{stack}, Coroutines und automatisierte Tests.</p><ul><li>Mehrjährige Erfahrung "
            "mit Android-Apps im Store</li><li>Freude an Code-Reviews und klarer Architektur"
            "</li></ul><p>Hybrides Arbeiten in Berlin, zwei Bürotage pro Woche.</p>"
        )
    return (
        f"<h2>About the role</h2><p>Join {escape(company)} and build {escape(builds)}. "
        f"We work with {stack}, coroutines and a solid test suite.</p><ul><li>You have "
        "shipped Android apps that people use every day</li><li>You care about performance, "
        "accessibility and readable code</li></ul><p>Synthetic sample ad (mockup fixture).</p>"
    )


def build_feed(path: Path) -> None:
    """One page in Arbeitnow's feed shape. `hours_ago` replaces `created_at`: the seed turns
    it into a timestamp when it runs, so "2h ago" stays true on every run."""
    data = []
    for index, (company, title, location, remote, tags, hours, builds) in enumerate(LISTINGS):
        slug = f"mockup-{_slug(title)}-{_slug(location)}-{991001 + index}"
        data.append(
            {
                "slug": slug,
                "company_name": company,
                "title": title,
                "description": _description(company, title, builds, tags),
                "remote": remote,
                "url": f"https://www.arbeitnow.com/jobs/companies/mockup-{_slug(company)}/{slug}",
                "tags": tags,
                "job_types": ["Full Time"],
                "location": location,
                "hours_ago": hours,
            }
        )
    payload = {
        "data": data,
        "links": {"first": None, "last": None, "prev": None, "next": None},
        "meta": {
            "current_page": 1,
            "per_page": len(data),
            "terms": "SYNTHETIC FIXTURE: invented companies and jobs, not provider data.",
            "info": "Mockup fixture for the redesign; same shape as Arbeitnow's job-board API.",
        },
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- the CV

NAME = "Alex Novak"
EMAIL = "alex.novak@example.com"
PHONE = "+49 30 5550 0142"
CITY = "Berlin, Germany"

# Date formats are mixed on purpose (03/2021, Jan 2018, 2015-2017, Sept. 2013).
JOBS = [
    (
        "Senior Android Engineer",
        "Brunnenstein Mobility GmbH, Berlin",
        "03/2021 – present",
        [
            "Lead the Android app for shared e-scooters (1.2 million monthly users), written in "
            "Kotlin with Jetpack Compose and coroutines.",
            "Cut cold-start time by 38 % through baseline profiles and lazy initialisation.",
            "Moved 70 % of the screens from XML views to Jetpack Compose without a feature "
            "freeze, screen by screen behind flags.",
            "Introduced screenshot tests and a release train; crash-free sessions rose from "
            "99.1 % to 99.7 %.",
            "Mentor two mid-level engineers and run the Android guild's monthly review.",
        ],
    ),
    (
        "Android Engineer",
        "Kupferkessel Commerce AG, Hamburg",
        "Jan 2018 – Feb 2021",
        [
            "Built checkout and payment flows of a marketplace app in Kotlin (MVVM, Hilt, Room).",
            "Added offline support for the order history with WorkManager and Room.",
            "Worked with backend and design on an accessible component library.",
        ],
    ),
    (
        "Junior Android Developer",
        "Sandbank Apps UG, Kiel",
        "2015-2017",
        [
            "Maintained three client apps in Java; ported the newest one to Kotlin.",
            "Set up continuous integration with Gradle and automated Play Store uploads.",
        ],
    ),
]
EDUCATION = [
    ("B.Sc. Computer Science", "Hochschule Lindenau", "Sept. 2011 – 2015"),
]
SKILLS = [
    ("Languages", "Kotlin, Java, SQL"),
    ("Android", "Jetpack Compose, Coroutines, Flow, Hilt, Room, WorkManager, Navigation"),
    ("Quality", "JUnit, Espresso, screenshot tests, baseline profiles, Firebase Crashlytics"),
    ("Tools", "Android Studio, Gradle, Git, GitHub Actions, Figma"),
]
LANGUAGES = "English (C1), German (native), Czech (B1)"
PROJECTS = [
    (
        "Open-source: compose-calendar-kit",
        "A small Jetpack Compose library for date pickers; 400 stars, used in two shipping apps.",
    ),
    (
        "Talk: “Moving a large app to Compose, one screen at a time”",
        "Android meetup Berlin, 2025.",
    ),
]


def _style(name: str, size: float, bold: bool = False, before: float = 0) -> ParagraphStyle:
    return ParagraphStyle(
        name,
        fontName=FONT_BOLD if bold else FONT,
        fontSize=size,
        leading=size * 1.35,
        spaceBefore=before,
        spaceAfter=2,
    )


NAME_STYLE = _style("name", 22, bold=True)
ROLE_STYLE = _style("role", 11)
HEADING = _style("heading", 13, bold=True, before=12)
ENTRY = _style("entry", 10.5, bold=True, before=6)
BODY = _style("body", 10)
BULLET = ParagraphStyle(
    "bullet", parent=BODY, leftIndent=12, bulletIndent=2, bulletFontName=FONT
)


def _p(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(text), style)


def _header(canvas, _doc) -> None:
    """Contact details in the top margin of every page: the page header, not the body."""
    canvas.saveState()
    canvas.setFont(FONT, 9)
    canvas.drawString(2.0 * cm, PAGE_H - 1.2 * cm, f"{CITY}  ·  {EMAIL}  ·  {PHONE}")
    canvas.drawRightString(PAGE_W - 2.0 * cm, PAGE_H - 1.2 * cm, "github.com/alex-novak-demo")
    canvas.restoreState()


def build_cv(path: Path) -> None:
    pdfmetrics.registerFont(TTFont(FONT, str(FONT_DIR / "LiberationSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "LiberationSans-Bold.ttf")))
    story: list = [_p(NAME, NAME_STYLE), _p("Senior Android Engineer", ROLE_STYLE)]
    story += [
        _p("Profile", HEADING),
        _p(
            "Senior Android engineer with 9 years of experience building fast, accessible "
            "Android apps with Kotlin, Jetpack Compose and modern Android tooling. I like "
            "measurable performance work, clean architecture and helping a team ship often."
        ),
        _p("Experience", HEADING),
    ]
    for title, organisation, dates, bullets in JOBS:
        story.append(_p(f"{title} — {organisation}", ENTRY))
        story.append(_p(dates))
        story += [Paragraph(escape(b), BULLET, bulletText="•") for b in bullets]
    story.append(PageBreak())
    story.append(_p("Technical Skills", HEADING))
    story += [_p(f"{label}: {values}") for label, values in SKILLS]
    story.append(_p("Projects", HEADING))
    for title, text in PROJECTS:
        story += [_p(title, ENTRY), _p(text)]
    story.append(_p("Education", HEADING))
    for degree, school, dates in EDUCATION:
        story += [_p(f"{degree} — {school}", ENTRY), _p(dates)]
    story += [_p("Languages", HEADING), _p(LANGUAGES), Spacer(1, 6)]
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        topMargin=2.6 * cm,
        bottomMargin=2.0 * cm,
        leftMargin=2.0 * cm,
        rightMargin=2.0 * cm,
        title=f"CV {NAME}",
        author="Job-Copilot synthetic fixture",
        invariant=1,  # the same bytes on every build
    )
    doc.build(story, onFirstPage=_header, onLaterPages=_header)


def main() -> None:
    build_feed(HERE / "arbeitnow_page_1.json")
    build_cv(HERE / "Android_Engineer_CV.pdf")
    print("Wrote arbeitnow_page_1.json and Android_Engineer_CV.pdf")


if __name__ == "__main__":
    main()
