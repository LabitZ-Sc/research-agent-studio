"""Freeze experiment inputs and create all runs in one transaction."""

import json, time
from . import engine, store as db, documents
from .runtime import OFFLINE
from .metrics import metrics_for, summarize


def list_experiments(pid, eid=None):
    sql = "SELECT * FROM experiments WHERE project_id=?"
    args = [pid]
    if eid:
        sql += " AND id=?"
        args.append(eid)
    result = db.rows(sql + " ORDER BY created DESC", args)
    for exp in result:
        exp["questions"] = json.loads(exp["questions"])
        exp["config"] = json.loads(exp["config"])
        exp["runs"] = db.rows(
            "SELECT t.id,t.question,t.strategy,t.status,r.repetition FROM experiment_runs r JOIN tasks t ON t.id=r.task_id WHERE r.experiment_id=? ORDER BY t.created",
            (exp["id"],),
        )
        stats = metrics_for([run["id"] for run in exp["runs"]])
        for run in exp["runs"]:
            run["metrics"] = stats.get(run["id"], {})
        exp["expected_runs"] = exp["config"].get(
            "expected_runs", len(exp["questions"]) * exp["config"]["repetitions"] * 3
        )
        exp["missing_runs"] = max(0, exp["expected_runs"] - len(exp["runs"]))
        exp["summary"] = summarize(exp["runs"])
    return result


def prepare(pid, body):
    if not OFFLINE and not db.settings()["api_key"]:
        raise ValueError("请先配置模型 API")
    if not db.one("SELECT id FROM papers WHERE project_id=?", (pid,)):
        raise ValueError("请先导入文献")
    if any(not 5 <= len(q.strip()) <= 4000 for q in body.questions):
        raise ValueError("每个问题需5至4000字符")
    exp = db.ident()
    ids = []
    if body.comparison not in ("all", "memory"):
        raise ValueError("未知对照模式")
    strategies = ("multi", "memory") if body.comparison == "memory" else ("single", "multi", "memory")
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        settings_snapshot = db.settings(c)
        corpus = documents.freeze_corpus(pid, c, body.paper_ids)
        snapshots = {
            q: {
                "settings": settings_snapshot,
                "corpus": corpus,
                "sources": documents.initial_sources(corpus, q),
                "memories": engine.choose_memories(pid, q, connection=c),
            }
            for q in dict.fromkeys(body.questions)
        }
        if any(not snapshot["sources"] for snapshot in snapshots.values()):
            raise ValueError("请先导入文献")
        if not OFFLINE and not settings_snapshot["api_key"]:
            raise ValueError("请先配置模型 API")
        config = {
            "pipeline_version": 3,
            "evidence_policy": "同一冻结全文；单智能体使用初始片段，多智能体可定向补检索。属于整体系统对照，不是纯记忆消融。",
            "repetitions": body.repetitions,
            "model": settings_snapshot["model"],
            "max_calls": body.max_calls,
            "max_tokens": 200000,
            "expected_runs": len(body.questions) * body.repetitions * 3,
            "memory_policy": "开始时冻结已审核记忆；实验任务不写入新记忆",
        }
        config.update(
            offline=OFFLINE,
            comparison=body.comparison,
            strategies=list(strategies),
            expected_runs=len(body.questions) * body.repetitions * len(strategies),
            paper_ids=list(dict.fromkeys(s["paper_id"] for s in corpus)),
        )
        if body.comparison == "memory":
            config["evidence_policy"] = (
                "同一冻结全文、证据流程、模型与预算，仅比较是否注入已审核记忆；无可用记忆时不能评估记忆收益。"
            )
        c.execute(
            "INSERT INTO experiments VALUES(?,?,?,?,?,?)",
            (exp, pid, body.name, db.dumps(body.questions), db.dumps(config), time.time()),
        )
        for repeat in range(body.repetitions):
            for q in body.questions:
                for strategy in strategies:
                    tid = engine.create_task(
                        pid,
                        q,
                        strategy,
                        body.max_calls,
                        200000,
                        True,
                        connection=c,
                        frozen=snapshots[q],
                    )
                    ids.append(tid)
                    c.execute("INSERT INTO experiment_runs VALUES(?,?,?)", (exp, tid, repeat + 1))

    return exp, ids
