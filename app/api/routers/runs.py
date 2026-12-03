# What: polling endpoint for background runs (app/services/runs.py).
# Used by: the web client's progress component for every long action.

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentUser
from app.services import runs

router = APIRouter(prefix="/runs", tags=["runs"])


class RunOut(BaseModel):
    id: str
    kind: str
    subject: str
    status: str
    progress: list[str]
    result: Any = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    created_at: datetime | None = None
    finished_at: datetime | None = None
    deduplicated: bool = False

    @classmethod
    def of(cls, view: runs.RunView) -> "RunOut":
        return cls(**{name: getattr(view, name) for name in cls.model_fields})


@router.get("/{run_id}")
def get_run(run_id: str, _user: CurrentUser) -> RunOut:
    return RunOut.of(runs.get(run_id))
