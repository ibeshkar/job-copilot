# What: sets up logging once (console + `data/runtime/app.log`) and hands out named loggers.
# Why: errors are hidden from the user, so the log file is where we (and the reviewer) can see
#      what really happened, including the job or thread id.
# Used by: app/main.py, app/db/repo.py, app/agent/llm.py, and every later module that logs.

import logging
import re
from typing import Any

from app.config import get_settings

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_configured = False

# Log hygiene (docs/SECURITY.md): the log file must not hold secrets or the user's texts.
# Call sites log ids, sizes and error types; this is the net under them for what libraries
# put into exception messages and stack traces.
_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # API keys and bearer tokens (OpenRouter "sk-or-…", OpenAI "sk-…", Tavily "tvly-…").
    (re.compile(r"\b(sk-or-v1-|sk-or-|sk-|tvly-)[A-Za-z0-9_\-]{8,}"), r"\1<redacted>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=\-]{8,}"), r"\1 <redacted>"),
    # Pydantic validation errors quote the rejected value (a model answer or user text).
    (re.compile(r"input_value=.*?, input_type=", re.DOTALL), "input_value=<redacted>, input_type="),
)


def redact(text: str) -> str:
    """Remove secrets and quoted input values from a log line or stack trace.

    Example: "… input_value='I led a team', input_type=str" →
             "… input_value=<redacted>, input_type=str".
    """
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Formats a record (message and stack trace), then redacts the finished text."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def safe_error_summary(exc: BaseException | None) -> str:
    """Describe an error without its message: the type, an HTTP status if it has one, and
    for a Pydantic validation error how many problems there are, where, and of which kind.

    Example: "ValidationError(2 errors: requirements=list_type; score=less_than_equal)",
             "RateLimitError(status=429)", "ValueError".
    """
    if exc is None:
        return "none"
    name = type(exc).__name__
    errors = getattr(exc, "errors", None)
    if callable(errors) and hasattr(exc, "error_count"):
        try:
            items = errors(include_input=False, include_url=False, include_context=False)
        except TypeError:
            items = []
        places = "; ".join(
            f"{'.'.join(str(part) for part in item.get('loc', ())) or '(root)'}={item.get('type')}"
            for item in items[:5]
        )
        return f"{name}({len(items)} errors: {places})"
    status = getattr(exc, "status_code", None)
    return f"{name}(status={status})" if isinstance(status, int) else name


def configure_logging(level: int = logging.INFO) -> None:
    """Attach a console handler and a file handler to the `app` logger.

    Safe to call many times (Streamlit reruns the script on every click); it only runs once.
    """
    global _configured
    if _configured:
        return

    logger = logging.getLogger("app")
    logger.setLevel(level)
    formatter = RedactingFormatter(_LOG_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    file_handler = logging.FileHandler(get_settings().runtime_dir / "app.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the `app` namespace, e.g. `get_logger(__name__)`."""
    configure_logging()
    return logging.getLogger(name if name.startswith("app") else f"app.{name}")


def log_exception(logger: logging.Logger, message: str, **context: Any) -> None:
    """Log the current exception with its stack trace and context such as `job_id=3`.

    Call this inside an `except` block.
    """
    ctx = " ".join(f"{key}={value}" for key, value in context.items())
    logger.exception("%s %s", message, ctx)
