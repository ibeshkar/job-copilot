# What: checks that every data file the app reads at run time is part of the API image.
# Why: the Docker build context is cut down by .dockerignore and the Dockerfile copies only
#      some folders. The help bot's guide was once left out, so GET /api/v1/help failed with a
#      500 only inside the container while every test on the host passed.
# Used by: pytest (offline, reads Dockerfile and .dockerignore only; no Docker needed).

import re
from pathlib import Path, PurePosixPath

import pytest

from app.config import PROJECT_ROOT


def _runtime_paths() -> dict[str, Path]:
    """Files and folders under the project root that application code opens at run time."""
    from app.ats import demo
    from app.ats import export as ats_export
    from app.ats import service as ats_service
    from app.discovery.adapters import base as discovery_base
    from app.gmail import fixture_client
    from app.offline import web as offline_web
    from app.services import applications, export, help, onboarding, regression_cases

    return {
        "help guide": help.GUIDE_PATH,
        "ATS fixtures": ats_service.FIXTURE_DIR,
        "ATS demo CV": demo.DEFAULT_CV,
        "ATS export fonts": ats_export.FONT_DIR,
        "export fonts": export.FONT_DIR,
        "discovery fixtures": discovery_base.FIXTURE_DIR,
        "offline web fixtures": offline_web.FIXTURE_DIR,
        "offline discovery fixtures": offline_web.DISCOVERY_FIXTURES,
        "Gmail fixture mailbox": fixture_client.MAILBOX_PATH,
        "demo persona": onboarding.DEMO_PERSONA_DIR,
        "sample jobs": applications.SAMPLE_JOBS_DIR,
        "promoted regression cases": regression_cases.PROMOTED_DIR,
    }


def _copied_sources() -> list[str]:
    """Sources of the build stage's `COPY` lines (not `COPY --from=...`)."""
    sources = []
    for line in (PROJECT_ROOT / "Dockerfile").read_text().splitlines():
        parts = line.split()
        if parts[:1] == ["COPY"] and not any(p.startswith("--from") for p in parts):
            args = [p for p in parts[1:] if not p.startswith("--")]
            sources.extend(a.rstrip("/") for a in args[:-1])
    return sources


def _ignored(relative: str) -> bool:
    """.dockerignore semantics for one path: the last matching rule wins, `!` re-includes,
    a rule that matches a folder covers everything in it, `*` does not cross `/`."""
    path = PurePosixPath(relative)
    candidates = [path, *path.parents[:-1]]
    ignored = False
    for raw in (PROJECT_ROOT / ".dockerignore").read_text().splitlines():
        rule = raw.strip()
        if not rule or rule.startswith("#"):
            continue
        negate = rule.startswith("!")
        pattern = rule.lstrip("!").strip("/")
        if any(c.full_match(pattern) for c in candidates):
            ignored = not negate
    return ignored


@pytest.mark.parametrize("name", sorted(_runtime_paths()))
def test_the_image_contains_what_the_app_reads(name: str) -> None:
    path = _runtime_paths()[name]
    relative = path.relative_to(PROJECT_ROOT).as_posix()
    assert path.exists(), f"{name}: {relative} is missing from the repository"
    copied = _copied_sources()
    assert any(relative == s or relative.startswith(f"{s}/") for s in copied), (
        f"{name}: the Dockerfile copies none of {relative} (COPY sources: {copied})"
    )
    assert not _ignored(relative), f"{name}: .dockerignore keeps {relative} out of the build"


def test_secrets_and_personal_data_stay_out_of_the_build_context() -> None:
    for relative in (".env", ".env.local", "data/runtime/app.db", "data/runtime/chroma/x"):
        assert _ignored(relative), relative
    assert not _ignored(".env.example")
    assert re.search(r"^data/runtime$", (PROJECT_ROOT / ".dockerignore").read_text(), re.M)
