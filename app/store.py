import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager, closing
from pathlib import Path
from .runtime import OFFLINE

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SCHOLAR_DATA_DIR", ROOT / "data"))
if OFFLINE:
    DATA = DATA / "offline-demo"
DB = DATA / "scholar.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT, role TEXT CHECK(role IN ('admin','researcher')));
CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, owner_id TEXT REFERENCES users(id), name TEXT, description TEXT, demo INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS papers(id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, title TEXT, filename TEXT, digest TEXT, synthetic INTEGER DEFAULT 0, created REAL, UNIQUE(project_id,digest));
CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, paper_id TEXT REFERENCES papers(id) ON DELETE CASCADE, ordinal INTEGER, page INTEGER, content TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, question TEXT, strategy TEXT, status TEXT, config TEXT, checkpoint TEXT, report TEXT DEFAULT '', error TEXT DEFAULT '', cancel INTEGER DEFAULT 0, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS steps(id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, stage TEXT, label TEXT, status TEXT, output TEXT, error TEXT, started REAL, ended REAL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, kind TEXT, message TEXT, created REAL);
CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, stage TEXT, model TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, elapsed REAL, estimated_cost REAL, created REAL);
CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, kind TEXT, title TEXT, content TEXT, status TEXT, evidence TEXT, uses INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS task_memories(task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE, PRIMARY KEY(task_id,memory_id));
CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, name TEXT, questions TEXT, config TEXT, created REAL);
CREATE TABLE IF NOT EXISTS experiment_runs(experiment_id TEXT REFERENCES experiments(id) ON DELETE CASCADE, task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, repetition INTEGER, PRIMARY KEY(experiment_id,task_id));
CREATE TABLE IF NOT EXISTS reviews(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, correctness INTEGER, coverage INTEGER, note TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS task_corpus(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS report_versions(task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE, version INTEGER, content TEXT NOT NULL, author TEXT NOT NULL, note TEXT NOT NULL, citation_check TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'pending', created REAL NOT NULL, PRIMARY KEY(task_id,version));
CREATE TABLE IF NOT EXISTS issue_decisions(task_id TEXT, version INTEGER, issue_id TEXT, decision TEXT NOT NULL, note TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(task_id,version,issue_id), FOREIGN KEY(task_id,version) REFERENCES report_versions(task_id,version) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS version_reviews(task_id TEXT, version INTEGER, correctness INTEGER, coverage INTEGER, note TEXT, updated REAL, PRIMARY KEY(task_id,version), FOREIGN KEY(task_id,version) REFERENCES report_versions(task_id,version) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS chunks_paper ON chunks(paper_id);
CREATE INDEX IF NOT EXISTS tasks_project ON tasks(project_id,created DESC);
CREATE INDEX IF NOT EXISTS memories_project ON memories(project_id,status,created DESC);
CREATE INDEX IF NOT EXISTS experiments_project ON experiments(project_id,created DESC);
CREATE INDEX IF NOT EXISTS steps_task ON steps(task_id);
CREATE INDEX IF NOT EXISTS events_task ON events(task_id);
CREATE TABLE IF NOT EXISTS news_settings(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS news_papers(id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL, first_seen REAL NOT NULL, last_seen REAL NOT NULL, starred INTEGER NOT NULL DEFAULT 0, is_read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS news_runs(id TEXT PRIMARY KEY, day TEXT NOT NULL, trigger TEXT NOT NULL, status TEXT NOT NULL, started REAL NOT NULL, ended REAL, result TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS news_changes(run_id TEXT REFERENCES news_runs(id) ON DELETE CASCADE, paper_id TEXT REFERENCES news_papers(id), kind TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(run_id,paper_id));
CREATE INDEX IF NOT EXISTS news_runs_day ON news_runs(day,started);
CREATE INDEX IF NOT EXISTS news_history ON news_runs(started DESC);
CREATE TABLE IF NOT EXISTS paper_sources(paper_id TEXT PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, source_id TEXT NOT NULL, version INTEGER NOT NULL, metadata TEXT NOT NULL, imported REAL NOT NULL, UNIQUE(project_id,source_id,version));
"""

# Schema creation runs once per process, on first use. Importing this module no
# longer writes to disk, so a stray `import app.store` cannot migrate (or mark
# running tasks as interrupted in) the real data directory.
_lock = threading.Lock()
_ready = False
_backup_lock = threading.Lock()


def ident():
    return uuid.uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def _migrate(c):
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.execute("INSERT OR IGNORE INTO users VALUES('local','本地研究者','admin')")
    columns = {r[1] for r in c.execute("PRAGMA table_info(calls)")}
    for name, definition in [
        ("status", "TEXT DEFAULT 'legacy'"),
        ("error", "TEXT DEFAULT ''"),
        ("usage_known", "INTEGER DEFAULT 0"),
    ]:
        if name not in columns:
            c.execute(f"ALTER TABLE calls ADD COLUMN {name} {definition}")
    c.execute("CREATE INDEX IF NOT EXISTS calls_task ON calls(task_id,status)")
    if not c.execute("SELECT 1 FROM settings").fetchone():
        value = {
            "base_url": "https://api.deepseek.com",
            "api_key": "",
            "model": "deepseek-chat",
            "timeout": 120,
            "input_price": 0.0,
            "output_price": 0.0,
            "proxy": "",
        }
        c.execute("INSERT INTO settings VALUES(1,?)", (dumps(value),))
    from .engine import validate_citations

    for t in c.execute(
        "SELECT id,report,checkpoint,updated FROM tasks WHERE report<>'' AND NOT EXISTS(SELECT 1 FROM report_versions v WHERE v.task_id=tasks.id)"
    ).fetchall():
        cp = json.loads(t["checkpoint"])
        c.execute(
            "INSERT INTO report_versions VALUES(?,?,?,?,?,?,?,?)",
            (
                t["id"],
                1,
                t["report"],
                "model",
                "原始模型报告",
                dumps(validate_citations(t["report"], cp.get("sources", []))),
                "pending",
                t["updated"],
            ),
        )
    c.execute(
        "INSERT OR IGNORE INTO version_reviews SELECT r.task_id,1,r.correctness,r.coverage,r.note,r.updated FROM reviews r JOIN report_versions v ON v.task_id=r.task_id AND v.version=1"
    )


def initialize():
    """Create or migrate the database exactly once per process."""
    global _ready
    if "pytest" in sys.modules:
        test_root = os.environ.get("SCHOLAR_TEST_ROOT")
        if (
            not test_root
            or DATA.resolve() != Path(test_root).resolve()
            or DATA.resolve() == (ROOT / "data").resolve()
        ):
            raise RuntimeError("测试必须使用独立的 SCHOLAR_TEST_ROOT 数据目录")
    if _ready:
        return
    with _lock:
        if _ready:
            return
        DATA.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            _migrate(c)
            saved = json.loads(c.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])
            if saved.get("api_key"):
                from .credentials import save

                save(DATA, saved["api_key"])
                c.execute("PRAGMA secure_delete=ON")
                saved["api_key"] = ""
                c.execute("UPDATE settings SET value=? WHERE id=1", (dumps(saved),))
            c.commit()
        finally:
            c.close()
        _ready = True


@contextmanager
def connect():
    initialize()
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def rows(sql, args=()):
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def one(sql, args=()):
    result = rows(sql, args)
    return result[0] if result else None


def execute(sql, args=()):
    with connect() as c:
        c.execute(sql, args)


def settings(connection=None):
    if OFFLINE:
        from .offline import MODEL

        return dict(
            base_url="", model=MODEL, api_key="", timeout=120, input_price=0, output_price=0, proxy=""
        )
    from .credentials import read

    row = (
        connection.execute("SELECT value FROM settings WHERE id=1").fetchone()
        if connection
        else one("SELECT value FROM settings WHERE id=1")
    )
    result = json.loads(row["value"])
    result["api_key"] = read(DATA)
    return result


def backup(force=False):
    """SQLite online backup is consistent even with WAL; never copy a live DB file."""
    initialize()
    with _backup_lock:
        folder = DATA / "backups"
        folder.mkdir(exist_ok=True)
        existing = sorted(folder.glob("scholar-*.db"), key=lambda p: p.stat().st_mtime)
        if not force and existing and time.time() - existing[-1].stat().st_mtime < 3600:
            return existing[-1].name
        name = "scholar-" + time.strftime("%Y%m%d-%H%M%S") + "-" + ident()[:8] + ".db"
        target = folder / name
        temp = folder / (name + ".tmp")
        try:
            with closing(sqlite3.connect(DB)) as source, closing(sqlite3.connect(temp)) as dest:
                source.backup(dest)
                # Existing databases may predate key migration; no plaintext key in backups.
                dest.execute("PRAGMA secure_delete=ON")
                saved = json.loads(dest.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])
                saved["api_key"] = ""
                dest.execute("UPDATE settings SET value=? WHERE id=1", (dumps(saved),))
                dest.commit()
                dest.execute("VACUUM")
                if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("备份完整性检查失败")
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink()
        # Keep 20 recent snapshots. Names are generated inside the fixed backups folder.
        for old in existing[:-19]:
            old.unlink()
        return name


def recover_interrupted():
    """Only service startup owns recovery; CLI reads must not interrupt jobs."""
    with connect() as c:
        c.execute(
            "UPDATE tasks SET status='interrupted',error='服务已重启，可从已保存检查点恢复。',updated=? WHERE status IN ('running','queued')",
            (time.time(),),
        )
        c.execute(
            "UPDATE steps SET status='interrupted',ended=? WHERE status='running'", (time.time(),)
        )


def event(task_id, message, kind="info"):
    execute(
        "INSERT INTO events(task_id,kind,message,created) VALUES(?,?,?,?)",
        (task_id, kind, message, time.time()),
    )
