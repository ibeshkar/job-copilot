# What: tests for the suggested edits of a CV review: the fact-preservation check
#       (app/ats/grounding.py), the deterministic edits (suggest.py), applying them
#       (content.py) and the job-skill comparison (tailoring.py).
# Why: an edit may rearrange and tidy the user's own words but must never add a figure, a
#      date, an employer or a skill. These tests pin that a fabricated metric is rejected,
#      that every built-in edit only moves existing text, and that accepting edits in any
#      order gives the same CV.

import io
import itertools
from pathlib import Path

import pytest
from docx import Document

from app.ats import grounding, suggest
from app.ats.checks import measure, run_checks, section_reports
from app.ats.content import apply_ops, build_content
from app.ats.extract import extract, extract_bytes
from app.ats.schema import NewBlock, Op
from app.ats.tailoring import job_terms, split_terms

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "ats"
CV = (
    "Senior Data Engineer\nNordlicht Analytics GmbH, Berlin | 03/2021 - Present\n"
    "- Cut nightly pipeline runtime by 42% by moving 180 Airflow jobs to incremental loads.\n"
    "- Built dbt models behind 35 dashboards used by 1,200 employees.\n"
    "Skills: Python, SQL, Kafka"
)


def prepared(name: str, data: bytes | None = None):
    """(extraction, content, suggestions by key) for a fixture or for given .docx bytes."""
    if data is None:
        extraction = extract(name, (FIXTURES / name).read_bytes())
    else:
        extraction = extract_bytes("docx", data)
    parser, intended = section_reports(extraction)
    findings = run_checks(extraction, parser, intended, measure(extraction, parser, intended))
    content = build_content(extraction)
    drafts = suggest.build_suggestions(extraction, content, findings)
    return extraction, content, {draft.key: draft for draft in drafts}


def _letters(text: str) -> list[str]:
    return sorted("".join(text.split()))


# ---------------------------------------------------------------- fact check


def test_a_fabricated_metric_is_rejected() -> None:
    result = grounding.check("- Cut nightly pipeline runtime by 65% for 180 Airflow jobs.", [CV])
    assert result.status == "rejected" and result.unsupported == ["65"]


@pytest.mark.parametrize(
    ("proposal", "unsupported"),
    [
        ("Built dbt models and Snowflake pipelines.", ["Snowflake"]),  # a new skill
        ("Built dbt models with kubernetes.", ["kubernetes"]),  # … also in lower case
        ("Data Engineer at Hafenwerk Logistics", ["Hafenwerk", "Logistics"]),  # a new employer
        # A changed date: neither the figure nor the date as written is in the CV.
        ("Nordlicht Analytics GmbH, Berlin | 04/2021 - Present", ["04", "04/2021"]),
        ("Built dbt models behind 35 dashboards used by 12,000 employees.", ["12,000"]),
        ("Senior Data Engineer, AWS certified", ["AWS"]),
        ("Lead Data Engineer", ["Lead"]),  # a new title word
        ("English C2", ["English", "C2"]),
    ],
)
def test_new_figures_dates_names_and_skills_are_rejected(proposal, unsupported) -> None:
    result = grounding.check(proposal, [CV])
    assert result.status == "rejected" and result.unsupported == unsupported


def test_rewording_with_the_cvs_own_facts_is_grounded() -> None:
    result = grounding.check(
        "- Cut nightly pipeline runtime by 42% for 180 Airflow jobs with incremental loads.",
        [CV],
    )
    assert result.status == "grounded" and result.unsupported == [] and result.new_words == []
    # "1,200" and "1200" are the same figure; a sentence may start with a capital.
    assert grounding.check("Used by 1200 employees.", [CV]).status == "grounded"


def test_ordinary_new_words_are_flagged_for_the_user_not_rejected() -> None:
    result = grounding.check("- Rebuilt dbt models behind 35 dashboards quickly.", [CV])
    assert result.status == "flagged"
    assert result.unsupported == [] and result.new_words == ["Rebuilt", "quickly"]


def test_confirmed_facts_and_allowed_wording_extend_what_is_approved() -> None:
    assert grounding.check("Kotlin", [CV]).status == "rejected"
    assert grounding.check("Kotlin", [CV, "Has experience with Kotlin."]).status == "grounded"
    assert grounding.check("Work Experience", [CV]).status == "rejected"
    assert grounding.check("Work Experience", [CV], suggest.HEADING_WORDS).status == "grounded"


# ---------------------------------------------------------------- built-in edits


@pytest.mark.parametrize(
    ("name", "table_key"),
    [("two_column_header_table.pdf", "table:1"), ("two_column_header_table.docx", "table:2")],
)
def test_two_column_cv_gets_layout_edits_that_only_move_text(name: str, table_key: str) -> None:
    extraction, content, drafts = prepared(name)

    assert list(drafts) == ["reading_order", "contact_to_body", table_key, "heading:b23"]
    assert all(draft.grounding.status == "grounded" for draft in drafts.values())
    assert all(draft.source == "deterministic" for draft in drafts.values())
    assert {d.category for d in drafts.values()} == {"parseability"}

    order = drafts["reading_order"]
    assert order.finding_key == "reading_order" and order.rubric_id == "reading_order"
    assert _letters(order.original_text) == _letters(order.proposed_text)  # nothing added
    assert order.original_text != order.proposed_text
    proposed = order.proposed_text.splitlines()
    assert proposed.index("Tools") < proposed.index("Profile") < proposed.index("Education")

    contact = drafts["contact_to_body"]
    assert contact.proposed_text == (
        "mira.solberg@example.com | +49 30 5550142 | Berlin, Germany | "
        "linkedin.com/in/mira-solberg-example"
    )
    assert "mira.solberg@example.com" in contact.original_text

    table = drafts[table_key]
    assert table.original_text.splitlines()[:4] == ["Skill", "Level", "Python", "Advanced"]
    assert table.proposed_text.splitlines() == [
        "Skill: Level", "Python: Advanced", "SQL: Advanced", "Apache Airflow: Advanced",
        "Kafka: Intermediate", "dbt: Intermediate", "Terraform: Basic",
    ]  # fmt: skip

    heading = drafts["heading:b23"]
    assert (heading.original_text, heading.proposed_text) == (
        "Where I've Worked",
        "Work Experience",
    )
    assert heading.kind == "wording"
    assert content.blocks[22].text == "Where I've Worked"
    assert extraction.status == "ok"


@pytest.mark.parametrize(
    "name",
    ["clean_single_column.pdf", "clean_single_column.docx", "german_headings.pdf",
     "newspaper_columns.docx", "scanned_image_only.pdf"],
)  # fmt: skip
def test_cvs_without_fixable_layout_problems_get_no_edits(name: str) -> None:
    _extraction, _content, drafts = prepared(name)
    assert drafts == {}


def test_the_original_blocks_follow_the_parser_and_join_wrapped_pdf_lines() -> None:
    extraction, content, _drafts = prepared("two_column_header_table.pdf")

    assert [block.id for block in content.blocks][:3] == ["b1", "b2", "b3"]
    assert content.blocks[0].region == "header" and content.blocks[0].kind == "contact"
    assert content.blocks[3].kind == "name" and content.blocks[3].text == "Mira Solberg"
    summary = next(block for block in content.blocks if block.text.startswith("Data engineer"))
    assert summary.text.endswith("logistics and analytics teams.")
    assert len(summary.line_indexes) == 2  # two visual lines, one paragraph
    bullet = next(block for block in content.blocks if "180 Airflow jobs" in block.text)
    assert bullet.kind == "bullet" and bullet.text.endswith("incremental loads.")
    # As a parser files it: the skills table rows end up under "Profile".
    python = next(block for block in content.blocks if block.text == "Python")
    assert python.section == "summary" and python.table_id == 1
    assert len(content.blocks) < len(extraction.lines)
    assert content.contact.name == "Mira Solberg"


def test_accepting_all_edits_in_any_order_gives_the_same_cv() -> None:
    _extraction, content, drafts = prepared("two_column_header_table.pdf")
    results = set()
    for order in itertools.permutations(drafts.values()):
        applied = apply_ops(content, [op for draft in order for op in draft.ops])
        results.add(applied.model_dump_json())
    assert len(results) == 1

    final = apply_ops(content, [op for draft in drafts.values() for op in draft.ops])
    texts = [block.text for block in final.blocks]
    assert texts[:3] == [
        "Mira Solberg",
        "mira.solberg@example.com | +49 30 5550142 | Berlin, Germany | "
        "linkedin.com/in/mira-solberg-example",
        "Skills",
    ]
    assert "Python: Advanced" in texts and "Python" not in texts
    assert "Work Experience" in texts and "Where I've Worked" not in texts
    kinds = [(section.kind, section.heading) for section in final.sections]
    assert kinds == [
        ("contact", None), ("skills", "Skills"), ("languages", "Languages"), ("skills", "Tools"),
        ("summary", "Profile"), ("experience", "Work Experience"), ("education", "Education"),
    ]  # fmt: skip
    # Now every experience line is filed under the experience heading.
    job = next(block for block in final.blocks if block.text == "Senior Data Engineer")
    assert job.section == "experience"
    assert [block.text for block in content.blocks][0].startswith("mira.solberg")  # untouched


def test_each_edit_stands_on_its_own() -> None:
    _extraction, content, drafts = prepared("two_column_header_table.pdf")

    only_heading = apply_ops(content, drafts["heading:b23"].ops)
    changed = [
        (old.text, new.text)
        for old, new in zip(content.blocks, only_heading.blocks, strict=True)
        if old.text != new.text
    ]
    assert changed == [("Where I've Worked", "Work Experience")]

    only_contact = apply_ops(content, drafts["contact_to_body"].ops)
    assert [block.id for block in only_contact.blocks][:2] == ["b4", "contact-body"]
    assert not [b for b in only_contact.blocks if b.region in ("header", "footer")]


def test_edits_naming_missing_blocks_are_skipped_not_fatal() -> None:
    _extraction, content, _drafts = prepared("clean_single_column.docx")
    ops = [
        Op(op="set_text", block_id="gone", text="x"),
        Op(op="replace", remove=["gone"], insert=[NewBlock(id="new1", text="Added line")]),
        Op(
            op="append",
            section="projects",
            heading="Projects",
            insert=[NewBlock(id="p1", text="A")],
        ),
    ]
    result = apply_ops(content, ops)
    texts = [block.text for block in result.blocks]
    assert texts[-3:] == ["Added line", "Projects", "A"]
    assert result.sections[-1].kind == "projects"


def _docx(lines: list[str]) -> bytes:
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_wording_edits_for_titles_spaced_headings_and_ligatures() -> None:
    data = _docx(
        [
            "Ada Example",
            "ada@example.com | +49 30 5550100",
            "E X P E R I E N C E",
            "Sr. Account Exec",
            "Example GmbH | 2019 - 2023",
            "- Proﬁcient in oﬃce tools.",
            "Education",
            "B.A. History, Example University | 2015 - 2018",
            "Skills",
            "Negotiation, CRM",
        ]
    )
    _extraction, content, drafts = prepared("x.docx", data)

    assert drafts["heading:b3"].proposed_text == "Work Experience"
    title = drafts["title:b4"]
    assert (title.original_text, title.proposed_text) == (
        "Sr. Account Exec",
        "Senior Account Executive",
    )
    assert title.grounding.status == "grounded" and title.rubric_id == "job_titles"
    ligatures = drafts["ligatures"]
    assert ligatures.proposed_text == "- Proficient in office tools."
    final = apply_ops(content, [op for draft in drafts.values() for op in draft.ops])
    assert [block.text for block in final.blocks][2:6] == [
        "Work Experience",
        "Senior Account Executive",
        "Example GmbH | 2019 - 2023",
        "- Proficient in office tools.",
    ]


def test_free_wording_is_checked_before_it_becomes_an_edit() -> None:
    _extraction, content, _drafts = prepared("clean_single_column.docx")
    bullet = next(block for block in content.blocks if "42%" in block.text)
    approved = [content.text()]

    invented = suggest.wording_draft(
        content, bullet.id, "- Cut nightly pipeline runtime by 70% with Snowflake.", approved
    )
    assert invented.grounding.status == "rejected"
    assert invented.grounding.unsupported == ["70", "Snowflake"]

    honest = suggest.wording_draft(
        content, bullet.id, "- Cut nightly pipeline runtime by 42% for 180 Airflow jobs.", approved
    )
    assert honest.grounding.status == "grounded" and honest.source == "user"
    assert honest.original_text == bullet.text and honest.category == "tailoring"
    assert suggest.wording_draft(content, "nope", "text", approved) is None


# ---------------------------------------------------------------- tailoring


def test_job_terms_come_from_a_fixed_list_in_order_of_appearance() -> None:
    posting = (
        "Senior Android Engineer (m/w/d), Berlin or remote in Germany. You build our app with "
        "Kotlin and Jetpack Compose, write REST clients, use Git and CI/CD. Nice to have: "
        "React Native. We are a team that goes the extra mile and is going places."
    )
    assert job_terms(posting) == [
        "Android", "Kotlin", "Jetpack Compose", "REST", "Git", "CI/CD", "React Native",
    ]  # fmt: skip
    assert job_terms("We love Java and JavaScript; Apache Airflow required.") == [
        "Java", "JavaScript", "Apache Airflow",
    ]  # fmt: skip
    assert job_terms("JavaScript only, no rest for the wicked, let's go.") == ["JavaScript"]
    assert job_terms("") == []


def test_terms_are_sorted_into_cv_confirmed_and_absent() -> None:
    split = split_terms(
        ["Python", "Kafka", "Kotlin", "Terraform"], CV, ["Has experience with Terraform."]
    )
    assert split == {"in_cv": ["Python", "Kafka"], "confirmed": ["Terraform"], "absent": ["Kotlin"]}


def test_a_confirmed_skill_is_appended_to_the_skills_section_as_its_own_edit() -> None:
    _extraction, content, _drafts = prepared("clean_single_column.docx")
    approved = [content.text(), "Has experience with Kotlin."]

    draft = suggest.skill_draft(content, "Kotlin", "Senior Android Engineer", "en", approved)

    assert draft.category == "tailoring" and draft.source == "user_confirmed"
    assert draft.grounding.status == "grounded" and draft.rubric_id == "job_keywords"
    assert draft.original_text == "Python, SQL, Apache Airflow, Kafka, dbt, Terraform"
    assert draft.proposed_text.splitlines()[-1] == "Kotlin"
    after = apply_ops(content, draft.ops)
    texts = [block.text for block in after.blocks]
    assert texts[texts.index("Kotlin") + 1] == "Languages"  # at the end of the skills section
    # Without the confirmation the same edit fails the fact check.
    unconfirmed = suggest.skill_draft(
        content, "Kotlin", "Senior Android Engineer", "en", approved[:1]
    )
    assert unconfirmed.grounding.status == "rejected"
