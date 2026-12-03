# What: the prompt package: templates (templates/*.md), the registry that loads, versions and
#       renders them, the shared fragments, the trust boundary (`wrap`, `Wrapper`) and the
#       provenance record of which prompts an action used.
# Why: prompts are reviewable files with stable ids and content-derived versions, outside text
#      can't imitate the app's own markup, and every draft can be traced to what produced it.
#      See docs/PROMPTS.md.
# Used by: app/agent/prompts.py (the builder functions the rest of the app imports),
#          app/services/observability.py, app/services/applications.py, evals/.

from app.prompts.provenance import PromptRef, Provenance, current_provenance, last_render
from app.prompts.registry import (
    PromptError,
    PromptInfo,
    catalog,
    prompt_ids,
    prompt_version,
    prompt_versions,
    release_label,
    render,
)
from app.prompts.trust import (
    DATA_NOT_INSTRUCTIONS,
    UnknownWrapperError,
    Wrapper,
    decode,
    display_text,
    encode,
    wrap,
)

__all__ = [
    "DATA_NOT_INSTRUCTIONS",
    "PromptError",
    "PromptInfo",
    "PromptRef",
    "Provenance",
    "UnknownWrapperError",
    "Wrapper",
    "catalog",
    "current_provenance",
    "decode",
    "display_text",
    "encode",
    "last_render",
    "prompt_ids",
    "prompt_version",
    "prompt_versions",
    "release_label",
    "render",
    "wrap",
]
