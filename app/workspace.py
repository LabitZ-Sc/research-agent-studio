"""Report versions and explicit human review, independent from model execution."""

import json
import time
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from . import store as db, engine
from .metrics import summarize as summarize

router = APIRouter()


class ReportEdit(BaseModel):
    base_version: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=100000)
    note: str = Field(min_length=1, max_length=2000)


class Decision(BaseModel):
    decision: Literal["confirmed", "dismissed", "fixed"]
    note: str = Field(min_length=1, max_length=2000)


class Assessment(BaseModel):
    status: Literal["pending", "approved", "changes_requested"]
    correctness: int = Field(ge=1, le=5)
    coverage: int = Field(ge=1, le=5)
    note: str = Field(min_length=1, max_length=2000)


def task(tid):
    t = db.one("SELECT * FROM tasks WHERE id=?", (tid,))
    if not t:
        raise HTTPException(404, "任务不存在")
    return t


def issues(t):
    cp = json.loads(t["checkpoint"])
    items = {}
    for item in cp.get("issue_review", {}).get("issues", []):
        items[item["id"]] = item
    for r in cp.get("repair_rounds", []):
        for item in r.get("issues", []) + r.get("acceptance", {}).get("new_issues", []):
            items[item["id"]] = item
    for item in cp.get("final_review", {}).get("issues", []):
        items[item["id"]] = item
    return list(items.values())


def versions(tid):
    result = db.rows("SELECT * FROM report_versions WHERE task_id=? ORDER BY version DESC", (tid,))
    for v in result:
        v["citation_check"] = json.loads(v["citation_check"])
        v["decisions"] = db.rows(
            "SELECT issue_id,decision,note,updated FROM issue_decisions WHERE task_id=? AND version=?",
            (tid, v["version"]),
        )
        v["assessment"] = db.one(
            "SELECT * FROM version_reviews WHERE task_id=? AND version=?", (tid, v["version"])
        )
    return result


@router.get("/api/tasks/{tid}/reports")
def reports(tid: str):
    t = task(tid)
    return {"versions": versions(tid), "issues": issues(t), "model_status": t["status"]}


@router.post("/api/tasks/{tid}/reports")
async def edit_report(tid: str, body: ReportEdit):
    t = task(tid)
    if t["status"] not in ("completed", "needs_review") or tid in engine.JOBS:
        raise HTTPException(409, "报告完成后才能编辑")
    if not body.content.strip() or not body.note.strip():
        raise HTTPException(400, "正文和修改说明不能为空")
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        latest = c.execute(
            "SELECT max(version) FROM report_versions WHERE task_id=?", (tid,)
        ).fetchone()[0]
        if latest != body.base_version:
            raise HTTPException(409, "报告已有新版本，请刷新后再修改")
        check = engine.validate_citations(body.content, json.loads(t["checkpoint"]).get("sources", []))
        c.execute(
            "INSERT INTO report_versions VALUES(?,?,?,?,?,?,?,?)",
            (
                tid,
                latest + 1,
                body.content,
                "human",
                body.note,
                db.dumps(check),
                "pending",
                time.time(),
            ),
        )
    db.event(tid, f"人工保存报告版本 {latest+1}；需重新人工复核，模型验证仍仅适用于原始报告。")
    return {"version": latest + 1}


@router.put("/api/tasks/{tid}/reports/{version}/issues/{issue_id}")
def decide(tid: str, version: int, issue_id: str, body: Decision):
    t = task(tid)
    if issue_id not in {i["id"] for i in issues(t)}:
        raise HTTPException(404, "问题编号不存在")
    if not body.note.strip():
        raise HTTPException(400, "请填写处理依据")
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute(
            "SELECT 1 FROM report_versions WHERE task_id=? AND version=?", (tid, version)
        ).fetchone():
            raise HTTPException(404, "报告版本不存在")
        c.execute(
            "INSERT OR REPLACE INTO issue_decisions VALUES(?,?,?,?,?,?)",
            (tid, version, issue_id, body.decision, body.note, time.time()),
        )
        c.execute(
            "UPDATE report_versions SET review_status='pending' WHERE task_id=? AND version=?",
            (tid, version),
        )
    return {"ok": True}


@router.put("/api/tasks/{tid}/reports/{version}/assessment")
def assess(tid: str, version: int, body: Assessment):
    t = task(tid)
    if not body.note.strip():
        raise HTTPException(400, "请填写评审依据")
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        v = c.execute(
            "SELECT * FROM report_versions WHERE task_id=? AND version=?", (tid, version)
        ).fetchone()
        if not v:
            raise HTTPException(404, "报告版本不存在")
        if body.status == "approved":
            check = json.loads(v["citation_check"])
            if not check["has_citations"] or check["invalid_refs"]:
                raise HTTPException(409, "请先修正缺失或无效的引用编号")
            resolved = {
                r["issue_id"]
                for r in c.execute(
                    "SELECT issue_id FROM issue_decisions WHERE task_id=? AND version=? AND decision IN ('fixed','dismissed')",
                    (tid, version),
                )
            }
            if {i["id"] for i in issues(t)} - resolved:
                raise HTTPException(409, "请逐项处理问题：修正或填写驳回依据后才能批准")
        c.execute(
            "INSERT OR REPLACE INTO version_reviews VALUES(?,?,?,?,?,?)",
            (tid, version, body.correctness, body.coverage, body.note, time.time()),
        )
        c.execute(
            "UPDATE report_versions SET review_status=? WHERE task_id=? AND version=?",
            (body.status, tid, version),
        )
        if version == 1:
            c.execute(
                "INSERT OR REPLACE INTO reviews VALUES(?,?,?,?,?)",
                (tid, body.correctness, body.coverage, body.note, time.time()),
            )
    return {"ok": True}


@router.get("/api/projects/{pid}/workbench")
def workbench(pid: str):
    if not db.one("SELECT id FROM projects WHERE id=?", (pid,)):
        raise HTTPException(404, "项目不存在")
    counts = {
        r["status"]: r["n"]
        for r in db.rows(
            "SELECT status,count(*) n FROM tasks WHERE project_id=? GROUP BY status", (pid,)
        )
    }
    reports = db.rows(
        "SELECT t.id,t.question,v.version,v.review_status,v.created FROM tasks t JOIN report_versions v ON v.task_id=t.id WHERE t.project_id=? AND v.version=(SELECT max(version) FROM report_versions WHERE task_id=t.id) ORDER BY v.created DESC",
        (pid,),
    )
    return {
        "task_counts": counts,
        "reports": reports,
        "pending_reports": sum(r["review_status"] != "approved" for r in reports),
        "pending_memories": db.one(
            "SELECT count(*) n FROM memories WHERE project_id=? AND status='pending'", (pid,)
        )["n"],
    }
