# What: tests for the knowledge-base endpoints: upload (multipart), list, delete, index status.
# Why: an upload is untrusted bytes with an untrusted name and embedding it costs money.
#      These tests pin the safe file names, the content checks before parsing, the size
#      limits, that a repeated upload request does not embed twice, and that one user's
#      documents are invisible and untouchable for another.

import io
import zipfile

import pytest

from app.config import MAX_FILES_PER_UPLOAD, MAX_UPLOAD_BYTES
from app.services import documents
from tests.api_helpers import API, CV_FILES, SYNTHETIC_CV, api  # noqa: F401
from tests.fakes import KeywordEmbeddings

TEXT = b"Alex Novak. Two years of Python and SQL in data teams. Berlin."


def _file(name: str, data: bytes = TEXT, mime: str = "text/plain"):
    return ("files", (name, data, mime))


def _docx(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_upload_list_delete_and_index_status(api) -> None:  # noqa: F811
    client = api.client
    run = client.post(f"{API}/documents", files=CV_FILES).json()
    assert run["status"] == "succeeded"
    assert run["progress"][0] == "Reading and indexing synthetic_cv.md…"

    listed = client.get(f"{API}/documents").json()
    names = {d["filename"]: d for d in listed["documents"]}
    assert set(names) == {"synthetic_cv.md", "documind_project.md"}
    assert names["synthetic_cv.md"]["doc_type"] == "cv" and listed["total_chunks"] == 2
    assert listed["limits"]["max_bytes"] == MAX_UPLOAD_BYTES

    index = client.get(f"{API}/documents/index").json()
    assert (index["documents"], index["chunks"], index["indexed_chunks"]) == (2, 2, 2)
    assert index["in_sync"] is True and index["latest_run"]["id"] == run["id"]

    deleted = client.delete(f"{API}/documents/{names['synthetic_cv.md']['id']}")
    assert deleted.status_code == 204
    index = client.get(f"{API}/documents/index").json()
    assert (index["documents"], index["indexed_chunks"], index["in_sync"]) == (1, 1, True)


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("../../etc/My CV (final).MD", "My CV (final).md"),
        ("C:\\Users\\alex\\cv.txt", "cv.txt"),
        ("cv\x00<script>.txt", "cv_script_.txt"),
        ("....txt", "document.txt"),
        ("a" * 300 + ".md", "a" * 117 + ".md"),
    ],
)
def test_file_names_are_reduced_to_plain_names(sent: str, stored: str) -> None:
    assert documents.safe_filename(sent) == stored


def test_upload_stores_the_safe_name_and_keeps_two_same_named_files_apart(api) -> None:  # noqa: F811
    files = [_file("../secret/cv.txt"), _file("cv.txt", TEXT + b" More.")]

    run = api.client.post(f"{API}/documents", files=files).json()

    assert run["status"] == "succeeded"
    assert set(run["result"]["added"]) == {"cv.txt", "cv-2.txt"}


def test_bad_files_are_reported_per_file_and_good_ones_still_added(api) -> None:  # noqa: F811
    fake_pdf = _file("report.pdf", b"MZ this is not a pdf", "application/pdf")
    not_word = _file("letter.docx", _docx({"evil.txt": b"x"}))
    bomb = _file("big.docx", _docx({"[Content_Types].xml": b"x", "word/document.xml": b"x"}))
    binary = _file("notes.txt", b"\x00\x01\x02" * 50)
    exe = _file("tool.exe", b"MZ" + b"\x00" * 50)
    too_big = _file("huge.txt", b"a" * (MAX_UPLOAD_BYTES + 1))
    good = _file("cv.md", SYNTHETIC_CV, "text/markdown")

    run = api.client.post(
        f"{API}/documents", files=[fake_pdf, not_word, bomb, binary, exe, too_big, good]
    ).json()

    assert run["status"] == "succeeded"  # one file made it
    result = run["result"]
    assert result["added"] == {"cv.md": 1}
    errors = result["errors"]
    assert "isn't really a PDF" in errors["report.pdf"]
    assert "isn't really a Word" in errors["letter.docx"]
    assert "big.docx" in errors  # a zip with the right names but no Word content
    assert "doesn't look like a text file" in errors["notes.txt"]
    assert "PDF, DOCX, TXT or MD" in errors["tool.exe"]
    assert "larger than 5 MB" in errors["huge.txt"]
    assert [d["filename"] for d in api.client.get(f"{API}/documents").json()["documents"]] == [
        "cv.md"
    ]


def test_a_run_with_no_usable_file_fails_with_the_reason(api) -> None:  # noqa: F811
    run = api.client.post(f"{API}/documents", files=[_file("tool.exe", b"MZ" + b"\x00" * 9)])

    body = run.json()
    assert run.status_code == 202 and body["status"] == "failed"
    assert body["error_code"] == "document_rejected" and body["retryable"] is False
    assert "PDF, DOCX, TXT or MD" in body["error_message"]


def test_upload_limits_use_the_common_error_shape(api) -> None:  # noqa: F811
    client = api.client
    none = client.post(f"{API}/documents", files=[("other", ("x.txt", TEXT, "text/plain"))])
    assert none.status_code == 422 and "files" in none.json()["error"]["fields"]

    many = [_file(f"cv{i}.txt") for i in range(MAX_FILES_PER_UPLOAD + 1)]
    too_many = client.post(f"{API}/documents", files=many)
    assert too_many.status_code == 422 and "files" in too_many.json()["error"]["fields"]

    huge = client.post(
        f"{API}/documents",
        files=[_file("cv.txt")],
        headers={"Content-Length": str(200 * 1024 * 1024)},
    )
    assert huge.status_code == 413 and huge.json()["error"]["code"] == "payload_too_large"
    assert client.get(f"{API}/documents").json()["documents"] == []


def test_the_same_idempotency_key_embeds_once(api, monkeypatch) -> None:  # noqa: F811
    embedded: list[int] = []

    class Counting(KeywordEmbeddings):
        def embed_documents(self, texts):
            embedded.append(len(texts))
            return super().embed_documents(texts)

    from app.rag import ingest

    monkeypatch.setattr(ingest, "get_embeddings", lambda _settings: Counting())
    ingest.get_vectorstore.cache_clear()
    headers = {"Idempotency-Key": "upload-1"}

    first = api.client.post(f"{API}/documents", files=CV_FILES, headers=headers).json()
    again = api.client.post(f"{API}/documents", files=CV_FILES, headers=headers).json()

    assert again["id"] == first["id"] and again["deduplicated"] is True
    assert embedded == [1, 1]  # two files, each embedded once, by the first request only


def test_documents_are_private_to_their_user(api) -> None:  # noqa: F811
    api.set_up()
    alice_docs = api.client.get(f"{API}/documents").json()["documents"]
    bob = api.second_user()

    assert bob.get(f"{API}/documents").json()["documents"] == []
    assert bob.get(f"{API}/documents/index").json()["indexed_chunks"] == 0
    refused = bob.delete(f"{API}/documents/{alice_docs[0]['id']}")
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "not_found"
    assert len(api.client.get(f"{API}/documents").json()["documents"]) == 2

    # The same file name for Bob is his own document; Alice's copy is untouched.
    bob.put(
        f"{API}/profile", json={"name": "Bob B", "email": "b@example.com", "target_roles": ["QA"]}
    )
    run = bob.post(
        f"{API}/documents", files=[_file("synthetic_cv.md", b"Bob tests software. " * 3)]
    )
    assert run.json()["status"] == "succeeded"
    assert api.client.get(f"{API}/documents/index").json()["in_sync"] is True
    run_id = run.json()["id"]
    assert api.client.get(f"{API}/runs/{run_id}").status_code == 404  # Bob's run, not Alice's
