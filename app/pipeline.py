"""V3: frozen corpus, validated per-paper checkpoints and bounded repair."""

import copy
import itertools
import json
from . import store as db
from .documents import rank_chunks
from .evidence import FIELDS, LABELS, validate_table, validate_matrix

VERSION = "3.0"
FIELD_QUERIES = {
    "question": "研究问题 objective research question motivation",
    "method": "方法 method approach architecture algorithm",
    "dataset": "数据集 样本 实验设置 dataset benchmark samples tasks experiment",
    "model": "模型 参数 实验设置 model backbone parameters implementation",
    "metric": "指标 评价 准确率 metric evaluation accuracy definition",
    "results": "结果 实验 表格 results performance table ablation",
    "limitations": "局限 限制 limitations discussion future work",
}


def source_context(sources):
    return "\n\n".join(
        f"[{s['ref']}] {s['paper_title']} | 页码:{s.get('page') or '无'} | 合成:{s.get('synthetic',False)}\n{s['content']}"
        for s in sources
    )


def read_checkpoint(tid):
    return json.loads(db.one("SELECT checkpoint FROM tasks WHERE id=?", (tid,))["checkpoint"])


async def structured(tid, key, prompt, user, validator):
    """At most one output repair per stage execution, including after resume."""
    from .engine import call, json_result, OutputError, checkpoint, BASE_SYSTEM

    raw = ""
    error = None
    for attempt in range(2):
        actual_prompt = (
            prompt
            if attempt == 0
            else prompt
            + "\n上次输出校验失败，请修复。错误："
            + str(error)
            + "\n只输出完整JSON，缩短文字但不得遗漏项或编造证据。"
        )
        actual_user = user if attempt == 0 else user + "\n上次无效输出：" + raw[:18000]
        try:
            raw = await call(
                tid, key + ("_repair" if attempt else ""), BASE_SYSTEM + actual_prompt, actual_user
            )
        except OutputError as exc:
            if exc.status not in ("empty", "truncated"):
                raise
            error = exc
        else:
            try:
                return validator(json_result(raw))
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                error = exc
        audit = read_checkpoint(tid).get("validation_failures", [])
        audit.append({"stage": key, "attempt": attempt + 1, "error": str(error)[:300]})
        checkpoint(tid, "validation_failures", audit)
    raise ValueError(f"{key}：一次修复后仍未通过校验：{error}")


def supplemental_chunks(chunks, used, missing):
    remaining = [s for s in chunks if s["ref"] not in used]
    selected = []
    buckets = [rank_chunks(remaining, FIELD_QUERIES[k], 3) for k in missing]
    for i in range(3):
        for bucket in buckets:
            if i < len(bucket) and bucket[i]["ref"] not in {s["ref"] for s in selected}:
                selected.append(bucket[i])
            if len(selected) >= 6:
                return selected
    return selected


def paper_prompt():
    schema = {
        k: {"value": "中文归纳或未报告", "evidence": [{"ref": "S1", "quote": "逐字原句"}]}
        for k in FIELDS
    }
    return (
        "输出结构化证据表JSON："
        + db.dumps({"papers": [{"paper_id": "输入中的原始ID", **schema}]})
        + "。仅当前一篇文献，每个字段最多2条证据，value最多180字符，quote最多180字符且必须是原文连续短句。不确定或当前片段未找到写未报告和空evidence；不推断全文。"
    )


def validate_bounded_table(result, sources):
    result = validate_table(result, sources)
    for p in result["papers"]:
        for k in FIELDS:
            if len(p[k]["value"]) > 180 or any(len(e["quote"]) > 180 for e in p[k]["evidence"]):
                raise ValueError("字段和证据原句均需不超过180字符")
    return result


def report_material(table, matrix, sources):
    """Keep full snapshots for export, only bounded quotes in report prompts."""
    lookup = {s["ref"]: s for s in sources}
    quotes = {}
    compact = []
    for p in table["papers"]:
        compact.append({"paper_id": p["paper_id"], "title": p["title"], **{k: p[k] for k in FIELDS}})
        for k in FIELDS:
            for e in p[k]["evidence"]:
                quotes.setdefault(e["ref"], set()).add(e["quote"])
    context = "\n".join(
        f"[{ref}] {lookup[ref]['paper_title']} | 合成:{lookup[ref]['synthetic']}\n"
        + "\n".join(sorted(q))
        for ref, q in quotes.items()
    )
    for p in table["papers"]:
        if not any(s["paper_id"] == p["paper_id"] and s["ref"] in quotes for s in sources):
            s = next(s for s in sources if s["paper_id"] == p["paper_id"])
            context += (
                f"\n[{s['ref']}] {s['paper_title']} | 合成:{s['synthetic']}\n{s['content'][:300]}"
            )
    return {"papers": compact}, matrix, context


async def enrich_v3(tid):
    from .engine import stage, checkpoint, check, BudgetExceeded, Stopped, safe_error

    task = check(tid)
    cp = read_checkpoint(tid)
    if json.loads(task["config"]).get("evidence_version") != VERSION:
        raise ValueError("处理版本不匹配，请创建新任务；历史产物不会被覆盖。")
    corpus = json.loads(db.one("SELECT value FROM task_corpus WHERE task_id=?", (tid,))["value"])
    grouped = {}
    for s in corpus:
        grouped.setdefault(s["paper_id"], []).append(s)
    progress = cp.get(
        "evidence_progress", {"version": VERSION, "papers": {}, "total": len(grouped), "completed": 0}
    )
    table_entries = []
    used_sources = {}
    failures = []
    for pid, chunks in grouped.items():
        check(tid)
        initial = rank_chunks(chunks, task["question"], 2)
        info = {
            "title": chunks[0]["paper_title"],
            "status": "running",
            "total_chunks": len(chunks),
            "checked_chunks": 0,
            "supplement_rounds": 0,
            "fields": {},
            "error": "",
        }
        progress["papers"][pid] = info
        checkpoint(tid, "evidence_progress", progress)
        try:

            async def extract():
                return await structured(
                    tid,
                    "evidence_extract_" + pid,
                    paper_prompt(),
                    db.dumps(initial),
                    lambda r: validate_bounded_table(r, initial),
                )

            first = await stage(
                tid, "paper_initial_" + pid, "逐篇证据 · " + chunks[0]["paper_title"], extract
            )
            entry = copy.deepcopy(first["papers"][0])
            used = list(initial)
            missing = [k for k in FIELDS if entry[k]["value"] == "未报告"]
            info["fields"] = {k: "found" if k not in missing else "not_found_initial" for k in FIELDS}
            info["checked_chunks"] = len(used)
            checkpoint(tid, "evidence_progress", progress)
            extra = supplemental_chunks(chunks, {s["ref"] for s in used}, missing) if missing else []
            if extra:
                used += extra
                info["supplement_rounds"] = 1

                async def supplement():
                    prompt = (
                        paper_prompt()
                        + "\n本次是定向补检索。优先补充："
                        + ",".join(LABELS[k] for k in missing)
                        + "。输出全部字段；已有内容可引用本次原文重新核验。"
                    )
                    return await structured(
                        tid,
                        "evidence_supplement_" + pid,
                        prompt,
                        db.dumps(used),
                        lambda r: validate_bounded_table(r, used),
                    )

                supplemented = await stage(
                    tid,
                    "paper_supplement_" + pid,
                    "缺失字段补检索 · " + chunks[0]["paper_title"],
                    supplement,
                )
                for k in missing:
                    entry[k] = copy.deepcopy(supplemented["papers"][0][k])
            for k in FIELDS:
                entry[k]["status"] = "found" if entry[k]["value"] != "未报告" else "not_found_checked"
            info.update(
                status="completed",
                checked_chunks=len(used),
                fields={k: entry[k]["status"] for k in FIELDS},
            )
            entry["coverage"] = {
                **info,
                "checked_refs": [s["ref"] for s in used],
                "note": "只说明已检查片段范围，不代表论文全文未报告；片段覆盖率不是事实正确率。",
            }
            checkpoint(tid, "paper_final_" + pid, entry)
            table_entries.append(entry)
            used_sources.update({s["ref"]: s for s in used})
        except (BudgetExceeded, Stopped) as exc:
            info.update(status="interrupted", error=safe_error(exc))
            checkpoint(tid, "evidence_progress", progress)
            raise
        except Exception as exc:
            info.update(status="failed", error=safe_error(exc))
            failures.append(pid)
        progress["completed"] = sum(p["status"] == "completed" for p in progress["papers"].values())
        checkpoint(tid, "evidence_progress", progress)
    if failures:
        raise ValueError(
            f"{len(failures)} 篇文献抽取失败；已完成文献检查点保留，恢复时只重新执行未完成步骤。"
        )
    sources = list(used_sources.values())
    table = validate_table({"papers": table_entries, "version": VERSION}, sources)
    checkpoint(tid, "sources", sources)
    checkpoint(tid, "evidence_table", table)
    combinations = list(itertools.combinations(table_entries, 2))
    pairs = []
    for start in range(0, len(combinations), 4):
        batch = combinations[start : start + 4]
        expected = {frozenset((a["paper_id"], b["paper_id"])) for a, b in batch}
        selected = {p["paper_id"]: p for pair in batch for p in pair}
        batch_table = {"papers": list(selected.values())}
        refs = [s for s in sources if s["paper_id"] in selected]

        async def compare():
            prompt = '生成可比性矩阵JSON：{"pairs":[{"left":"ID","right":"ID","judgment":"可比较/有限可比较/不可直接比较/信息不足","dimensions":{"dataset":"相同/不同/信息不足","model":"相同/不同/信息不足","metric":"相同/不同/信息不足"},"reason":"不超过180字的依据","source_refs":["S1","S2"]}]}。只覆盖指定文献对，引用必须来自两篇被比较文献；缺失字段不能推断相同。'
            payload = {
                "requested_pairs": [{"left": a["paper_id"], "right": b["paper_id"]} for a, b in batch],
                "papers": batch_table["papers"],
                "available_refs": [{"ref": s["ref"], "paper_id": s["paper_id"]} for s in refs],
            }

            def validate(result):
                result = validate_matrix(result, batch_table, refs, expected=expected)
                if any(len(p["reason"]) > 180 for p in result["pairs"]):
                    raise ValueError("比较依据超过180字符")
                return result

            return await structured(
                tid, f"comparability_batch_{start//4+1}", prompt, db.dumps(payload), validate
            )

        result = await stage(
            tid, f"comparison_batch_{start//4+1}", f"条件比较 · 批次 {start//4+1}", compare
        )
        pairs.extend(result["pairs"])
        checkpoint(
            tid,
            "comparison_progress",
            {"completed_pairs": len(pairs), "total_pairs": len(combinations), "batch_size": 4},
        )
    matrix = validate_matrix({"pairs": pairs, "version": VERSION}, table, sources)
    checkpoint(tid, "comparison_matrix", matrix)
    checkpoint(
        tid,
        "comparison_progress",
        {"completed_pairs": len(pairs), "total_pairs": len(combinations), "batch_size": 4},
    )
    return table, matrix, sources
