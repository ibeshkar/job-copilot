# What: the short rubric behind the ATS CV review: what each check measures, why it
#       matters, how to fix it, and the vendor documentation it is based on.
# Why: advice about "beating the ATS" is mostly folklore. Every check here points to a
#      statement published by an ATS or parser vendor, with the date the page was read, so
#      a user (or reviewer) can verify it. The review reports measurements, never a score.
# Used by: app/ats/checks.py (findings carry a rubric id), app/api/routers/ats.py
#          (GET /ats/rubric and every review response), docs/ATS.md (same table).
#
# Updating: re-open each source, compare the statement, change `accessed` (and the text if
# the vendor changed it). Add a source only after reading the page itself; pages that could
# not be opened are listed in docs/ATS.md and are not cited.
#
# Verification record: all five pages were opened on 2026-12-01 and every statement below was
# compared with the page text (docs/ATS.md lists the sentence each statement paraphrases).
# The statements are paraphrases, not quotations.

from pydantic import BaseModel, Field

from app.ats.schema import CheckKind

ACCESSED = "2026-12-01"

DISCLAIMER = (
    "These are measurements of this file, not a prediction. Applicant tracking systems use "
    "different parsers and none of them publishes its exact rules, so there is no universal "
    "'ATS score', and a clean result does not guarantee an interview."
)


class AtsRubricSource(BaseModel):
    """A vendor page that was opened and read on `accessed`."""

    id: str
    vendor: str
    title: str
    url: str
    accessed: str  # ISO date the page was read
    page_updated: str | None = None  # the "last updated" date the page shows, if any
    note: str = ""


class AtsRubricSourceRef(BaseModel):
    """One statement a check relies on (paraphrased, not a verbatim quote)."""

    source_id: str
    vendor: str
    title: str
    url: str
    accessed: str
    statement: str


class AtsRubricCheck(BaseModel):
    id: str
    kind: CheckKind
    title: str
    measures: str  # what is measured in the uploaded file
    impact: str  # why it matters
    fix: str
    sources: list[AtsRubricSourceRef] = Field(default_factory=list)
    note: str = ""


SOURCES: dict[str, AtsRubricSource] = {
    source.id: source
    for source in (
        AtsRubricSource(
            id="greenhouse",
            vendor="Greenhouse",
            title="Unsuccessful resume parse",
            url="https://support.greenhouse.io/hc/en-us/articles/200989175-Unsuccessful-resume-parse",
            accessed=ACCESSED,
            page_updated="2026-11-30",
            note="Help-centre article for recruiters; lists causes of a failed or partial parse.",
        ),
        AtsRubricSource(
            id="smartrecruiters",
            vendor="SmartRecruiters",
            title="What is Resume Parsing and Why You Should be Using it (glossary)",
            url="https://prod-syd.smartrecruiters.com/resources/glossary/resume-parsing",
            accessed=ACCESSED,
            note="Vendor glossary page with formatting tips for applicants; no page date "
            "shown. Read on the prod-syd host; the www host refused automated requests (403).",
        ),
        AtsRubricSource(
            id="recruitee",
            vendor="Tellent Recruitee",
            title="Fix a CV that wasn't parsed correctly",
            url="https://support.recruitee.com/en/articles/4752121-why-was-my-candidate-s-cv-not-parsed-correctly",
            accessed=ACCESSED,
            note="Help-centre article; the page shows only 'updated over a week ago'.",
        ),
        AtsRubricSource(
            id="workday",
            vendor="Workday",
            title="Concept: Resume Parsing (administrator guide)",
            url="https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/candidates/set-up-prospects-and-candidates/hdc1552497830785.html",
            accessed=ACCESSED,
            page_updated="2023-06-23",
            note="Administrator documentation for recruiting teams, not advice for applicants.",
        ),
        AtsRubricSource(
            id="textkernel",
            vendor="Textkernel",
            title="Improving Information Extraction from Column Resumes",
            url="https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes",
            accessed=ACCESSED,
            note="Engineering article by a vendor of resume-parsing software; no page date "
            "shown. The same page gives the share of column CVs once as 'at least 15%' and "
            "once as 'about 10-15%'.",
        ),
    )
}


def _ref(source_id: str, statement: str) -> AtsRubricSourceRef:
    source = SOURCES[source_id]
    return AtsRubricSourceRef(
        source_id=source.id,
        vendor=source.vendor,
        title=source.title,
        url=source.url,
        accessed=source.accessed,
        statement=statement,
    )


RUBRIC: list[AtsRubricCheck] = [
    AtsRubricCheck(
        id="file_type",
        kind="parseability",
        title="File type and size",
        measures="The file type (from its first bytes), its size, and whether it is "
        "password-protected.",
        impact="A parser that cannot open the file fills in nothing; some systems stop "
        "parsing above a size limit.",
        fix="Upload a .docx or a PDF exported from a word processor, without a password, "
        "well under 2.5 MB.",
        sources=[
            _ref("greenhouse", "Resumes larger than 2.5 MB cannot be parsed."),
            _ref(
                "smartrecruiters",
                "Recommends .docx for the best parsing compatibility, or a PDF exported "
                "from a word processor.",
            ),
            _ref(
                "recruitee",
                "Lists a file that is not a Word, PDF, OpenDocument or Rich Text file, and "
                "a protected file, among the causes of a CV that was not parsed correctly.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="image_only",
        kind="parseability",
        title="Scanned or image-only content",
        measures="Characters in the file's text layer per page, and the share of each page "
        "covered by pictures.",
        impact="A page that is a picture of text has no text to parse: name, contact "
        "details and experience stay empty.",
        fix="Export the CV from Word or Google Docs as a PDF (not 'print to image', not a "
        "scan), or upload the .docx itself.",
        sources=[
            _ref(
                "greenhouse",
                "Lists resumes uploaded as an image rather than a document, and graphics, "
                "photos or word art, among the formatting causes of a failed parse.",
            ),
            _ref("smartrecruiters", "Advises against a PDF that was scanned as an image."),
            _ref("recruitee", "A scanned document that is not searchable cannot be read reliably."),
            _ref(
                "workday",
                "Recommends resumes without images or image-based styles for best results.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="reading_order",
        kind="parseability",
        title="Reading order",
        measures="The order of lines in the file's stored text compared with the order on "
        "the page: how often adjacent lines come from different columns, and how many "
        "lines end up under a different section heading.",
        impact="When text from two places is mixed, a parser files jobs, skills and dates "
        "under the wrong heading or drops them.",
        fix="Use one column. Accept the reading-order edit: the export writes every line "
        "once, top to bottom.",
        sources=[
            _ref(
                "textkernel",
                "A basic top-down, left-to-right rendering of a column layout mixes "
                "information from different sections, after which finding the right "
                "information becomes very hard. The vendor estimates that at least 15% of "
                "CVs use a column layout.",
            ),
            _ref(
                "workday",
                "Parsing results can vary with the resume's format and the order of words.",
            ),
        ],
        note="Parsers that detect columns may read a file correctly that a stored-order "
        "reader scrambles; the review measures the stored order and says so.",
    ),
    AtsRubricCheck(
        id="columns",
        kind="parseability",
        title="Multi-column layout",
        measures="Text columns per page (empty vertical strips between blocks of text), "
        "Word section column settings, and tables used to place sections side by side.",
        impact="Columned layouts are a documented cause of partial parses, even when a "
        "given parser copes.",
        fix="Use a single column. The export is always single-column.",
        sources=[
            _ref("greenhouse", "Lists columned layouts among the formatting causes."),
            _ref("smartrecruiters", "Advises applicants to avoid tables and columns."),
            _ref(
                "recruitee",
                "Highly visual CVs such as designed templates with columns or graphics are "
                "often hard to parse.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="tables",
        kind="parseability",
        title="Tables",
        measures="Tables found (ruled tables in a PDF, `w:tbl` in a Word file), their rows "
        "and columns, and how many lines of text sit inside them.",
        impact="Cell text is returned cell by cell, so pairs such as skill and level, or "
        "date and job, lose their connection; some readers skip tables entirely.",
        fix="Write the table's content as plain lines. Accept the table edit to do this.",
        sources=[
            _ref(
                "greenhouse",
                "Lists complex resumes with tables, headers and footers among the "
                "formatting causes.",
            ),
            _ref("smartrecruiters", "Advises applicants to avoid tables and columns."),
        ],
    ),
    AtsRubricCheck(
        id="header_footer_contact",
        kind="parseability",
        title="Contact details in a header or footer",
        measures="Where each e-mail address, phone number and link was found: body, page "
        "header/footer (Word), or the top/bottom margin band of a page (PDF).",
        impact="If the only copy of your e-mail address or phone number is in a header or "
        "footer, the candidate record may be created without it.",
        fix="Put name, e-mail, phone and links in the first lines of the body. Accept the "
        "contact edit to move them.",
        sources=[
            _ref(
                "greenhouse",
                "Lists name and contact information placed in a header, footer or text box "
                "among the formatting causes.",
            ),
            _ref("smartrecruiters", "Advises applicants to avoid headers and footers."),
            _ref(
                "recruitee",
                "Parsing is unreliable when the e-mail address is only in the header or "
                "footer of the document.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="section_headings",
        kind="parseability",
        title="Section headings",
        measures="Which headings match common English or German section names (contact, "
        "work experience, education, skills), which are creative wordings, and which core "
        "sections have no heading at all.",
        impact="Parsers use headings to decide what a block of text is. Without a "
        "recognisable heading, jobs or degrees may not be filed as such.",
        fix="Use plain headings such as 'Work Experience', 'Education', 'Skills' "
        "(German: 'Berufserfahrung', 'Ausbildung', 'Kenntnisse').",
        sources=[
            _ref(
                "greenhouse",
                "Lists resumes without clear sections, or with formats that differ from "
                "section to section, among the causes.",
            ),
            _ref(
                "smartrecruiters",
                "Advises basic names for sections, such as 'education' and 'work experience'.",
            ),
        ],
        note="The German heading list is this project's own; the vendor pages give "
        "English examples.",
    ),
    AtsRubricCheck(
        id="text_boxes",
        kind="parseability",
        title="Text boxes",
        measures="Text boxes in a Word file (`w:txbxContent`) and the lines inside them. "
        "A PDF does not record text boxes, so this is checked for .docx only.",
        impact="Text-box content is stored outside the normal paragraph flow; readers may "
        "skip it, repeat it or place it far from where it appears.",
        fix="Type the text as normal paragraphs. The export does this.",
        sources=[
            _ref(
                "greenhouse",
                "Lists name and contact information placed in a header, footer or text box "
                "among the formatting causes.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="graphics",
        kind="parseability",
        title="Pictures and graphics",
        measures="Pictures per page and the share of the page they cover.",
        impact="Text inside a picture (a logo, a skills chart, an icon with a label) is not read.",
        fix="Keep facts as text. Pictures are not carried into the export.",
        sources=[
            _ref("greenhouse", "Lists graphics, photos or word art among the formatting causes."),
            _ref(
                "workday",
                "Recommends resumes without images or image-based styles for best results.",
            ),
            _ref("recruitee", "Names graphics and text inside images as hard to parse."),
        ],
    ),
    AtsRubricCheck(
        id="fonts_encoding",
        kind="parseability",
        title="Fonts, letter-spacing and unreadable characters",
        measures="Characters that extract as placeholders ('(cid:12)', U+FFFD), ligature "
        "glyphs such as 'ﬁ', lines typed with a space between every letter, text smaller "
        "than 6 pt, and PDF fonts without a Unicode map.",
        impact="Words that extract as different characters cannot be matched: "
        "'proﬁcient' is not 'proficient', 'S K I L L S' is not 'Skills'.",
        fix="Use one standard font and normal letter-spacing. The export uses an embedded "
        "standard font; accept the text edits to normalise the characters.",
        sources=[
            _ref(
                "greenhouse",
                "Lists a resume with spaces between the letters among the formatting causes.",
            ),
            _ref("smartrecruiters", "Advises one standard font throughout the document."),
            _ref(
                "recruitee",
                "Names an unusual font, and text that cannot be selected, among the causes.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="job_titles",
        kind="parseability",
        title="Abbreviated job titles",
        measures="Abbreviations such as 'Sr.' or 'Mgr' in the title lines of the work "
        "experience section.",
        impact="An abbreviated title may not be recognised as a job title.",
        fix="Spell the title out. Accept the wording edit; it changes nothing else.",
        sources=[
            _ref(
                "greenhouse",
                "Lists incomplete job titles (its example: 'Sr. Account Exec') among the causes.",
            ),
            _ref(
                "smartrecruiters",
                "Advises only common abbreviations (its examples: CEO, MBA) and common "
                "rather than fanciful job titles.",
            ),
        ],
    ),
    AtsRubricCheck(
        id="job_keywords",
        kind="tailoring",
        title="Skills named in a specific job posting (optional)",
        measures="Skill terms found in the posting you selected that do not appear in your "
        "CV or in facts you confirmed earlier.",
        impact="Recruiters search and filter by skills. This is about one job, not about "
        "whether the file can be parsed.",
        fix="Answer the question for each skill. A skill is added only after you confirm "
        "you have that experience, and only as an edit you can still reject.",
        sources=[],
        note="No vendor source: this check compares two documents you supplied. It never "
        "adds a skill on its own.",
    ),
    AtsRubricCheck(
        id="wording",
        kind="tailoring",
        title="Your own wording (optional)",
        measures="For a line you reword: every figure, date, name-like word and known skill "
        "term in the new text, compared with your CV and the facts you confirmed.",
        impact="Clearer wording helps a human reader. It does not change whether the file "
        "can be parsed.",
        fix="A rewording is stored only if it adds no figure, date, name or skill that your "
        "approved facts do not contain; ordinary new words are shown for you to judge.",
        sources=[],
        note="No vendor source: this is the app's own fact-preservation rule.",
    ),
]

RUBRIC_BY_ID: dict[str, AtsRubricCheck] = {check.id: check for check in RUBRIC}
