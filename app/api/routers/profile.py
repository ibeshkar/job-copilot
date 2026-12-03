# What: profile, preferences and onboarding endpoints: read and save who the user is and how
#       they want their applications written, see which setup steps are done, and try the
#       app with the demo persona.
# Why: the web app's first-run guidance and its profile forms. Which steps are complete is
#      derived on the server from what is saved, so a refresh never restarts the wizard.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's onboarding and profile pages.

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.memory import store
from app.memory.store import Preferences, Profile
from app.services import documents, my_data, onboarding, readiness
from app.services.workspace import require_ai

router = APIRouter(prefix="/profile", tags=["profile"])

StepId = Literal["profile", "documents", "preferences"]


class ProfileIn(BaseModel):
    """The profile form. Lengths and formats are checked by the profile rules on save, which
    answer 422 with one message per field."""

    name: str = Field(max_length=500)
    target_roles: list[str] = Field(default_factory=list, max_length=50)
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] = "junior"
    locations: list[str] = Field(default_factory=list, max_length=50)
    work_authorisation: str = Field(default="", max_length=1_000)
    languages: list[str] = Field(default_factory=list, max_length=50)
    salary_expectations: str | None = Field(default=None, max_length=500)
    email: str = Field(default="", max_length=500)
    phone: str = Field(default="", max_length=100)
    linkedin: str = Field(default="", max_length=2_500)
    city: str = Field(default="", max_length=500)


class PreferencesIn(BaseModel):
    tone: Literal["formal", "friendly", "concise"] = "friendly"
    letter_length: Literal["short", "medium", "long"] = "medium"
    letter_language: str = Field(default="Same as the job posting", max_length=500)
    deal_breakers: list[str] = Field(default_factory=list, max_length=50)


class ToneIn(BaseModel):
    tone: Literal["formal", "friendly", "concise"]


class ProfileState(BaseModel):
    """The saved profile (None before onboarding) and what an older saved profile must fix
    to pass today's rules ({field: message})."""

    profile: Profile | None
    problems: dict[str, str] = Field(default_factory=dict)
    preferences: Preferences


class OnboardingStep(BaseModel):
    id: StepId
    label: str
    done: bool
    required: bool  # needed before a job can be analysed


class OnboardingStatus(BaseModel):
    """Which setup steps are complete. `is_ready` = a job can be analysed."""

    has_profile: bool
    has_documents: bool
    has_preferences: bool  # False: the defaults apply
    document_count: int
    chunk_count: int
    is_ready: bool
    message: str  # what is missing, in plain words ("" when ready)
    steps: list[OnboardingStep]
    next_step: StepId | None  # the first required step that is not done
    demo_available: bool  # the demo persona can fill in what is missing


class DemoPersona(BaseModel):
    """The demo persona, to pre-fill the forms. Nothing is saved by reading it."""

    profile: Profile
    preferences: Preferences
    files: list[str]


def _state() -> ProfileState:
    profile = store.get_profile()
    return ProfileState(
        profile=profile,
        problems=my_data.profile_problems(profile),
        preferences=store.get_preferences(),
    )


@router.get("")
def get_profile(_user: CurrentUser) -> ProfileState:
    return _state()


@router.put("")
def save_profile(body: ProfileIn, _user: CurrentUser) -> ProfileState:
    """Validate, normalise and save the profile (email in lower case, phone in E.164, …)."""
    my_data.save_profile(Profile(**body.model_dump()))
    return _state()


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(_user: CurrentUser) -> Response:
    my_data.delete_profile()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/preferences")
def get_preferences(_user: CurrentUser) -> Preferences:
    return store.get_preferences()


@router.put("/preferences")
def save_preferences(body: PreferencesIn, _user: CurrentUser) -> Preferences:
    my_data.save_preferences(Preferences(**body.model_dump()))
    return store.get_preferences()


@router.put("/preferences/tone")
def set_tone(body: ToneIn, _user: CurrentUser) -> Preferences:
    """Change only the tone; the other preferences stay as they are."""
    my_data.set_tone(body.tone)
    return store.get_preferences()


@router.delete("/preferences")
def reset_preferences(_user: CurrentUser) -> Preferences:
    """Go back to the default preferences."""
    my_data.reset_preferences()
    return store.get_preferences()


def _has_saved_preferences() -> bool:
    return store.get_preferences() != Preferences()


@router.get("/onboarding")
def onboarding_status(_user: CurrentUser) -> OnboardingStatus:
    """Which first-run steps are done, read from what is saved (nothing is cached in the
    browser, so the wizard resumes where the user left it)."""
    setup = readiness.get_setup_status()
    chunks, document_count = onboarding.knowledge_base_summary()
    has_preferences = _has_saved_preferences()
    steps = [
        OnboardingStep(id="profile", label="Your profile", done=setup.has_profile, required=True),
        OnboardingStep(
            id="documents", label="Your CV and documents", done=setup.has_documents, required=True
        ),
        OnboardingStep(
            id="preferences", label="Writing preferences", done=has_preferences, required=False
        ),
    ]
    return OnboardingStatus(
        has_profile=setup.has_profile,
        has_documents=setup.has_documents,
        has_preferences=has_preferences,
        document_count=document_count,
        chunk_count=chunks,
        is_ready=setup.is_ready,
        message=setup.message.replace("**", ""),
        steps=steps,
        next_step=next((s.id for s in steps if s.required and not s.done), None),
        demo_available=bool(onboarding.demo_file_names()),
    )


@router.get("/demo")
def demo_persona(_user: CurrentUser) -> DemoPersona:
    return DemoPersona(
        profile=onboarding.DEMO_PROFILE,
        preferences=onboarding.DEMO_PREFERENCES,
        files=onboarding.demo_file_names(),
    )


@router.post("/demo", status_code=status.HTTP_202_ACCEPTED)
def use_demo_persona(_user: CurrentUser, idempotency_key: IdempotencyKey = None) -> RunOut:
    """Quick start with the demo persona, as a background run (its documents are embedded).

    A profile the user already saved is kept, and demo documents are only added to an empty
    knowledge base. On success the run's `result` is an upload report: `added`
    ({file: chunks}) and `errors` ({file: message}).
    """
    return launch(
        "demo_persona",
        documents.DOCUMENTS_SUBJECT,
        idempotency_key,
        require_ai,
        lambda _checked, progress: documents.run_demo_persona(progress),
        join_active=True,
    )
