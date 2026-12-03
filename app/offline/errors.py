# What: the typed errors of offline mode (JOBCOPILOT_OFFLINE=true).
# Why: the offline stand-ins never answer "something" for a request they have no rule for. A
#      prompt or schema they don't know, or a web page that is not a demo fixture, fails with
#      an error that names what was asked, so a gap in the stand-in is found instead of hidden
#      behind an empty success.
# Used by: app/offline/*.py, tests/test_offline_*.py.

from app.utils.errors import AppError, ConfigError, FetchError

OFFLINE_FETCH_MESSAGE = (
    "Offline mode can't download web pages: only the demo links are available. "
    "Paste the job text instead."
)
OFFLINE_SEED_MESSAGE = (
    "The demo data can only be loaded in offline mode. Start with JOBCOPILOT_OFFLINE=true."
)


class OfflineUnsupportedError(AppError):
    """The offline model was asked for something it has no rule for.

    `detail` names the schema (and the missing prompt block, if that is the reason); the
    user sees a plain sentence. Not retryable: the same request fails the same way.
    """

    code = "offline_unsupported"
    http_status = 501
    retryable = False

    user_message = (
        "This step isn't available in offline mode (the local stand-in has no rule for it). "
        "Nothing was sent to a provider."
    )

    def __init__(self, schema: str, reason: str = "no rule for this schema") -> None:
        super().__init__(f"offline model: {reason} (schema {schema})")
        self.schema = schema


class OfflinePageUnavailableError(FetchError):
    """A URL that is not one of the offline demo pages was asked for in offline mode."""

    code = "offline_page_unavailable"
    retryable = False

    user_message = OFFLINE_FETCH_MESSAGE


class OfflineSeedRefusedError(ConfigError):
    """The demo seeding was started outside offline mode, or on a runtime folder whose
    knowledge base was not indexed by the offline embeddings."""

    code = "offline_seed_refused"

    user_message = OFFLINE_SEED_MESSAGE
