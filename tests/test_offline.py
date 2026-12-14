"""Integration tests for the local server with no paid provider."""

from contextlib import contextmanager
import os
import socket
import subprocess
import sys
import time
import httpx
import pytest
from app.store import ROOT
from app.lifecycle import service_lock


def test_single_owner_releases_on_exit(tmp_path):
    with service_lock(tmp_path):
        with pytest.raises(RuntimeError):
            with service_lock(tmp_path):
                pytest.fail("A second service acquired the same directory")
    with service_lock(tmp_path):
        assert (tmp_path / "service.lock").exists()


@contextmanager
def offline_server(folder):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, SCHOLAR_DATA_DIR=str(folder), SCHOLAR_API_KEY="ignored-demo-value")
    env.pop("SCHOLAR_TEST_ROOT", None)
    log = folder / "launch.log"
    with log.open("ab") as stream, httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/", trust_env=False
    ) as c:
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "launch.py", "--demo", "--no-browser", "--port", str(port)],
            env=env,
            cwd=ROOT,
            stdout=stream,
            stderr=stream,
        )
        try:
            deadline = time.monotonic() + 25
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    if c.get("health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.15)
            else:
                pytest.fail(log.read_text("utf8", errors="replace")[-1600:])
            yield c
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


def wait_for_task(client, tid):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        detail = client.get("tasks/" + tid).raise_for_status().json()
        if detail["status"] not in ("queued", "running"):
            assert detail["status"] == "completed", detail["error"]
            return detail
        time.sleep(0.15)
    pytest.fail("Task timed out")


def test_isolated_demo_round_trip(tmp_path):
    with offline_server(tmp_path) as c:
        health = c.get("health").json()
        schema = c.get(c.base_url.join("/openapi.json")).raise_for_status().json()
        assert schema["info"]["version"] == health["version"]
        assert "/api/projects/{pid}/experiments" in schema["paths"]
        assert health["offline"] and not health["model_configured"]
        assert c.post("settings/test").status_code == 403
        assert c.post("news/refresh").status_code == 403
        assert c.post("news/tick").status_code == 403
        assert not c.get("news").json()["runs"]
        pid = c.post("demo").raise_for_status().json()["id"]
        base = "projects/" + pid
        assert (
            c.post(base + "/papers", json={"filename": "a.txt", "content": "private"}).status_code
            == 403
        )
        question = "比较记忆方法的适用条件和局限"
        tid = c.post(base + "/tasks", json={"question": question}).raise_for_status().json()["id"]
        detail = wait_for_task(c, tid)
        cp = detail["checkpoint"]
        assert len(cp["comparison_matrix"]["pairs"]) == 10
        assert len(cp["evidence_table"]["papers"]) == 5
        assert cp["acceptance_1"]["checks"][0]["status"] == "resolved"
        assert cp["citation_check"]["valid_number_rate"] == 1
        assert detail["metrics"]["calls"] == 0 and detail["config"]["offline"]
        memory = c.get(base + "/memories").json()[0]
        c.put("memories/" + memory["id"], json={"status": "approved"}).raise_for_status()
        eid = (
            c.post(
                base + "/experiments",
                json={"questions": [question], "comparison": "memory", "name": "记忆对照"},
            )
            .raise_for_status()
            .json()["id"]
        )
        path = "experiments/" + eid + "/export"
        for task in c.get(path).json()["runs"]:
            wait_for_task(c, task["id"])
        runs = c.get(path).json()["runs"]
        assert {t["strategy"]: t["metrics"]["memory_count"] for t in runs} == {"multi": 0, "memory": 1}
        assert all(t["metrics"]["calls"] == 0 for t in runs)
    assert not (tmp_path / "scholar.db").exists()
    assert (tmp_path / "offline-demo" / "scholar.db").exists()
    with offline_server(tmp_path) as c:
        report = c.get(f"tasks/{tid}/export?version=1").raise_for_status().text
        assert "离线规则演示" in report and "[S1]" in report and "R0-01" in report
        assert not c.get("news").json()["runs"]


def test_demo_matrix_uses_reported_metric_in_both_orders():
    from app.documents import DEMO_PAPERS
    from app.offline import extract, matrix

    sources = [
        {"paper_id": i, "content": body, "ref": f"S{i}"}
        for i, (_, _, body) in enumerate(DEMO_PAPERS, 1)
    ]
    papers = [extract([s])["papers"][0] for s in sources]
    assert [p["metric"]["value"] for p in papers] == [
        "完成率", "完成率", "完成率", "成功率", "引用准确率"
    ]
    pairs = matrix({
        "papers": papers,
        "available_refs": sources,
        "requested_pairs": [{"left": a, "right": b} for a, b in [(1, 2), (2, 1), (2, 3)]],
    })["pairs"]
    assert pairs[0]["dimensions"] == pairs[1]["dimensions"]
    assert [p["judgment"] for p in pairs] == ["有限可比较", "有限可比较", "不可直接比较"]


def test_standalone_demo_matches_offline_evidence():
    import json
    import re
    from app.documents import DEMO_PAPERS
    from app.offline import LIMIT

    html = (ROOT / "Demo.html").read_text(encoding="utf-8")
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)[1])
    assert len(data["rows"]) == len(DEMO_PAPERS)
    for row, (_, title, body) in zip(data["rows"], DEMO_PAPERS):
        assert row["title"] == title and body in row["body"]
        assert row["results"] in row["body"] and row["results"] in data["report"]
    assert len({tuple(sorted((p["a"], p["b"]))) for p in data["pairs"]}) == 10
    assert data["fix"]["quote"] == LIMIT and LIMIT in data["report"]
