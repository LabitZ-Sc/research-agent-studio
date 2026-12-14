"""Read task quality and costs together, without loading full checkpoints in Python."""

import json
from . import store as db


def metrics_for(ids):
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    with db.connect() as c:
        c.execute("BEGIN")
        # One consistent read across reviews, checkpoints and cost accounting.
        result = {}
        for row in c.execute(
            f"""
            SELECT id,json_extract(checkpoint,'$.citation_check') AS citations,
                   json_array_length(checkpoint,'$.memory_snapshot') AS memories,
                   json_extract(config,'$.offline') AS offline
            FROM tasks WHERE id IN ({marks})""",
            ids,
        ):
            result[row["id"]] = dict(
                calls=0,
                input_tokens=0,
                output_tokens=0,
                api_seconds=0.0,
                estimated_cost=0.0,
                unknown_usage_calls=0,
                usage_complete=True,
                call_status_counts=dict.fromkeys(
                    ("success", "failed", "empty", "truncated", "cancelled", "legacy"), 0
                ),
                citation_check=json.loads(row["citations"] or "{}"),
                memory_count=row["memories"] or 0,
                human_review=None,
                offline=bool(row["offline"]),
            )
        for row in c.execute(
            f"""SELECT task_id,status,count(*) AS calls,
            sum(prompt_tokens) AS input_tokens,sum(completion_tokens) AS output_tokens,
            sum(elapsed) AS api_seconds,sum(estimated_cost) AS estimated_cost,
            sum(usage_known=0) AS unknown_usage_calls
            FROM calls WHERE task_id IN ({marks}) GROUP BY task_id,status""",
            ids,
        ):
            stats = result[row["task_id"]]
            for field in (
                "calls",
                "input_tokens",
                "output_tokens",
                "api_seconds",
                "estimated_cost",
                "unknown_usage_calls",
            ):
                stats[field] += row[field] or 0
            stats["call_status_counts"][row["status"]] = row["calls"]
            stats["usage_complete"] = stats["unknown_usage_calls"] == 0
        for row in c.execute(f"SELECT * FROM reviews WHERE task_id IN ({marks})", ids):
            result[row["task_id"]]["human_review"] = dict(row)
    return result


def metrics(task_id):
    return metrics_for([task_id]).get(task_id, {})


def summarize(runs):
    result = []
    for strategy in ("single", "multi", "memory"):
        rows = [r for r in runs if r["strategy"] == strategy]
        if not rows:
            continue
        finished = [r for r in rows if r["status"] in ("completed", "needs_review")]
        rated = [r["metrics"]["human_review"] for r in finished if r["metrics"]["human_review"]]
        result.append(
            {
                "strategy": strategy,
                "runs": len(rows),
                "finished": len(finished),
                "failed": sum(r["status"] == "failed" for r in rows),
                "rated": len(rated),
                "mean_correctness": (
                    sum(x["correctness"] for x in rated) / len(rated) if rated else None
                ),
                "mean_coverage": sum(x["coverage"] for x in rated) / len(rated) if rated else None,
                "total_calls": sum(r["metrics"]["calls"] for r in rows),
                "total_tokens": sum(
                    r["metrics"]["input_tokens"] + r["metrics"]["output_tokens"] for r in rows
                ),
                "unknown_usage_calls": sum(r["metrics"]["unknown_usage_calls"] for r in rows),
                "mean_api_seconds": sum(r["metrics"]["api_seconds"] for r in rows) / len(rows),
                "memory_runs": sum(r["metrics"]["memory_count"] > 0 for r in rows),
            }
        )
    return result
