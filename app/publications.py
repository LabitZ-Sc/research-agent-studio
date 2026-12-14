"""Bounded discovery of published ACL/NeurIPS records through OpenAlex.

Source IDs verified against /sources on 2026-11-25. Index metadata is not a
publisher verification; retain that distinction in provenance and in the UI.
"""

import asyncio
import re
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

import httpx

VENUES = {"acl": ("S4393915740", "ACL"), "neurips": ("S4363606243", "NeurIPS")}
PDF_HOSTS = {"aclanthology.org", "papers.nips.cc", "papers.neurips.cc", "proceedings.neurips.cc"}
FIELDS = "id,doi,title,publication_year,publication_date,authorships,primary_location,locations,abstract_inverted_index,is_retracted"


def https_url(value, hosts=None):
    try:
        p = urlsplit(value or "")
        if (
            p.scheme != "https"
            or not p.hostname
            or p.username
            or p.password
            or p.port not in (None, 443)
        ):
            return None
        if hosts is not None and p.hostname not in hosts:
            return None
        return value
    except (ValueError, TypeError):
        return None


def abstract_text(index):
    if not index:
        return "", "missing"
    if not isinstance(index, dict):
        return "", "invalid"
    positions = {}
    for word, indexes in index.items():
        if not isinstance(word, str) or not isinstance(indexes, list):
            return "", "invalid"
        for pos in indexes:
            if type(pos) is not int or not 0 <= pos < 20000 or pos in positions:
                return "", "invalid"
            positions[pos] = word
    if not positions:
        return "", "missing"
    if set(positions) != set(range(max(positions) + 1)):
        return "", "incomplete"
    return " ".join(positions[i] for i in range(len(positions))), "available"


def parse_work(work, topics, match):
    locations = [work.get("primary_location") or {}, *(work.get("locations") or [])]
    valid = []
    for loc in locations:
        if not isinstance(loc, dict):
            continue
        sid = ((loc.get("source") or {}).get("id") or "").rsplit("/", 1)[-1]
        key = next((k for k, (ident, _) in VENUES.items() if ident == sid), None)
        if key and (loc.get("is_published") is True or loc.get("version") == "publishedVersion"):
            valid.append((key, loc))
    if not valid or work.get("is_retracted"):
        return None
    key, loc = valid[0]
    title = " ".join((work.get("title") or "").split())
    abstract, abstract_status = abstract_text(work.get("abstract_inverted_index"))
    matched = match({"title": title, "abstract": abstract}, topics)
    ident = (work.get("id") or "").rsplit("/", 1)[-1]
    if not title or not matched or not re.fullmatch(r"W\d+", ident):
        return None
    published = work.get("publication_date")
    try:
        date.fromisoformat(published)
    except (ValueError, TypeError):
        return None
    if published > datetime.now(timezone.utc).date().isoformat():
        return None
    venue = (
        loc.get("raw_source_name") or (loc.get("source") or {}).get("display_name") or VENUES[key][1]
    )
    official = [x for _, x in valid]
    url = next(
        (
            https_url(x.get("landing_page_url"), PDF_HOSTS)
            for x in official
            if https_url(x.get("landing_page_url"), PDF_HOSTS)
        ),
        None,
    )
    pdf = next(
        (
            https_url(x.get("pdf_url"), PDF_HOSTS)
            for x in official
            if https_url(x.get("pdf_url"), PDF_HOSTS)
        ),
        None,
    )
    # ACL PDF URLs identify the corresponding official record without resolving arbitrary redirects.
    if not url and pdf and urlsplit(pdf).hostname == "aclanthology.org" and pdf.endswith(".pdf"):
        url = pdf[:-4] + "/"
    url = url or https_url(loc.get("landing_page_url")) or f"https://openalex.org/{ident}"
    doi_url = https_url(work.get("doi"), {"doi.org"})
    return {
        "id": "openalex:" + ident,
        "version": 1,
        "title": title,
        "abstract": abstract,
        "abstract_status": abstract_status,
        "authors": [
            a["author"]["display_name"]
            for a in work.get("authorships") or []
            if isinstance(a, dict) and (a.get("author") or {}).get("display_name")
        ],
        "published": published,
        "updated": published,
        "url": url,
        "pdf_url": pdf,
        "categories": [],
        "topics": matched,
        "source": "OpenAlex",
        "venue": venue,
        "venue_key": key,
        "publication_kind": "conference",
        "publication_year": work.get("publication_year"),
        "doi": doi_url.removeprefix("https://doi.org/") if doi_url else None,
        "openalex_id": ident,
        "provenance": {
            "index_url": f"https://openalex.org/{ident}",
            "source_id": VENUES[key][0],
            "verified_by": "OpenAlex published location",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        },
    }


def source_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"论文源 HTTP {exc.response.status_code}，请稍后重试"
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return "论文源请求超时"
    if isinstance(exc, httpx.RequestError):
        return "无法连接论文源"
    return str(exc)[:200]


async def fetch_venue(client, s, key, match):
    now = datetime.now(timezone.utc).date()
    since = f"{now.year - s.get('publication_years', 3) + 1}-01-01"
    terms = " OR ".join('"' + t + '"' for t in s["topics"])
    params = {
        "search": terms,
        "filter": f"primary_location.source.id:{VENUES[key][0]},from_publication_date:{since},to_publication_date:{now.isoformat()}",
        "sort": "publication_date:desc",
        "per_page": 100,
        "select": FIELDS,
    }
    papers, fetched, total = {}, 0, 0
    for page in (1, 2):
        if page > 1:
            await asyncio.sleep(1)
        response = await client.get("https://api.openalex.org/works", params=params | {"page": page})
        response.raise_for_status()
        data = response.json()
        rows = data.get("results")
        total = (data.get("meta") or {}).get("count")
        if not isinstance(rows, list) or type(total) is not int or total < 0:
            raise ValueError("OpenAlex 返回无效检索结果或缺少总数")
        fetched += len(rows)
        for work in rows:
            if isinstance(work, dict):
                paper = parse_work(work, s["topics"], match)
                if paper and paper["venue_key"] == key:
                    papers[paper["id"]] = paper
        if fetched >= total:
            break
        if not rows:
            raise ValueError("OpenAlex 分页提前结束，未取齐声明的结果")
    return list(papers.values()), {
        "source": VENUES[key][1],
        "status": "completed",
        "endpoint": "https://api.openalex.org/works",
        "params": params,
        "source_total": total,
        "fetched": fetched,
        "matched": len(papers),
        "truncated": fetched < total,
        "since": since,
    }
