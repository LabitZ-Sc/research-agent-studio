"""Import official arXiv, ACL Anthology, and NeurIPS PDF text."""

import asyncio
import hashlib
import json
import re
import time
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from . import store as db, documents

router = APIRouter()
IMPORT_LOCK = asyncio.Lock()
MAX_BYTES = 20 * 1024 * 1024


class ImportPaper(BaseModel):
    news_id: str = Field(min_length=1, max_length=100)


def allowed_url(url):
    try:
        parts = urlsplit(url)
        hosts = {
            "arxiv.org",
            "export.arxiv.org",
            "aclanthology.org",
            "papers.nips.cc",
            "papers.neurips.cc",
            "proceedings.neurips.cc",
        }
        return (
            parts.scheme == "https"
            and parts.hostname in hosts
            and parts.port in (None, 443)
            and not parts.username
            and not parts.password
        )
    except (ValueError, TypeError):
        return False


async def download_pdf(source):
    if source.get("source") == "OpenAlex":
        url = source.get("pdf_url")
        if not allowed_url(url):
            raise ValueError("当前论文没有可导入的官方PDF直链，请访问原文页面")
        return await _download_url(url)
    for attempt in range(2):
        try:
            return await _download_pdf(source, "arxiv.org" if attempt == 0 else "export.arxiv.org")
        except httpx.RequestError:
            if attempt:
                raise
            await asyncio.sleep(3)


async def _download_pdf(source, host="arxiv.org"):
    if (
        not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[A-Za-z.-]+/\d{7})", source["id"])
        or type(source["version"]) is not int
        or source["version"] < 1
    ):
        raise ValueError("无效论文编号或版本")
    return await _download_url(f"https://{host}/pdf/{source['id']}v{source['version']}")


async def _download_url(url):
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30, connect=15),
        follow_redirects=False,
        headers={"User-Agent": "ResearchAgentStudio/3.4 (local research library)"},
    ) as client:
        for _ in range(4):
            if not allowed_url(url):
                raise ValueError("下载被重定向到不支持的论文来源")
            async with client.stream("GET", url) as response:
                if response.is_redirect:
                    target = response.headers.get("location")
                    if not target:
                        raise ValueError("下载重定向缺少地址")
                    url = urljoin(url, target)
                    continue
                response.raise_for_status()
                length = response.headers.get("content-length")
                if length and int(length) > MAX_BYTES:
                    raise ValueError("PDF超过20MB，请手动下载拆分后导入")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise ValueError("PDF超过20MB，请手动下载拆分后导入")
                if not bytes(data[:1024]).lstrip().startswith(b"%PDF-"):
                    raise ValueError("来源未返回PDF全文，未以摘要替代")
                return bytes(data)
    raise ValueError("论文下载重定向次数过多")


def source_for(paper_id):
    row = db.one("SELECT metadata,imported FROM paper_sources WHERE paper_id=?", (paper_id,))
    return json.loads(row["metadata"]) | {"imported": row["imported"]} if row else None


def sources_for_project(pid):
    return {
        r["paper_id"]: json.loads(r["metadata"]) | {"imported": r["imported"]}
        for r in db.rows("SELECT * FROM paper_sources WHERE project_id=?", (pid,))
    }


@router.post("/api/projects/{pid}/papers/from-news")
async def import_news(pid: str, body: ImportPaper):
    if not db.one("SELECT id FROM projects WHERE id=?", (pid,)):
        raise HTTPException(404, "项目不存在")
    row = db.one("SELECT payload FROM news_papers WHERE id=?", (body.news_id,))
    if not row:
        raise HTTPException(404, "论文动态中没有此论文，请先更新或搜索已收录论文")
    source = json.loads(row["payload"])
    # Only original bibliographic metadata is saved, never the model's summary as evidence.
    source = {
        k: source[k]
        for k in (
            "id",
            "version",
            "title",
            "authors",
            "abstract",
            "published",
            "updated",
            "url",
            "pdf_url",
            "categories",
            "source",
            "venue",
            "doi",
            "publication_year",
            "openalex_id",
            "publication_kind",
            "venue_key",
            "provenance",
        )
        if k in source
    }
    source["content_kind"] = "pdf_text"
    async with IMPORT_LOCK:
        existing = db.one(
            "SELECT paper_id FROM paper_sources WHERE project_id=? AND source_id=? AND version=?",
            (pid, source["id"], source["version"]),
        )
        if existing:
            return {"id": existing["paper_id"], "duplicate": True, "title": source["title"]}
        try:
            async with asyncio.timeout(180):
                raw = await download_pdf(source)
            # Parsing and transaction finish together; no DB write is detached by a timeout.
            filename = re.sub(r"[^A-Za-z0-9._-]+", "_", source["id"]) + f"v{source['version']}.pdf"
            duplicate = db.one(
                "SELECT id FROM papers WHERE project_id=? AND digest=?",
                (pid, hashlib.sha256(raw).hexdigest()),
            )
            if duplicate:
                with db.connect() as c:
                    c.execute(
                        "INSERT OR IGNORE INTO paper_sources VALUES(?,?,?,?,?,?)",
                        (
                            duplicate["id"],
                            pid,
                            source["id"],
                            source["version"],
                            db.dumps(source),
                            time.time(),
                        ),
                    )
                return {"id": duplicate["id"], "duplicate": True, "title": source["title"]}
            ident = await asyncio.to_thread(documents.ingest, pid, filename, raw, False, source)
        except (ValueError, RuntimeError, httpx.HTTPError, TimeoutError) as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                message = f"论文源 HTTP {exc.response.status_code}，请稍后重试或手动上传PDF"
            elif isinstance(exc, (httpx.TimeoutException, TimeoutError)):
                message = "论文源下载超时，请稍后重试或手动上传PDF"
            elif isinstance(exc, httpx.RequestError):
                message = "无法连接论文下载站点，请检查网络后重试或手动上传PDF"
            else:
                message = str(exc)[:250]
            raise HTTPException(400, "全文导入失败：" + message) from exc
    return {
        "id": ident,
        "duplicate": False,
        "title": source["title"],
        "chunks": db.one("SELECT count(*) n FROM chunks WHERE paper_id=?", (ident,))["n"],
    }
