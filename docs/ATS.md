# ATS CV review

What it does: reads an uploaded CV (PDF or DOCX) the way a simple parser does, shows what
survived, flags measured problems against a short source-backed rubric, offers edits the user
accepts or rejects one by one, exports the approved revision as a single-column DOCX and a
text-based PDF, then reads both exports back and reports the same measurements again.

What it does not do: it gives **no "ATS score"** and no promise of an interview. Applicant
tracking systems use different parsers and none publishes its exact rules. Every statement in a
review is a measurement of the uploaded file, with the uncertainty of that measurement written
next to it.

Code: `app/ats/` (see the layout in `app/ats/__init__.py`), API in `app/api/routers/ats.py`,
synthetic CVs in `data/fixtures/ats/`, tests in `tests/test_ats_*.py`. The feature calls no
model and no network service.

## 1. Offline acceptance demo

No account, no key, no network. All people and employers in the sample CVs are invented.

```bash
# A. Command line: the concrete issue before, the measured result after (nothing is stored)
uv run python -m app.ats.demo
uv run python -m app.ats.demo data/fixtures/ats/two_column_header_table.docx --out /tmp/cv-export
uv run python -m app.ats.demo data/fixtures/ats/scanned_image_only.pdf
uv run python -m app.ats.demo data/fixtures/ats/clean_single_column.pdf

# B. The acceptance tests (clean CV, two-column CV, scanned PDF, export round trip,
#    accept/reject with the original retained, isolation, upload validation)
uv run pytest tests/test_ats_extract.py tests/test_ats_suggestions.py \
              tests/test_ats_export.py tests/test_ats_api.py -q
uv run pytest "tests/test_ats_api.py::test_acceptance_demo_two_column_cv_from_issue_to_measured_result" -q

# C. Through the real API (temporary data folder; port 8000 may be taken, so 8011)
export RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false COOKIE_SECURE=false
uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8011 &
B=http://127.0.0.1:8011/api/v1; H='X-Requested-With: jobcopilot'
curl -s -c /tmp/jc.txt -H "$H" -H 'Content-Type: application/json' \
     -d '{"email":"demo@example.com","password":"correct horse battery"}' $B/auth/register
curl -s -b /tmp/jc.txt -H "$H" -F "file=@data/fixtures/ats/two_column_header_table.pdf" $B/ats/documents
for id in 1 2 3 4; do curl -s -b /tmp/jc.txt -H "$H" -X POST $B/ats/suggestions/$id/accept >/dev/null; done
curl -s -b /tmp/jc.txt -H "$H" -X POST $B/ats/revisions/5/approve >/dev/null
curl -s -b /tmp/jc.txt -H "$H" -X POST $B/ats/revisions/5/exports      # the verification report
curl -s -b /tmp/jc.txt -OJ $B/ats/revisions/5/exports/pdf               # Mira_Solberg_CV.pdf
```

Measured on `two_column_header_table.pdf` (the numbers the tests assert):

| Measurement | Upload | Exported DOCX | Exported PDF |
|---|---|---|---|
| Adjacent lines that come from different columns | 11 of 40 pairs (1 needed) | 0 | 0 |
| Lines read under a different section heading than on the page | 20 | 0 | 0 |
| Text columns | 2 | 1 | 1 |
| Tables / lines inside tables | 1 / 14 | 0 / 0 | 0 / 0 |
| Contact details found only in the page margin | 3 of 3 | 0 | 0 |
| Unusual section headings | 1 | 0 | 0 |
| Findings that block parsing | 1 | 0 | 0 |
| Export paragraphs found in order | | 33 of 33 | 33 of 33 |
| Approved facts found | | 36 of 36 | 36 of 36 |

The Word version of the same CV measures 7 column jumps of 34 pairs, 18 misfiled lines, 2 lines
in a text box and 39 lines outside the normal paragraphs before; all 0 after.

## 2. What is read and how

"Simple parser" means the text in the order the file stores it: pypdf `extract_text()` for a
PDF, the paragraphs of `word/document.xml` in document order for a Word file. That reading is
shown as "what survived parsing". A second reading adds layout: pdfplumber word positions for
PDFs, the XML structure for Word files.

| Looked for | PDF | DOCX |
|---|---|---|
| Columns | empty vertical strip between blocks of text (both sides ≥ 4 rows and ≥ 12% of the text) | a table with section headings in more than one column or a nested table; `w:cols` |
| Tables | ruled tables (pdfplumber) | `w:tbl` |
| Header / footer | text in the top or bottom 7.2% of the page, separated from the body by ≥ 12 pt | `word/header*.xml`, `word/footer*.xml` |
| Text boxes | not recorded in a PDF, not checked | `w:txbxContent` |
| Pictures | image objects and the share of the page they cover | `a:blip`, `v:imagedata` |
| Characters | `(cid:n)`, U+FFFD, private-use characters, ligature glyphs, letter-spaced lines, text under 6 pt, fonts without a Unicode map | the same except font maps |
| Sections | headings from English and German lists (`app/ats/sections.py`), contact details by pattern | the same |

A file whose text layer holds fewer than 100 characters gets `status: "insufficient_text"`, one
finding, and instructions for providing a text-based file. There is no OCR.

Limits: at most 5 MB, 30 pages; a `.docx` may unpack to at most 60 MB in at most 2,000 parts.

## 3. The rubric and its sources

Each check names what is measured, why it matters, the fix, and the vendor statements it relies
on. The same data is returned by `GET /api/v1/ats/rubric` and inside every review
(`app/ats/rubric.py`). Statements are paraphrased in the code; the sentence each one is based
on is listed below.

### Sources

The rubric records **2026-12-01** as the date its pages were read. On that day every statement
was checked again, one by one, against the text of the five pages. That check used an automated
page fetch whose report quoted the sentences below; it is a reading of the pages' text, not of
their layout or of anything behind a sign-in.

| Id | Vendor and page | Page's own date | Accessed |
|---|---|---|---|
| `greenhouse` | Greenhouse Support, "Unsuccessful resume parse": https://support.greenhouse.io/hc/en-us/articles/200989175-Unsuccessful-resume-parse | last updated 2026-11-30 | 2026-12-01 |
| `smartrecruiters` | SmartRecruiters glossary, "What is Resume Parsing and Why You Should be Using it": https://prod-syd.smartrecruiters.com/resources/glossary/resume-parsing | none shown | 2026-12-01 |
| `recruitee` | Tellent Recruitee Help Center, "Fix a CV that wasn't parsed correctly": https://support.recruitee.com/en/articles/4752121-why-was-my-candidate-s-cv-not-parsed-correctly | "updated over a week ago" (no date) | 2026-12-01 |
| `workday` | Workday administrator guide, "Concept: Resume Parsing": https://doc.workday.com/admin-guide/en-us/human-capital-management/recruiting/candidates/set-up-prospects-and-candidates/hdc1552497830785.html | last updated 2023-06-23 | 2026-12-01 |
| `textkernel` | Textkernel, "Improving Information Extraction from Column Resumes": https://textkernel.com/learn-support/blog/improving-extraction-from-column-resumes | none shown | 2026-12-01 |

Not opened, not cited: `https://www.smartrecruiters.com/resources/glossary/resume-parsing/`
answered HTTP 403 to the automated fetch, so the `prod-syd` host that did load is the one cited;
whether it is the page's canonical address was not established. No Lever, Ashby, iCIMS or
Personio page is cited.

Caveats about the sources themselves: the Greenhouse and Recruitee articles are written for
recruiters about their own parser; the Workday page is administrator documentation; the
Textkernel page is an engineering article by a parser vendor and gives the share of column CVs
once as "at least 15%" and once as "about 10-15%"; the SmartRecruiters page is applicant advice
in a marketing glossary. None of them is a specification.

### Checks

| Check (`id`) | Kind | Measured in the file | Statements relied on |
|---|---|---|---|
| File type and size (`file_type`) | parseability | type from the first bytes, size, password | Greenhouse: "can't parse resumes larger than 2.5MB". SmartRecruiters: submit ".docx … for maximum parsing compatibility", or export a PDF from the word processor. Recruitee: causes include "The file isn't a Word, PDF, OpenDocument, or Rich Text file" and "The file is protected" |
| Scanned or image-only content (`image_only`) | parseability | characters in the text layer per page, picture coverage | Greenhouse: resumes "uploaded as an image, rather than a document". SmartRecruiters: "Do not scan the pdf as an image". Recruitee: "a scanned document that isn't searchable". Workday: "use resumes that don't have images or image-based styles" |
| Reading order (`reading_order`) | parseability | adjacent lines from different columns in the stored order vs. reading each column once; lines filed under a different heading | Textkernel: a simple rendering of a column layout gives text "where the information from different sections of the CV is mixed together"; "at least 15% of CV documents use a column layout". Workday: results "can vary based on resume format and order of words" |
| Multi-column layout (`columns`) | parseability | columns per page, layout tables, `w:cols` | Greenhouse: "Resumes that have a columned layout". SmartRecruiters: "Avoid tables and columns". Recruitee: "designed templates with columns, graphics, or text inside images, are often hard for the parser to read" |
| Tables (`tables`) | parseability | tables, rows, columns, lines inside | Greenhouse: "Complex resumes with tables, headers, and footers". SmartRecruiters: "Avoid tables and columns" |
| Contact details in a header or footer (`header_footer_contact`) | parseability | where each e-mail address, phone number and link was found | Greenhouse: "name and contact information in the header, footer, or text box". SmartRecruiters: "Avoid headers and footers". Recruitee: "The email address is only in the header or footer of the document" |
| Section headings (`section_headings`) | parseability | standard, creative and missing headings | Greenhouse: "Resumes without clear sections and differing formats throughout each section". SmartRecruiters: "Use basic names for resume sections such as 'education' and 'work experience'" |
| Text boxes (`text_boxes`) | parseability | `w:txbxContent` and the lines inside (DOCX only) | Greenhouse: "name and contact information in the header, footer, or text box" |
| Pictures and graphics (`graphics`) | parseability | pictures and page coverage | Greenhouse: "graphics, photos, or word art". Workday and Recruitee as above |
| Fonts, letter-spacing, unreadable characters (`fonts_encoding`) | parseability | placeholder characters, ligatures, letter-spaced lines, tiny text, fonts without a Unicode map | Greenhouse: "A resume with spaces between the letters". SmartRecruiters: "Use one standard font throughout the entire document". Recruitee: "an unusual font instead of a standard one"; "You can't select the text in the file" |
| Abbreviated job titles (`job_titles`) | parseability | abbreviations such as "Sr." in title lines | Greenhouse: "incomplete job titles. For example, Sr. Account Exec instead of Senior Account Executive". SmartRecruiters: "Only use common abbreviations such as CEO or MBA" |
| Skills named in a job posting (`job_keywords`) | tailoring | listed skill terms in a posting the user saved that are absent from the CV | no vendor source: a comparison of two documents the user supplied |
| Your own wording (`wording`) | tailoring | figures, dates, name-like words and skill terms in a reworded line vs. the approved facts | no vendor source: the app's own fact-preservation rule |

Not backed by a vendor page, and labelled so in the product: the German heading list, the
7.2% margin band, the 6 pt threshold for small text, the ligature and Unicode-map checks (the
vendors speak of unusual fonts and unselectable text, not of these mechanisms), and the
thresholds that turn a count into a severity (three or more extra column jumps = "blocks
parsing"). These are this project's engineering choices.

Updating the rubric: open each page again, compare the statement, change `ACCESSED` (and the
statement if the vendor changed it) in `app/ats/rubric.py` and the tables above.

## 4. Findings

A finding carries: `rubric_id`, `kind` (parseability or tailoring), `severity`
(`blocks_parsing`, `may_lose_information`, `cosmetic`), `location` (page, first and last line
index in the parser's order, region, section), a short `excerpt`, the `evidence` sentence with
the counts, the same counts as `measured`, `impact`, `fix`, `fix_kind` (`suggestion`: an edit
to accept; `export`: the single-column export removes it; `manual`: only a new file fixes it),
`confidence` and `uncertainty`.

Confidence is `high` where the file's structure says so (a Word header, a `w:tbl`), `medium`
or `low` where it is inferred from positions (PDF columns, PDF "header" bands).

**Place on the page (PDF only).** When the review runs, `app/ats/boxes.py` looks for the
excerpt in the uploaded PDF with pdfplumber's character positions and stores `page` and `boxes`
with the finding: one `[x0, y0, x1, y1]` rectangle per line of matched text, in PDF points
from the page's top-left corner (pdfplumber's `x0, top, x1, bottom`). The excerpt is split at
its " / " joins; every part must be found as whole words on the same page (runs of spaces may
differ; a part cut with "…" matches as a prefix), the finding's own page first. When any part
is missing, `page` is null and `boxes` is empty: CV Studio then marks nothing rather than an
approximate place. Word files, findings without an excerpt (for example "2 text columns") and
reviews stored before this field existed have no boxes. Tests: `tests/test_ats_boxes.py`.

**Not a check: inconsistent date formats.** The CV Studio mockup shows an "Inconsistent date
format" issue. No vendor page we could open on 14 Dec 2026 says that differing date formats
make a parse fail: Greenhouse, Recruitee, Workday and the Textkernel column article say
nothing about dates; SmartRecruiters' glossary only notes that people write the month or the
day first; Textkernel's developer documentation lists missing job dates and dates written
vertically as resume-quality notes and says those notes are not parser failures; Affinda's
documentation only says dates are extracted. So there is no such check (docs/design/PROGRESS.md
lists it as a deliberate difference).

## 5. Edits, grounding and tailoring

The uploaded CV becomes the **original revision**: ordered blocks in the parser's order (header
and footer text included, wrapped PDF lines joined). It is written once and never changed.

Built-in edits are deterministic and only move or tidy the CV's own text: read the columns one
after the other; move contact details into the body; write a table as lines; rename a creative
or letter-spaced heading to the standard name; replace ligature characters; spell out a title
abbreviation. Each is stored with original and proposed text and is accepted or rejected on its
own. The current revision is always "original + accepted edits", replayed in a fixed order, so
the result does not depend on the order of the clicks. Every change of content is a new
revision with a parent; an approval belongs to exactly one revision.

**Fact check** (`app/ats/grounding.py`), applied to every edit before it is stored, whoever
wrote it. Approved facts = the CV's own text + the user's confirmed facts (memory store). A
proposal is

- `rejected` if it contains a figure, a date as written, a word with a digit, a name-like word
  (any capital that is not just the start of a sentence) or a term from the skill list that the
  approved facts do not contain. Rejected proposals are not stored; the API answers 422 and
  lists the items;
- `flagged` if it only adds ordinary words, which are listed for the user to judge;
- `grounded` otherwise.

What the check cannot do: judge meaning. Recombining the CV's own words ("led" and "team" from
different lines) passes. It guarantees that no new figure, date, name or skill appears, not
that a sentence is true. That is why the user approves the revision.

No model writes edits. The brief allowed optional model-written rewordings; they are not
shipped (section 8).

**Tailoring to a job** is separate from parseability and optional. For a job on the user's
board the posting text is searched for a fixed list of skill terms (`app/ats/tailoring.py`).
Terms in the CV are listed; terms only in earlier confirmed facts become pending edits; terms
found nowhere become **questions** ("Do you have experience with Kotlin?"). "Yes" stores a
confirmed fact and creates a pending edit that the user can still reject; "no" adds nothing and
withdraws an earlier yes. The posting is untrusted text: it is only searched, never fetched,
executed or sent anywhere.

## 6. Export and verification

`POST /ats/revisions/{id}/exports` works only for an approved revision (otherwise 409
`revision_not_approved`). It writes both files from the same list of paragraphs: A4, 2.5 cm
margins, Liberation Sans embedded in the PDF and Arial named in the Word file, real text, plain
"- " list markers, no tables, columns, text boxes, pictures or header/footer content. The same
revision always gives the same bytes.

Each file is then read back with the extraction code of section 2 and the report states:

- reading order: how many of the export's paragraphs are found one after the other in the
  re-read text, the first one that is not, and how many characters the file holds beyond them;
- approved facts: contact details, every date and figure, each title/employer line of the
  experience and education sections, each item of the skills section, found or missing;
- findings on the exported file, and how many block parsing, before and after;
- the measurements of section 1, before and after;
- `passed`: order kept, nothing extra, no fact missing, nothing blocks parsing.

`not_applied` lists parseability edits the user did not accept: the export keeps the user's
decisions (for example a creative heading that was not renamed stays, and is reported).

The download endpoint serves exactly the stored bytes whose SHA-256 is in the report.

Limit of this verification: the export is re-read by the same two libraries that read the
upload. It shows that a stored-order reader gets the lines in order with all facts; it is not a
test against Greenhouse, Workday or any other real system.

## 7. API and storage

All under `/api/v1/ats`, signed-in user only, `X-Requested-With: jobcopilot` on changing
requests, errors in the common shape. Another user's ids answer 404. Everything answers
directly: a review takes about 50 ms and an export with both verifications about 60 ms on the
fixtures, so no background run is used.

| Method and path | Operation | Request | Response |
|---|---|---|---|
| GET `/rubric` | `get_rubric` | | `AtsRubricOut` |
| GET `/fixtures` | `list_sample_cvs` | | `list[CvFixtureOut]` |
| POST `/fixtures/review` | `review_sample_cv` | `CvFixtureRequest` | 201 `CvReviewOut` (`data_origin: "fixture"`) |
| POST `/documents` | `upload_cv` | multipart `file` | 201 `CvReviewOut` |
| GET `/documents` | `list_cv_documents` | | `list[CvDocumentOut]` |
| GET `/documents/{document_id}` | `get_cv_review` | | `CvReviewOut` |
| GET `/documents/{document_id}/file` | `get_cv_original_pdf` | | the uploaded PDF, `inline` (404 for a Word file) |
| DELETE `/documents/{document_id}` | `delete_cv_document` | | 204 |
| GET `/documents/{document_id}/revisions` | `list_cv_revisions` | | `list[CvRevisionSummaryOut]` |
| GET `/documents/{document_id}/suggestions` | `list_cv_suggestions` | | `list[CvSuggestionOut]` |
| POST `/documents/{document_id}/suggestions` | `propose_cv_wording` | `CvWordingRequest` | 201 `CvSuggestionOut` |
| POST `/suggestions/{suggestion_id}/accept` | `accept_cv_suggestion` | | `CvDecisionOut` |
| POST `/suggestions/{suggestion_id}/reject` | `reject_cv_suggestion` | | `CvDecisionOut` |
| POST `/documents/{document_id}/tailoring` | `tailor_cv_to_job` | `CvTailoringRequest` | `CvTailoringOut` |
| POST `/tailoring-questions/{question_id}/answer` | `answer_tailoring_question` | `CvTailoringAnswerRequest` | `CvTailoringAnswerOut` |
| GET `/revisions/{revision_id}` | `get_cv_revision` | | `CvRevisionOut` |
| POST `/revisions/{revision_id}/approve` | `approve_cv_revision` | | `CvRevisionOut` |
| POST `/revisions/{revision_id}/exports` | `export_cv_revision` | | 201 `CvExportReportOut` |
| GET `/revisions/{revision_id}/exports` | `get_cv_export_report` | | `CvExportReportOut` |
| GET `/revisions/{revision_id}/exports/{file_type}` | `download_cv_export` | | the file (`pdf` or `docx`) |
| POST `/revisions/{revision_id}/link` | `link_cv_revision_to_job` | `CvJobLinkRequest` | `CvJobLinkOut` |
| GET `/jobs/{job_id}/link` | `get_job_cv_link` | | `CvJobLinkOut` |
| DELETE `/jobs/{job_id}/link` | `unlink_job_cv` | | `CvJobLinkOut` |

The uploaded PDF is served for CV Studio's page preview with `Content-Disposition: inline`, an
ASCII-only file name, `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store`
(the same headers as the export downloads), after its checksum is compared with the upload's.
The preview draws it with pdf.js, which is loaded only on the review page and runs its worker
from the app's own files.

Tables (`app/ats/models.py`, all with `user_id`): `ats_document` (the upload, its stored
review), `ats_revision` (content as JSON, parent, number, approval; content is immutable),
`ats_suggestion` (original and proposed text, operations, fact check, status),
`ats_tailoring_question`, `ats_export` (file, checksum, verification report). Files live in
`<runtime_dir>/cv_files/<user namespace>/` under random names, mode 0600. A board card points
at a revision through `Job.cv_revision_id`. Deleting a review, or "Delete all my data",
removes rows and files and unlinks the cards.

## 8. Limitations and open points

- **No real ATS was tested.** The review models a reader that follows the stored text order.
  Parsers that detect columns may read a two-column file correctly; parsers that drop margins
  may lose text this reader keeps. Findings say which kind of reader they concern.
- **No OCR.** A scan is reported as having no text; partly scanned files are flagged per page.
- **Heuristics.** PDF columns, header/footer bands and wrapped-line joining come from positions
  and can be wrong for unusual layouts (three or more columns are detected but were only tested
  with two; right-to-left scripts and rotated text were not tested). Only ruled tables are
  found in a PDF. A PDF does not say what was a header or a text box in the original.
- **Headings** are recognised from fixed English and German lists; other languages are not.
- **Skill terms** for tailoring are a fixed list of about 120 terms; synonyms and terms outside
  the list are not found.
- **The fact check is lexical** (section 5). It also treats any capitalised word that does not
  start a sentence as a name, so a harmless rewording with a new capitalised German noun is
  refused until that word exists in the CV or in a confirmed fact.
- **Model-written rewordings are not implemented.** The entry point exists
  (`suggest.wording_draft(..., source="ai")`, checked by the same fact check), but no prompt was
  added: prompts live in the versioned registry (`app/prompts/`, `docs/PROMPTS.md`) and no paid
  call could be run to evaluate one.
- **The export is plain by design**: one font, no colour, no page numbers. It keeps the user's
  line breaks as paragraphs and does not re-flow dates into a right-hand column.
- **Uploading the same file twice** creates two reviews; a user may keep at most 50.
- Deleting a board card leaves tailoring questions that point at it; they can no longer be
  answered (404) and go when the review is deleted.
- Security limits of the parsers: `docs/SECURITY.md` (section 5).
