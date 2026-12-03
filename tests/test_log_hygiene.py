# What: tests for log hygiene (app/utils/logging.py): the redacting formatter under every log
#       line and stack trace, and `safe_error_summary`, which call sites use to describe an
#       error without its message.
# Why: the log file must not hold API keys or the user's texts. Call sites log ids, sizes and
#      error types; exception messages written by libraries are the leak this net catches
#      (a Pydantic error quotes the rejected value, an HTTP error can quote a header).
# Used by: pytest.

import logging

import openai
import pytest
from pydantic import BaseModel, ValidationError

from app.utils.logging import (
    RedactingFormatter,
    configure_logging,
    get_logger,
    log_exception,
    redact,
    safe_error_summary,
)

CV_LINE = "I led the Falcon migration at Lumen Health"


class Answer(BaseModel):
    score: int
    notes: list[str]


def validation_error() -> ValidationError:
    try:
        Answer.model_validate({"score": CV_LINE, "notes": CV_LINE})
    except ValidationError as exc:
        return exc
    raise AssertionError


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("key sk-or-v1-0123456789abcdef0123 was rejected", "0123456789abcdef0123"),
        ("Authorization: Bearer abcdefghijklmnop.qrstuv", "abcdefghijklmnop.qrstuv"),
        ("tavily key tvly-ABCDEFGH12345678 failed", "ABCDEFGH12345678"),
        ("openai sk-proj_ABCDEFGH12345678", "ABCDEFGH12345678"),
    ],
)
def test_keys_and_tokens_are_redacted(text: str, hidden: str) -> None:
    cleaned = redact(text)

    assert hidden not in cleaned and "<redacted>" in cleaned


def test_ordinary_text_is_left_alone() -> None:
    line = "Run 3f2a failed: RateLimitedError (status 429) for model 'openai/gpt-4o-mini'"

    assert redact(line) == line


def test_a_validation_error_loses_the_value_it_quotes() -> None:
    text = str(validation_error())
    assert CV_LINE in text  # Pydantic really does quote the input

    cleaned = redact(text)

    assert CV_LINE not in cleaned
    assert "input_value=<redacted>" in cleaned and "score" in cleaned  # the field name stays


def test_stack_traces_are_redacted_too() -> None:
    formatter = RedactingFormatter("%(levelname)s %(message)s")
    try:
        raise validation_error()
    except ValidationError:
        import sys

        record = logging.LogRecord(
            "app.test", logging.ERROR, __file__, 1, "Step failed job_id=%s", (3,), sys.exc_info()
        )

    line = formatter.format(record)

    assert "Step failed job_id=3" in line and "ValidationError" in line
    assert CV_LINE not in line


def test_the_app_log_handlers_use_the_redacting_formatter() -> None:
    configure_logging()

    handlers = logging.getLogger("app").handlers

    assert handlers and all(isinstance(h.formatter, RedactingFormatter) for h in handlers)


def test_log_exception_goes_through_the_same_net(tmp_path) -> None:
    logger = get_logger("app.test_log_hygiene")
    target = tmp_path / "test.log"
    handler = logging.FileHandler(target, encoding="utf-8")
    handler.setFormatter(RedactingFormatter("%(message)s"))
    logger.addHandler(handler)
    try:
        try:
            raise validation_error()
        except ValidationError:
            log_exception(logger, "Analysis failed", job_id=7)
    finally:
        logger.removeHandler(handler)
        handler.close()

    written = target.read_text(encoding="utf-8")
    assert "Analysis failed job_id=7" in written and CV_LINE not in written


def test_error_summary_names_type_status_and_fields_but_no_message() -> None:
    import httpx

    request = httpx.Request("POST", "https://provider.invalid/v1/chat/completions")
    response = httpx.Response(429, request=request)
    rate_limited = openai.RateLimitError(f"echo of {CV_LINE}", response=response, body=None)

    assert safe_error_summary(None) == "none"
    assert safe_error_summary(ValueError(CV_LINE)) == "ValueError"
    assert safe_error_summary(rate_limited) == "RateLimitError(status=429)"
    summary = safe_error_summary(validation_error())
    assert summary.startswith("ValidationError(2 errors: ")
    assert "score=int_parsing" in summary and "notes=list_type" in summary
    assert CV_LINE not in summary
