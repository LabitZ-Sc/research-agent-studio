import asyncio, base64, time
from .. import documents
from .common import require
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .. import store as db, engine

router = APIRouter()


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)


class FileInput(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=28000000)
    encoded: bool = True


class MemoryInput(BaseModel):
    status: str
    content: str | None = Field(default=None, max_length=12000)


@router.get("/api/projects")
def projects():
    return db.rows(
        """SELECT p.*,
        (SELECT count(*) FROM papers WHERE project_id=p.id) papers,
        (SELECT count(*) FROM tasks WHERE project_id=p.id) tasks,
        (SELECT count(*) FROM memories WHERE project_id=p.id AND status='approved') approved,
        (SELECT count(*) FROM experiments WHERE project_id=p.id) experiments
        FROM projects p ORDER BY created DESC"""
    )


@router.post("/api/projects")
def create_project(body: ProjectInput):
    if not body.name.strip():
        raise HTTPException(400, "项目名称不能为空")
    i = db.ident()
    db.execute(
        "INSERT INTO projects VALUES(?,?,?,?,?,?)",
        (i, "local", body.name.strip(), body.description, 0, time.time()),
    )
    return {"id": i}


@router.post("/api/demo")
def demo():
    return {"id": documents.seed()}


@router.put("/api/projects/{pid}")
def update_project(pid: str, body: ProjectInput):
    require("projects", pid)
    if not body.name.strip():
        raise HTTPException(400, "项目名称不能为空")
    db.execute(
        "UPDATE projects SET name=?,description=? WHERE id=?",
        (body.name.strip(), body.description, pid),
    )
    return {"ok": True}


@router.delete("/api/projects/{pid}")
async def delete_project(pid: str):
    require("projects", pid)
    project_tasks = db.rows("SELECT id,status FROM tasks WHERE project_id=?", (pid,))
    if any(t["status"] in ("running", "queued") or t["id"] in engine.JOBS for t in project_tasks):
        raise HTTPException(409, "请先取消此项目中的运行任务并等待收尾")
    db.execute("DELETE FROM projects WHERE id=?", (pid,))
    return {"ok": True}


@router.get("/api/projects/{pid}/papers")
def papers(pid: str):
    require("projects", pid)
    from ..library import sources_for_project

    sources = sources_for_project(pid)
    return [
        p | {"source": sources.get(p["id"])}
        for p in db.rows(
            "SELECT p.*,(SELECT count(*) FROM chunks WHERE paper_id=p.id) chunks FROM papers p WHERE project_id=? ORDER BY created",
            (pid,),
        )
    ]


@router.post("/api/projects/{pid}/papers")
async def upload(pid: str, body: FileInput):
    require("projects", pid)
    try:
        raw = (
            base64.b64decode(body.content, validate=True)
            if body.encoded
            else body.content.encode("utf-8")
        )
        return {"id": await asyncio.to_thread(documents.ingest, pid, body.filename, raw)}
    except Exception as exc:
        raise HTTPException(400, "导入失败：" + str(exc)[:250]) from exc


@router.get("/api/papers/{paper_id}")
def paper(paper_id: str):
    from ..library import source_for

    return {
        **require("papers", paper_id),
        "source": source_for(paper_id),
        "chunks": db.rows("SELECT * FROM chunks WHERE paper_id=? ORDER BY ordinal", (paper_id,)),
    }


@router.delete("/api/papers/{paper_id}")
def delete_paper(paper_id: str):
    require("papers", paper_id)
    db.execute("DELETE FROM papers WHERE id=?", (paper_id,))
    return {"ok": True}


@router.get("/api/projects/{pid}/memories")
def memories(pid: str):
    require("projects", pid)
    return db.rows("SELECT * FROM memories WHERE project_id=? ORDER BY created DESC", (pid,))


@router.put("/api/memories/{mid}")
def memory_update(mid: str, body: MemoryInput):
    m = require("memories", mid)
    if body.status not in ("pending", "approved", "rejected", "archived"):
        raise HTTPException(400, "无效记忆状态")
    db.execute(
        "UPDATE memories SET status=?,content=? WHERE id=?",
        (body.status, body.content if body.content is not None else m["content"], mid),
    )
    return {"ok": True}


@router.delete("/api/memories/{mid}")
def memory_delete(mid: str):
    require("memories", mid)
    db.execute("DELETE FROM memories WHERE id=?", (mid,))
    return {"ok": True}
