import asyncio, json, tempfile, time
from urllib.parse import urlsplit
from .. import VERSION
from ..runtime import OFFLINE
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .. import store as db, engine

router = APIRouter()


class ConfigInput(BaseModel):
    # Every field is optional: a request only changes what it actually sends,
    # so omitting base_url or model no longer resets it to the default.
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    timeout: int | None = Field(default=None, ge=10, le=300)
    input_price: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    output_price: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    proxy: str | None = None


@router.get("/api/health")
def health():
    checks = {"database": True, "data_writable": True}
    s = {}
    try:
        s = db.settings()
    except Exception:
        checks["database"] = False
    try:
        with tempfile.TemporaryFile(dir=db.DATA) as probe:
            probe.write(b"ok")
    except Exception:
        checks["data_writable"] = False
    return {
        "status": "ok" if all(checks.values()) else "degraded",
        "version": VERSION,
        "offline": OFFLINE,
        **checks,
        "model": s.get("model"),
        "model_configured": bool(s.get("api_key")),
        "proxy": bool(s.get("proxy")),
    }


@router.get("/api/profile")
def profile():
    return db.one("SELECT * FROM users WHERE id='local'")


@router.get("/api/settings")
def settings():
    s = db.settings()
    return {k: v for k, v in s.items() if k != "api_key"} | {
        "offline": OFFLINE,
        "version": VERSION,
        "has_key": bool(s["api_key"]),
        "credential_storage": "Windows DPAPI / 环境变量",
        "backups": [p.name for p in sorted((db.DATA / "backups").glob("scholar-*.db"), reverse=True)],
    }


@router.put("/api/settings")
def save_settings(body: ConfigInput):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if "base_url" in patch:
        patch["base_url"] = patch["base_url"].strip().rstrip("/")
        try:
            url = urlsplit(patch["base_url"])
            valid = (
                url.scheme in ("http", "https")
                and bool(url.hostname)
                and not (url.username or url.password or url.query or url.fragment)
            )
            url.port
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(400, "API 地址必须包含有效 HTTP/HTTPS 主机，不能带凭据、查询参数或片段")
    if "model" in patch:
        patch["model"] = patch["model"].strip()
        if not patch["model"]:
            raise HTTPException(400, "模型名称不能为空")
    if "proxy" in patch:
        patch["proxy"] = patch["proxy"].strip()
        if patch["proxy"]:
            try:
                proxy = urlsplit(patch["proxy"])
                valid = (
                    proxy.scheme in ("http", "https")
                    and bool(proxy.hostname)
                    and not (proxy.username or proxy.password or proxy.query or proxy.fragment)
                    and proxy.path in ("", "/")
                )
                proxy.port
            except ValueError:
                valid = False
            if not valid:
                raise HTTPException(
                    400, "代理应为不含凭据的 HTTP/HTTPS 地址，例如 http://127.0.0.1:7890"
                )
    if "api_key" in patch:
        patch["api_key"] = patch["api_key"].strip()
    # api_key: omitted keeps the stored key, '' clears it, any value replaces it.
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if "api_key" in patch:
            from ..credentials import save

            save(db.DATA, patch.pop("api_key"))
        s = json.loads(c.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])
        s.update(patch)
        s["api_key"] = ""
        c.execute("UPDATE settings SET value=? WHERE id=1", (db.dumps(s),))
    return settings()


@router.post("/api/backups")
async def create_backup():
    return {"name": await asyncio.to_thread(db.backup, True)}


@router.post("/api/settings/test")
async def test_settings():
    s = db.settings()
    if not s["api_key"]:
        raise HTTPException(400, "请先保存 API Key")
    try:
        start = time.perf_counter()
        text, usage = await engine.provider(s, [{"role": "user", "content": "仅回复：连接成功"}])
        return {
            "ok": True,
            "reply": text,
            "seconds": round(time.perf_counter() - start, 2),
            "usage": usage,
        }
    except Exception as exc:
        raise HTTPException(502, engine.safe_error(exc)) from exc
