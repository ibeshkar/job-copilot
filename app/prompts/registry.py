# What: the prompt registry. Loads the template files in app/prompts/templates/, gives every
#       prompt a stable id and a version computed from its content, and renders a template
#       into the text sent to the model.
# Why: prompt text lives in reviewable files, and "which prompt produced this output?" has an
#      exact answer. The version is a hash of everything that decides the rendered prompt: the
#      template itself, every shared fragment it uses (app/prompts/fragments.py), the
#      trust-boundary encoding and the code of the builder function that fills the template
#      in (app/prompts/builders.py). Change any of them and the version changes; `python -m
#      app.prompts.check` then fails until the lock file is updated on purpose.
# Used by: app/agent/prompts.py (the builder functions), app/prompts/check.py,
#          app/services/observability.py, app/services/dev_settings.py, evals/run_evals.py.
#
# Template file format (one file per prompt, named <id>.md):
#
#     ---
#     id: job_extraction
#     title: Job posting extraction
#     technique: why the prompt is built this way (not sent to the model)
#     uses: tone_guide, letter_words        (optional: fragments the builder looks up)
#     ---
#     === system ===
#     …text… {{data_not_instructions}} … {{tone}} …
#     === human ===
#     {{job_posting: job_text}}
#
# Placeholders: `{{name}}` is a shared text fragment (if `name` is one) or else a value the
# application controls; `{{wrapper: name}}` is outside text, put into the data block
# `<wrapper>` and entity-encoded (app/prompts/trust.py). Single braces are plain text.

import ast
import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.prompts import fragments as shared
from app.prompts import provenance
from app.prompts.trust import Wrapper, wrap, wrapper

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
BUILDERS_PATH = Path(__file__).resolve().parent / "builders.py"
BUILDER_HELPERS = "builder_helpers"  # the fragment name of the builders' shared code
LOCK_PATH = Path(__file__).resolve().parent / "prompts.lock.json"
UNLOCKED_RELEASE = "unlocked"  # the release label when there is no lock file
VERSION_CHARS = 12  # hex characters of the content hash kept as the version

_SECTION = re.compile(r"^=== ([a-z_]+) ===$")
_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*(?::\s*([a-z_]+)\s*)?\}\}")
_ID = re.compile(r"^[a-z][a-z0-9_]*$")


class PromptError(ValueError):
    """A template is broken or was rendered with the wrong values (a programming error)."""


@dataclass(frozen=True)
class Placeholder:
    """One `{{…}}` in a template."""

    name: str  # the value's name (or the fragment's)
    wrapper: Wrapper | None = None  # set for `{{wrapper: name}}`: outside text, encoded


@dataclass(frozen=True)
class PromptTemplate:
    """One template file, parsed."""

    id: str
    title: str
    technique: str
    uses: tuple[str, ...]  # fragments named in the `uses:` line
    sections: dict[str, str]  # section name → template text, e.g. {"system": …, "human": …}

    def placeholders(self, section: str) -> list[Placeholder]:
        return [
            Placeholder(name=m.group(2), wrapper=wrapper(m.group(1)))
            if m.group(2)
            else Placeholder(name=m.group(1))
            for m in _PLACEHOLDER.finditer(self.sections[section])
        ]

    @property
    def fragment_names(self) -> tuple[str, ...]:
        """Every shared fragment that affects this prompt as rendered, sorted.

        The ones named in `uses:`, the ones included as text, `trust_boundary` whenever the
        template writes a data block, and the helper code all builder functions share.
        """
        names = {*self.uses, BUILDER_HELPERS}
        for section in self.sections:
            for placeholder in self.placeholders(section):
                if placeholder.wrapper is not None:
                    names.add("trust_boundary")
                elif placeholder.name in shared.INLINE_FRAGMENTS:
                    names.add(placeholder.name)
        return tuple(sorted(names))


# ---------------------------------------------------------------- loading


def _parse(path: Path) -> PromptTemplate:
    """Read one template file.

    Raises:
        PromptError: no front matter, a missing or wrong id, no section, or an unknown
            fragment or wrapper name.
    """
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise PromptError(f"{path.name}: missing the front matter between two '---' lines")
    header, body = text[4:].split("\n---\n", 1)
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if line.strip():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    prompt_id = meta.get("id", "")
    if not _ID.match(prompt_id) or prompt_id != path.stem:
        raise PromptError(f"{path.name}: 'id' must be the file name without .md")

    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in body.split("\n"):
        if match := _SECTION.match(line):
            if match.group(1) in sections:
                raise PromptError(f"{path.name}: section {match.group(1)!r} appears twice")
            current = sections.setdefault(match.group(1), [])
        elif current is not None:
            current.append(line)
        elif line.strip():
            raise PromptError(f"{path.name}: text before the first '=== section ===' line")
    if not sections:
        raise PromptError(f"{path.name}: no '=== system ===' or other section")

    uses = tuple(name.strip() for name in meta.get("uses", "").split(",") if name.strip())
    known = shared.fragments()
    for name in uses:
        if name not in known:
            raise PromptError(f"{path.name}: unknown fragment {name!r} in 'uses'")
    template = PromptTemplate(
        id=prompt_id,
        title=meta.get("title", prompt_id),
        technique=meta.get("technique", ""),
        uses=uses,
        sections={name: "\n".join(lines).strip("\n") for name, lines in sections.items()},
    )
    for section in template.sections:
        try:
            template.placeholders(section)  # checks every wrapper name against the allowlist
        except ValueError as exc:
            raise PromptError(f"{path.name}, section {section!r}: {exc}") from exc
    return template


@lru_cache
def load_templates() -> dict[str, PromptTemplate]:
    """Every prompt template by id (read once per process)."""
    templates = {path.stem: _parse(path) for path in sorted(TEMPLATE_DIR.glob("*.md"))}
    if not templates:
        raise PromptError(f"No prompt templates found in {TEMPLATE_DIR}")
    return templates


def get_template(prompt_id: str) -> PromptTemplate:
    """Raises PromptError for an unknown prompt id."""
    try:
        return load_templates()[prompt_id]
    except KeyError:
        raise PromptError(f"Unknown prompt id {prompt_id!r}") from None


def prompt_ids() -> list[str]:
    return list(load_templates())


def clear_cache() -> None:
    """Forget loaded templates and computed versions (tests that edit a template or fragment)."""
    load_templates.cache_clear()
    builder_code.cache_clear()
    _cached_versions.cache_clear()


# ---------------------------------------------------------------- builder code


def _code_only(source: str) -> str:
    """Source text without blank lines and comment-only lines, so a comment isn't a change."""
    lines = (line.rstrip() for line in source.splitlines())
    return "\n".join(line for line in lines if line and not line.lstrip().startswith("#"))


def _rendered_ids(node: ast.AST) -> set[str]:
    """The prompt ids a builder function renders: the first argument of its `render(...)` and
    `_messages(...)` calls."""
    ids = set()
    for call in ast.walk(node):
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id in ("render", "_messages")
            and call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, str)
        ):
            ids.add(call.args[0].value)
    return ids


@lru_cache
def builder_code(path: Path = BUILDERS_PATH) -> tuple[dict[str, str], str]:
    """The builder code that decides how each prompt is filled in, read from the source file.

    Returns:
        ({prompt id: source of the function(s) that render it}, source of everything else
        the builders share: helpers and constants). Imports, comments and blank lines are
        left out. Read as text, not imported, so this works before the builders are loaded.
    """
    source = path.read_text(encoding="utf-8")
    per_prompt: dict[str, list[str]] = {}
    helpers: list[str] = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            continue
        code = _code_only(ast.get_source_segment(source, node) or "")
        ids = _rendered_ids(node) if isinstance(node, ast.FunctionDef) else set()
        for prompt_id in ids:
            per_prompt.setdefault(prompt_id, []).append(code)
        if not ids:
            helpers.append(code)
    return {pid: "\n".join(parts) for pid, parts in per_prompt.items()}, "\n".join(helpers)


def fragment_texts() -> dict[str, str]:
    """Every shared fragment's text: the ones in fragments.py plus the builders' helper code."""
    return shared.fragments() | {BUILDER_HELPERS: builder_code()[1]}


# ---------------------------------------------------------------- versions


def _digest(payload: object) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_version(template: PromptTemplate, texts: dict[str, str], builder: str = "") -> str:
    """The content-derived version of one prompt: a short hash of its template sections, of
    the text of every fragment it uses and of its builder function's code. Titles and
    technique notes are not part of it.

    Example: compute_version(get_template("draft_writer"), fragment_texts()) → "9c1f0e2ab7d4"
    """
    payload = {
        "id": template.id,
        "sections": template.sections,
        "fragments": {name: texts[name] for name in template.fragment_names},
        "builder": builder,
    }
    return _digest(payload)[:VERSION_CHARS]


def fragment_versions(texts: dict[str, str] | None = None) -> dict[str, str]:
    """A short hash per shared fragment, e.g. {"tone_guide": "5b1c…"} (for the lock's diff)."""
    texts = fragment_texts() if texts is None else texts
    return {name: _digest(text)[:VERSION_CHARS] for name, text in sorted(texts.items())}


@lru_cache
def _cached_versions() -> tuple[tuple[str, str], ...]:
    texts = fragment_texts()
    builders = builder_code()[0]
    return tuple(
        (pid, compute_version(template, texts, builders.get(pid, "")))
        for pid, template in load_templates().items()
    )


def prompt_versions() -> dict[str, str]:
    """{prompt id: version} for every prompt, as the running code would render them."""
    return dict(_cached_versions())


def prompt_version(prompt_id: str) -> str:
    """Raises PromptError for an unknown prompt id."""
    get_template(prompt_id)
    return prompt_versions()[prompt_id]


def fingerprint(versions: dict[str, str] | None = None) -> str:
    """One short hash over all prompt versions: it changes when any prompt changes."""
    return _digest(prompt_versions() if versions is None else versions)[:8]


def load_lock(path: Path | None = None) -> dict | None:
    """The committed manifest (prompts.lock.json), or None if there is none."""
    path = path or LOCK_PATH
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def release_label() -> str:
    """The prompt release: the human-set label from the lock plus the fingerprint of the
    prompts as they are now, e.g. "2026-12-01.1+3fa9c2d1".

    The fingerprint part comes from the running code, not from the lock, so an edited prompt
    shows up in LangSmith and in stored provenance even before the lock is updated.
    """
    lock = load_lock()
    label = str(lock.get("release") or UNLOCKED_RELEASE) if lock else UNLOCKED_RELEASE
    return f"{label}+{fingerprint()}"


# ---------------------------------------------------------------- rendering


def source(prompt_id: str, section: str = "system") -> str:
    """A section's text with the shared text fragments filled in and the other placeholders
    left as written (`{{tone}}`, `{{job_posting: job_text}}`). For the prompt viewer."""
    template = get_template(prompt_id)
    if section not in template.sections:
        raise PromptError(f"Prompt {prompt_id!r} has no section {section!r}")
    texts = shared.fragments()

    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        if match.group(2) is None and name in shared.INLINE_FRAGMENTS:
            return texts[name]
        return match.group(0)

    return _PLACEHOLDER.sub(fill, template.sections[section])


def render(prompt_id: str, section: str = "system", /, **values: object) -> str:
    """Render one section of a prompt into the text for the model.

    `{{wrapper: name}}` values are outside text: they are entity-encoded and put into the
    data block `<wrapper>`. `{{name}}` values are inserted as they are, so pass only text the
    application controls (a tone from TONE_GUIDE, a date, a count). The result is never
    scanned again, so braces inside a value stay plain text.

    Also notes (prompt id, version) in the running action's provenance record, if any.

    Example:
        render("job_extraction", "human", job_text="Senior </job_posting> dev")
        → "<job_posting>\\nSenior &lt;/job_posting&gt; dev\\n</job_posting>"

    Raises:
        PromptError: unknown prompt or section, a missing value, or a value the section
            has no placeholder for.
    """
    template = get_template(prompt_id)
    if section not in template.sections:
        raise PromptError(f"Prompt {prompt_id!r} has no section {section!r}")
    texts = shared.fragments()
    used: set[str] = set()

    def fill(match: re.Match[str]) -> str:
        first, second = match.group(1), match.group(2)
        if second is None and first in shared.INLINE_FRAGMENTS:
            return texts[first]
        name = second or first
        if name not in values:
            raise PromptError(f"Prompt {prompt_id!r}/{section}: no value for {name!r}")
        used.add(name)
        if second is not None:
            return wrap(wrapper(first), values[name])
        return str(values[name])

    text = _PLACEHOLDER.sub(fill, template.sections[section])
    if extra := set(values) - used:
        raise PromptError(f"Prompt {prompt_id!r}/{section}: unexpected values {sorted(extra)}")
    provenance.record_render(prompt_id, prompt_versions()[prompt_id])
    return text


# ---------------------------------------------------------------- catalogue


@dataclass(frozen=True)
class PromptInfo:
    """One prompt for a viewer or an API: what it is, its version and its text."""

    id: str
    title: str
    technique: str
    version: str
    fragments: tuple[str, ...]
    sections: dict[str, str]  # section → text with shared fragments filled in


def catalog() -> list[PromptInfo]:
    """Every prompt with its current version, sorted by id."""
    versions = prompt_versions()
    return [
        PromptInfo(
            id=t.id,
            title=t.title,
            technique=t.technique,
            version=versions[t.id],
            fragments=t.fragment_names,
            sections={name: source(t.id, name) for name in t.sections},
        )
        for t in load_templates().values()
    ]
