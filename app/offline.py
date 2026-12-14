"""Deterministic offline workflow. Only use explicitly marked synthetic documents."""

import json
import re
from . import store as db

MODEL = "离线演示 · 规则与模板"
LIMIT = "实验条件或评价口径尚未对齐，不能据此对不同方法进行统一排名。"
FIELDS = {
    "question": "研究问题",
    "method": "方法",
    "dataset": "实验设置",
    "model": "模型",
    "metric": "指标",
    "results": "结果",
    "limitations": "局限",
}


def extract(sources):
    paper = {"paper_id": sources[0]["paper_id"]}
    for key, label in FIELDS.items():
        field = {"value": "未报告", "evidence": []}
        pattern = {
            "model": r"模型[A-Z]\b|模型[A-Z](?=[，。、；和的与])",
            "metric": r"(?m)^结果：[^。\n]*?(引用准确率|完成率|成功率)",
        }.get(key, rf"(?m)^{label}：(.+)")
        for source in sources:
            found = re.search(pattern, source["content"])
            if found:
                quote = found.group(1 if key == "metric" else 0)[:180]
                field = {
                    "value": (found.group(1) if found.lastindex else quote)[:180],
                    "evidence": [{"ref": source["ref"], "quote": quote}],
                }
                break
        paper[key] = field
    return {"papers": [paper]}


def matrix(payload):
    papers = {p["paper_id"]: p for p in payload["papers"]}
    refs = {s["paper_id"]: s["ref"] for s in payload["available_refs"]}
    pairs = []
    for pair in payload["requested_pairs"]:
        left, right = pair["left"], pair["right"]
        dims = {}
        for key in ("dataset", "model", "metric"):
            a, b = [papers[pid][key]["value"] for pid in (left, right)]
            if "未报告" in (a, b):
                value = "信息不足"
            elif a == b:
                value = "相同"
            elif key == "dataset":
                shared = "60个" in a and "60个" in b and "相同的60个" in (a + b)
                value = "相同" if shared else "信息不足"
            else:
                value = "不同"
            dims[key] = value
        judgment = (
            "不可直接比较"
            if "不同" in dims.values()
            else ("信息不足" if "信息不足" in dims.values() else "有限可比较")
        )
        pairs.append(
            dict(
                **pair,
                dimensions=dims,
                judgment=judgment,
                source_refs=[refs[left], refs[right]],
                reason=f"任务样本{dims['dataset']}，模型{dims['model']}，评价指标{dims['metric']}。需另行核对评测协议。",
            )
        )
    return {"pairs": pairs}


def respond(task, stage, user):
    cp = json.loads(task["checkpoint"])
    sources = cp["sources"]
    if not sources or not all(s["synthetic"] for s in sources):
        raise ValueError("离线演示仅支持内置合成材料")
    if stage.startswith("evidence_"):
        return db.dumps(extract(json.loads(user)))
    if stage.startswith("comparability_batch_"):
        return db.dumps(matrix(json.loads(user)))
    refs = [s["ref"] for s in sources]
    if stage == "plan":
        return db.dumps(
            {
                "objective": task["question"],
                "subtasks": [
                    {"focus": focus, "source_refs": refs}
                    for focus in ("比较记忆的保存与检索方法", "检查实验条件及结论边界")
                ],
                "success_criteria": ["逐条核对证据", "限定可比范围"],
            }
        )
    entries = cp.get("evidence_table", {}).get("papers") or [extract([s])["papers"][0] for s in sources]

    def section(key):
        lines = []
        for p in entries:
            field = p[key]
            if field["evidence"]:
                lines.append(f"- {field['value']} [{field['evidence'][0]['ref']}]")
        return "\n".join(lines) or "当前材料未提供可提取的信息。"

    if stage.startswith("analyst_"):
        return section("method" if stage == "analyst_0" else "limitations")
    if stage in ("synthesize", "single"):
        report = (
            "# 记忆方法与实验条件\n\n离线规则演示，全部材料与数值均为合成示例。\n\n"
            "## 方法比较\n"
            + cp.get("analysis_0", section("method"))
            + "\n## 实验结果\n"
            + section("results")
            + "\n## 适用边界\n"
            + cp.get("analysis_1", section("limitations"))
        )
        if cp["memory_snapshot"]:
            report += "\n\n本次已加载审核过的流程经验，按样本、模型和指标核对比较条件。"
        return report + ("\n\n" + LIMIT if stage == "single" else "")
    if stage == "issue_review":
        return db.dumps(
            {
                "issues": [
                    {
                        "severity": "medium",
                        "claim": "适用边界",
                        "reason": "未明确说明跨实验排名的限制",
                        "requested_fix": "补充比较条件与排名限制",
                        "source_refs": refs,
                    }
                ],
                "passed_checks": ["材料已标识为合成示例"],
                "uncertain": [],
            }
        )
    if stage == "targeted_revision_1":
        return cp["draft"] + "\n\n## 比较结论\n" + LIMIT
    if stage == "acceptance_1":
        return db.dumps(
            {
                "checks": [
                    {
                        "issue_id": i["id"],
                        "status": "resolved" if LIMIT in cp["revision_1"] else "unresolved",
                        "reason": "核对报告中的比较条件说明",
                        "quote": LIMIT,
                    }
                    for i in cp["issue_review"]["issues"]
                ],
                "new_issues": [],
                "summary": "已检查比较结论段落。",
            }
        )
    raise ValueError("离线演示不支持该步骤")
