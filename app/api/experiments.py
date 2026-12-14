import asyncio
from fastapi.responses import Response
from .common import require
from .. import experiments as service
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .. import store as db, engine

router = APIRouter()


class ExperimentInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    questions: list[str] = Field(min_length=1, max_length=5)
    repetitions: int = Field(default=1, ge=1, le=3)
    max_calls: int = Field(default=40, ge=1, le=240)
    paper_ids: list[str] | None = Field(default=None, min_length=1, max_length=24)
    comparison: str = "all"


@router.get("/api/projects/{pid}/experiments")
def experiments(pid: str):
    require("projects", pid)
    return service.list_experiments(pid)


@router.post("/api/projects/{pid}/experiments")
async def create_experiment(pid: str, body: ExperimentInput):
    require("projects", pid)
    try:
        exp, ids = await asyncio.to_thread(service.prepare, pid, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    for tid in ids:
        engine.schedule(tid)
    return {"id": exp, "tasks": len(ids)}


@router.get("/api/experiments/{eid}/export")
def export_experiment(eid: str):
    e = require("experiments", eid)
    result = next(x for x in service.list_experiments(e["project_id"], eid) if x["id"] == eid)
    return Response(
        db.dumps(result),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="experiment-{eid[:8]}.json"'},
    )
