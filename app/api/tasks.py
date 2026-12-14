import asyncio, json, time
from fastapi.responses import Response
from .common import require
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .. import store as db, engine

router = APIRouter()


class TaskInput(BaseModel):
    question: str = Field(min_length=5, max_length=4000)
    strategy: str = "memory"
    paper_ids: list[str] | None = Field(default=None, min_length=1, max_length=24)
    max_calls: int = Field(default=40, ge=1, le=240)
    max_tokens: int = Field(default=200000, ge=1000, le=2000000)


class BudgetInput(BaseModel):
    max_calls: int = Field(ge=1, le=240)
    max_tokens: int = Field(ge=1000, le=2000000)


class ReviewInput(BaseModel):
    correctness: int = Field(ge=1, le=5)
    coverage: int = Field(ge=1, le=5)
    note: str = Field(default="", max_length=2000)


@router.get("/api/projects/{pid}/tasks")
def tasks(pid: str):
    require("projects", pid)
    return db.rows(
        "SELECT id,question,strategy,status,error,created,updated FROM tasks WHERE project_id=? ORDER BY created DESC LIMIT 200",
        (pid,),
    )


@router.post("/api/projects/{pid}/tasks")
async def create_task(pid: str, body: TaskInput):
    require("projects", pid)
    if body.strategy not in ("single", "multi", "memory"):
        raise HTTPException(400, "未知策略")
    if not db.one("SELECT id FROM papers WHERE project_id=?", (pid,)):
        raise HTTPException(400, "请先导入文献")
    try:
        i = await asyncio.to_thread(
            engine.create_task,
            pid,
            body.question,
            body.strategy,
            body.max_calls,
            body.max_tokens,
            paper_ids=body.paper_ids,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    engine.schedule(i)
    return {"id": i}


@router.get("/api/tasks/{tid}")
def task_detail(tid: str):
    t = require("tasks", tid)
    t["config"] = json.loads(t["config"])
    t["checkpoint"] = json.loads(t["checkpoint"])
    t["steps"] = db.rows("SELECT * FROM steps WHERE task_id=? ORDER BY started", (tid,))
    t["events"] = db.rows("SELECT * FROM events WHERE task_id=? ORDER BY id", (tid,))
    t["metrics"] = engine.metrics(tid)
    t["calls"] = db.rows(
        "SELECT stage,status,error,usage_known,prompt_tokens,completion_tokens,elapsed,created FROM calls WHERE task_id=? ORDER BY created",
        (tid,),
    )
    return t


@router.post("/api/tasks/{tid}/cancel")
async def cancel(tid: str):
    t = require("tasks", tid)
    if t["status"] not in ("queued", "running"):
        raise HTTPException(409, "任务未在运行")
    db.execute("UPDATE tasks SET cancel=1 WHERE id=?", (tid,))
    job = engine.JOBS.get(tid)
    if job:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        if engine.JOBS.get(tid) is job:
            engine.JOBS.pop(tid, None)
    # Only a task still queued/running may be marked cancelled; a run that is
    # already finishing keeps its terminal state instead of being overwritten.
    db.execute(
        "UPDATE tasks SET status='cancelled',updated=? WHERE id=? AND status IN ('queued','running')",
        (time.time(), tid),
    )
    db.event(tid, "已请求取消；进行中的请求会中断，已完成的检查点保留。", "warning")
    return {"ok": True}


@router.delete("/api/tasks/{tid}")
def delete_task(tid: str):
    t = require("tasks", tid)
    if t["status"] in ("running", "queued") or tid in engine.JOBS:
        raise HTTPException(409, "请先取消运行中的任务")
    # Steps, events, calls, reviews and this task's own procedure memory cascade.
    db.execute("DELETE FROM tasks WHERE id=?", (tid,))
    return {"ok": True}


@router.post("/api/tasks/{tid}/resume")
async def resume(tid: str):
    t = require("tasks", tid)
    if tid in engine.JOBS or t["status"] in ("completed", "needs_review"):
        raise HTTPException(409, "运行中或已完成的任务不能恢复；可新建任务")
    config = json.loads(t["config"])
    calls = db.one(
        "SELECT count(*) n,coalesce(sum(prompt_tokens+completion_tokens),0) tokens FROM calls WHERE task_id=?",
        (tid,),
    )
    if calls["n"] >= config["max_calls"]:
        raise HTTPException(
            409, f"该任务已用完调用次数上限（{config['max_calls']}），请提高上限或新建任务"
        )
    if calls["tokens"] >= config["max_tokens"]:
        raise HTTPException(
            409, f"该任务已达到累计 token 停止阈值（{config['max_tokens']}），请提高阈值或新建任务"
        )
    db.execute("UPDATE tasks SET status='queued',cancel=0,error='' WHERE id=?", (tid,))
    engine.schedule(tid)
    return {"ok": True}


@router.put("/api/tasks/{tid}/budget")
async def update_budget(tid: str, body: BudgetInput):
    t = require("tasks", tid)
    if tid in engine.JOBS or t["status"] not in ("failed", "cancelled", "interrupted"):
        raise HTTPException(409, "仅可调整已停止任务的预算")
    config = json.loads(t["config"])
    old = {k: config[k] for k in ("max_calls", "max_tokens")}
    if body.max_calls < old["max_calls"] or body.max_tokens < old["max_tokens"]:
        raise HTTPException(400, "恢复预算只能增加，不能降低历史上限")
    config.update(body.model_dump())
    config.setdefault("budget_history", []).append(
        {"time": time.time(), "before": old, "after": body.model_dump()}
    )
    db.execute("UPDATE tasks SET config=? WHERE id=?", (db.dumps(config), tid))
    return {"ok": True}


@router.get("/api/tasks/{tid}/export")
def export(tid: str, version: int | None = None):
    t = require("tasks", tid)
    cp = json.loads(t["checkpoint"])
    if version is not None:
        v = db.one("SELECT * FROM report_versions WHERE task_id=? AND version=?", (tid, version))
        if not v:
            raise HTTPException(404, "报告版本不存在")
        t["report"] = (
            v["content"] + "\n\n人工复核状态：" + v["review_status"] + "；报告版本：" + str(version)
        )
    mode = (
        "> 离线规则演示 · 合成材料，未调用模型，不用于研究效果评估。\n\n"
        if json.loads(t["config"]).get("offline")
        else ""
    )
    text = (
        mode + "# " + t["question"] + "\n\n" + (t["report"] or "尚未生成最终报告") + "\n\n## 来源快照\n"
    )
    for s in cp["sources"]:
        text += f"\n### [{s['ref']}] {s['paper_title']}\n文件：{s['filename']}；页码：{s['page'] or '无'}；合成资料：{s['synthetic']}\n"
        if s.get("source"):
            text += (
                f"来源：{s['source']['url']}；文献版本：v{s['source']['version']}；内容：PDF提取正文\n"
            )
        text += "\n" + s["content"] + "\n"
    text += "\n## 运行指标\n```json\n" + db.dumps(engine.metrics(tid)) + "\n```\n"
    for key in (
        "provenance",
        "evidence_progress",
        "comparison_progress",
        "validation_failures",
        "evidence_table",
        "comparison_matrix",
        "issue_review",
        "repair_rounds",
        "final_review",
    ):
        if key in cp:
            text += "\n## " + key + "\n```json\n" + db.dumps(cp[key]) + "\n```\n"
    return Response(
        text,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="research-{tid[:8]}.md"'},
    )


@router.put("/api/tasks/{tid}/review")
def review(tid: str, body: ReviewInput):
    t = require("tasks", tid)
    if t["status"] not in ("completed", "needs_review"):
        raise HTTPException(409, "请在模型报告完成后评分")
    with db.connect() as c:
        now = time.time()
        c.execute(
            "INSERT OR REPLACE INTO reviews VALUES(?,?,?,?,?)",
            (tid, body.correctness, body.coverage, body.note, now),
        )
        c.execute(
            "INSERT OR REPLACE INTO version_reviews VALUES(?,?,?,?,?,?)",
            (tid, 1, body.correctness, body.coverage, body.note, now),
        )
        c.execute(
            "UPDATE report_versions SET review_status='pending' WHERE task_id=? AND version=1", (tid,)
        )
    return {"ok": True}
