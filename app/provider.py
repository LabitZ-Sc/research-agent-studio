"""OpenAI-compatible transport, response validation and public errors."""

import httpx


class OutputError(ValueError):
    def __init__(self, message, status, usage=None):
        super().__init__(message)
        self.status = status
        self.usage = usage or {}


def safe_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return f"模型服务 HTTP {code}；请检查模型、余额、密钥或服务限流。"
    if isinstance(exc, httpx.TimeoutException):
        return "模型服务超时，可稍后从检查点恢复。"
    if isinstance(exc, httpx.RequestError):
        return "模型网络连接失败，请检查网络或 API 地址。"
    return str(exc)[:300]


async def provider(settings, messages):
    payload = {
        "model": settings["model"],
        "messages": messages,
        "temperature": 0.15,
        "max_tokens": 5000,
    }
    # DeepSeek Flash can spend the entire output budget on reasoning unless
    # non-thinking mode is explicit. These bounded extraction roles need text.
    if (
        settings["base_url"].rstrip("/") in ("https://api.deepseek.com", "https://api.deepseek.com/v1")
        and settings["model"] == "deepseek-flash"
    ):
        payload["thinking"] = {"type": "disabled"}
    async with httpx.AsyncClient(
        timeout=settings.get("timeout", 120),
        trust_env=False,
        proxy=(settings.get("proxy") or "").strip() or None,
    ) as client:
        response = await client.post(
            settings["base_url"].rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + settings["api_key"]},
            json=payload,
        )
        response.raise_for_status()
        result = response.json()
    usage = result.get("usage") if isinstance(result, dict) else None
    try:
        choice = result["choices"][0]
        content = choice["message"].get("content")
    except (TypeError, KeyError, IndexError, AttributeError) as exc:
        raise OutputError("模型响应缺少有效的 choices/message 结构。", "failed", usage) from exc
    if choice.get("finish_reason") == "length":
        raise OutputError("模型输出被截断，请缩小任务范围后重试。", "truncated", usage)
    if not isinstance(content, str) or not content.strip():
        raise OutputError("模型没有返回回答正文。请检查模型或重试。", "empty", result.get("usage"))
    return content, result.get("usage") or {}


def normalized_usage(usage):
    usage = usage if isinstance(usage, dict) else {}
    values = [usage.get(k) for k in ("prompt_tokens", "completion_tokens")]
    valid = [isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values]
    return tuple(v if ok else 0 for v, ok in zip(values, valid)) + (all(valid),)
