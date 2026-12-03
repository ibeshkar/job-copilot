# What: the offline providers (JOBCOPILOT_OFFLINE=true): deterministic local stand-ins for
#       the chat model (model.py and its rule modules), the embedding model (embeddings.py)
#       and the web providers (web.py), plus the demo data loader (seed.py).
# Why: the offline demo, CI and the browser acceptance test run the whole product with
#      nothing leaving the machine and nothing costing money, and get the same result every
#      time. What this does and does not prove is written down in docs/OFFLINE.md.
# Used by: app/agent/llm.py (the two plug-in points), app/tools/company.py and
#          app/services/web_fetch.py (the web seams), tests/test_offline_*.py.

from app.offline.embeddings import DIMENSIONS, OFFLINE_EMBEDDING_ID, OfflineEmbeddings
from app.offline.errors import (
    OfflinePageUnavailableError,
    OfflineSeedRefusedError,
    OfflineUnsupportedError,
)
from app.offline.model import OFFLINE_MODEL_ID, OfflineChatModel

__all__ = [
    "DIMENSIONS",
    "OFFLINE_EMBEDDING_ID",
    "OFFLINE_MODEL_ID",
    "OfflineChatModel",
    "OfflineEmbeddings",
    "OfflinePageUnavailableError",
    "OfflineSeedRefusedError",
    "OfflineUnsupportedError",
]
