"""Structured, source-bound evidence and bounded issue repair workflow."""

import itertools
import re
from . import store as db

FIELDS = ["question", "method", "dataset", "model", "metric", "results", "limitations"]
LABELS = {
    "question": "研究问题",
    "method": "方法",
    "dataset": "数据集与任务",
    "model": "模型",
    "metric": "指标定义",
    "results": "结果",
    "limitations": "局限",
}


def constrain_pair(pair, papers):
    adjustments = [pair["rule_adjustment"]] if pair.get("rule_adjustment") else []
    for dimension in ("dataset", "model", "metric"):
        if any(papers[pid][dimension]["value"] == "未报告" for pid in (pair["left"], pair["right"])):
            if pair["dimensions"][dimension] != "信息不足":
                adjustments.append(dimension + "未报告，不能推定实验条件相同")
            pair["dimensions"][dimension] = "信息不足"
    values = []
    for pid in (pair["left"], pair["right"]):
        value = papers[pid]["model"]["value"]
        match = re.fullmatch(r"(?:演示)?模型\s*([A-Za-z0-9_.-]+)[。.]?", value.strip())
        values.append(match.group(1).rstrip(".") if match else None)
    if all(values):
        actual = "相同" if values[0] == values[1] else "不同"
        if pair["dimensions"]["model"] != actual:
            pair["dimensions"]["model"] = actual
            adjustments.append("模型标识由证据表确定性核对为" + actual)
    if "不同" in pair["dimensions"].values() and pair["judgment"] in ("可比较", "有限可比较"):
        pair["judgment"] = "不可直接比较"
        adjustments.append("核心实验条件存在差异")
    elif "信息不足" in pair["dimensions"].values() and pair["judgment"] == "可比较":
        pair["judgment"] = "信息不足"
        adjustments.append("核心实验条件未明确")
    # Same task/model/metric alone does not establish equivalent protocols.
    elif pair["judgment"] == "可比较":
        pair["judgment"] = "有限可比较"
        adjustments.append("仅核对三项核心条件，未证明对照组、训练资源和重复设置完全一致")
    pair["rule_adjustment"] = "；".join(adjustments)
    return pair


def validate_table(result, sources):
    lookup = {s["ref"]: s for s in sources}
    papers = {s["paper_id"] for s in sources}
    entries = result.get("papers", [])
    if (
        not isinstance(entries, list)
        or any(not isinstance(p, dict) or not isinstance(p.get("paper_id"), str) for p in entries)
        or {p.get("paper_id") for p in entries} != papers
        or len(entries) != len(papers)
    ):
        raise ValueError("证据表必须覆盖每篇已选文献且不能重复")
    for p in entries:
        original = next(s for s in sources if s["paper_id"] == p["paper_id"])
        p["title"] = original["paper_title"]
        for name in FIELDS:
            field = p.get(name)
            if (
                not isinstance(field, dict)
                or not isinstance(field.get("value"), str)
                or not field["value"].strip()
            ):
                raise ValueError("证据字段结构缺失：" + name)
            refs = field.get("evidence", [])
            if not isinstance(refs, list) or len(refs) > 2:
                raise ValueError("字段证据必须是最多两项的数组")
            field["evidence"] = refs
            if field["value"] == "未报告" and refs:
                raise ValueError("未报告字段不能附带肯定证据")
            if field["value"] != "未报告" and not refs:
                raise ValueError("非缺失字段必须提供原句证据")
            for e in refs:
                if (
                    not isinstance(e, dict)
                    or not isinstance(e.get("ref"), str)
                    or not isinstance(e.get("quote"), str)
                ):
                    raise ValueError("字段证据格式无效")
                source = lookup.get(e.get("ref"))
                quote = e.get("quote", "")
                if (
                    not source
                    or source["paper_id"] != p["paper_id"]
                    or not quote.strip()
                    or quote not in source["content"]
                ):
                    raise ValueError("字段引用原句未出现在该文献片段中")
    return result


def validate_matrix(result, table, sources, expected=None):
    if expected is None:
        expected = {
            frozenset((a["paper_id"], b["paper_id"]))
            for a, b in itertools.combinations(table["papers"], 2)
        }
    pairs = result.get("pairs")
    if not isinstance(pairs, list) or any(
        not isinstance(p, dict)
        or not isinstance(p.get("left"), str)
        or not isinstance(p.get("right"), str)
        for p in pairs
    ):
        raise ValueError("可比性矩阵格式无效")
    if len(pairs) != len(expected) or {frozenset((p["left"], p["right"])) for p in pairs} != expected:
        raise ValueError("可比性矩阵缺少文献对或含重复项")
    lookup = {s["ref"]: s["paper_id"] for s in sources}
    for p in pairs:
        if p.get("judgment") not in ("可比较", "有限可比较", "不可直接比较", "信息不足"):
            raise ValueError("可比性分类无效")
        dims = p.get("dimensions")
        if (
            not isinstance(dims, dict)
            or set(dims) != {"dataset", "model", "metric"}
            or any(v not in ("相同", "不同", "信息不足") for v in dims.values())
        ):
            raise ValueError("可比性维度不完整")
        refs = p.get("source_refs")
        if (
            not isinstance(refs, list)
            or any(not isinstance(r, str) or r not in lookup for r in refs)
            or {lookup[r] for r in refs} != {p["left"], p["right"]}
        ):
            raise ValueError("矩阵引用必须覆盖当前比较的两篇文献，不能引用其他文献")
        if not isinstance(p.get("reason"), str) or not p["reason"].strip():
            raise ValueError("矩阵缺少比较依据")
        p["rule_adjustment"] = ""
        constrain_pair(p, {x["paper_id"]: x for x in table["papers"]})
    return result


def validate_review(result, sources, prefix):
    if not isinstance(result.get("issues"), list):
        raise ValueError("复核结果缺少问题数组")
    valid = {s["ref"] for s in sources}
    for i, item in enumerate(result["issues"]):
        if not isinstance(item, dict) or item.get("severity") not in ("high", "medium", "low"):
            raise ValueError("复核严重度无效")
        for field in ("claim", "reason", "requested_fix"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError("复核问题缺少" + field)
        if not isinstance(item.get("source_refs"), list) or any(
            not isinstance(r, str) or r not in valid for r in item["source_refs"]
        ):
            raise ValueError("问题来源编号无效")
        item["id"] = f"{prefix}-{i+1:02d}"
    result.setdefault("passed_checks", [])
    result.setdefault("uncertain", [])
    for field in ("passed_checks", "uncertain"):
        if not isinstance(result[field], list) or any(
            not isinstance(x, str) or not x.strip() for x in result[field]
        ):
            raise ValueError("复核字段格式无效：" + field)
    return result


async def enrich(task_id, sources, context):
    from .engine import stage, call, json_result, BASE_SYSTEM

    async def extract():
        schema = {
            k: {
                "value": "中文归纳或未报告",
                "evidence": [{"ref": "S1", "quote": "逐字复制原文连续短句"}],
            }
            for k in FIELDS
        }
        prompt = (
            '输出结构化证据表JSON：{"papers":[{"paper_id":"原始ID",'
            + ",".join('"' + k + '":' + db.dumps(v) for k, v in schema.items())
            + "}]}。每篇文献一项，必须覆盖全部文献。每字段最多2条原句，quote逐字复制，不得改写、加省略号。没有资料写未报告且evidence为空。只根据当前片段，不推测全文。"
        )
        result = json_result(
            await call(task_id, "evidence_extract", BASE_SYSTEM + prompt, db.dumps(sources))
        )
        return validate_table(result, sources)

    table = await stage(task_id, "evidence_table", "证据分析 · 结构化字段与逐字原句校验", extract)

    async def compare():
        prompt = '根据证据表生成每两篇文献的实验可比性矩阵，仅输出JSON：{"pairs":[{"left":"paper_id","right":"paper_id","judgment":"可比较/有限可比较/不可直接比较/信息不足","dimensions":{"dataset":"相同/不同/信息不足","model":"相同/不同/信息不足","metric":"相同/不同/信息不足"},"reason":"限定结论并解释差异","source_refs":["S1"]}]}。必须覆盖全部无序文献对；source_refs必须包含两篇被比较文献各至少一个编号，不能引用其他文献。不同评价指标不可比较数值；同数据集模型指标也应核对实验条件。'
        result = json_result(
            await call(task_id, "comparability", BASE_SYSTEM + prompt, db.dumps(table))
        )
        return validate_matrix(result, table, sources)

    matrix = await stage(task_id, "comparison_matrix", "实验条件 · 文献两两可比性矩阵", compare)
    return table, matrix


async def repair(task_id, draft, sources, context, table, matrix):
    from .engine import stage, call, json_result, BASE_SYSTEM, checkpoint

    constraints = (
        "\n结构化证据：" + db.dumps(table) + "\n可比性矩阵：" + db.dumps(matrix) + "\n原文：" + context
    )
    schema = '{"issues":[{"severity":"high或medium或low","claim":"报告中有问题的原句","reason":"具体矛盾或缺失","requested_fix":"可验收的修改要求","source_refs":["S1"]}],"passed_checks":["已正确内容"],"uncertain":["尚无法判断事项"],"summary":"结论"}'

    async def inspect():
        result = json_result(
            await call(
                task_id,
                "issue_review",
                BASE_SYSTEM
                + " 复核报告内部一致性、证据支持和比较范围。仅实际需修改内容放issues，正确内容放passed_checks，不确定事项放uncertain。输出JSON："
                + schema,
                draft + constraints,
            )
        )
        return validate_review(result, sources, "R0")

    review = await stage(task_id, "issue_review", "验证者 · 编号问题与修改要求", inspect)
    report = draft
    rounds = []
    uncertain = list(review.get("uncertain", []))
    passed = list(review.get("passed_checks", []))
    for round_no in range(1, 3):
        if not review["issues"]:
            break
        pending = review["issues"]
        before = report

        async def revise():
            return await call(
                task_id,
                f"targeted_revision_{round_no}",
                BASE_SYSTEM
                + " 按编号逐项定向修订，保留正确内容，不扩大不可比范围。只输出完整Markdown报告；仅当来源含合成资料时标注合成，真实资料不得误标为合成。",
                f"报告：{before}\n待修问题：{db.dumps(pending)}" + constraints,
            )

        report = await stage(
            task_id, f"revision_{round_no}", f"修订者 · 第{round_no}轮定向修订", revise
        )

        async def accept():
            prompt = (
                '对每个原问题逐项验收，不得漏项。每项issue_id必须照抄；status为resolved/unresolved/uncertain。仅实际新问题放new_issues，正确内容不要当问题。输出JSON：{"checks":[{"issue_id":"R0-01","status":"resolved","reason":"修订前后证据说明","quote":"修订后报告中的连续原句"}],"new_issues":'
                + schema.split('"issues":', 1)[1].split(',"passed_checks"', 1)[0]
                + ',"summary":"总结"}。resolved必须有修订后逐字原句作为证据。'
            )
            result = json_result(
                await call(
                    task_id,
                    f"acceptance_{round_no}",
                    BASE_SYSTEM + prompt,
                    f"原问题：{db.dumps(pending)}\n修订后：{report}" + constraints,
                )
            )
            checks = result.get("checks", [])
            if (
                not isinstance(checks, list)
                or any(
                    not isinstance(c, dict) or not isinstance(c.get("issue_id"), str) for c in checks
                )
                or len(checks) != len(pending)
                or {c.get("issue_id") for c in checks} != {i["id"] for i in pending}
            ):
                raise ValueError("修复验收漏项或问题编号不匹配")
            for c in checks:
                if c.get("status") not in ("resolved", "unresolved", "uncertain"):
                    raise ValueError("验收状态无效")
                if not isinstance(c.get("reason"), str) or not c["reason"].strip():
                    raise ValueError("验收缺少说明")
                if c["status"] == "resolved" and (
                    not isinstance(c.get("quote"), str)
                    or not c["quote"].strip()
                    or c["quote"] not in report
                ):
                    c["status"] = "uncertain"
                    c["reason"] = "验收引用原句未命中最终报告，转人工确认。"
            validate_review({"issues": result.get("new_issues", [])}, sources, f"R{round_no}")
            return result

        acceptance = await stage(
            task_id, f"acceptance_{round_no}", f"验证者 · 第{round_no}轮逐项修复验收", accept
        )
        unresolved = {c["issue_id"] for c in acceptance["checks"] if c["status"] != "resolved"}
        review = {
            "issues": [i for i in pending if i["id"] in unresolved] + acceptance.get("new_issues", []),
            "summary": acceptance.get("summary", ""),
            "uncertain": uncertain,
            "passed_checks": passed,
        }
        rounds.append({"round": round_no, "issues": pending, "acceptance": acceptance})
        checkpoint(task_id, "repair_rounds", rounds)
        checkpoint(task_id, "final_review", review)
    checkpoint(task_id, "repair_rounds", rounds)
    checkpoint(task_id, "final_review", review)
    checkpoint(task_id, "report", report)
    return report
