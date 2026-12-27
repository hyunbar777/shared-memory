import asyncio
import json
import re
from contextlib import asynccontextmanager

import httpx

from .config import settings

_client: httpx.AsyncClient | None = None


class LLMNotConfigured(RuntimeError):
    pass


class UpstreamError(RuntimeError):
    """The model provider rejected or failed the request (rate limit, 5xx, bad key)."""


async def init_http_client() -> None:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=120)


async def close_http_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


@asynccontextmanager
async def http_client():
    """Reuse the shared AsyncClient in production, or open a short-lived one standalone."""
    if _client is not None:
        yield _client
        return
    async with httpx.AsyncClient(timeout=120) as client:
        yield client


async def post_with_retry(client, url, headers, body, timeout=120):
    """One bounded retry for transient provider failures; never loops on a hard error."""
    for attempt in range(2):
        try:
            response = await client.post(url, headers=headers, json=body, timeout=timeout)
        except httpx.RequestError as exc:
            if attempt == 0:
                await asyncio.sleep(2)
                continue
            raise UpstreamError(f"upstream_network_error:{type(exc).__name__}") from exc
        if response.status_code < 400:
            return response
        transient = response.status_code == 429 or response.status_code >= 500
        if transient and attempt == 0:
            await asyncio.sleep(2)
            continue
        raise UpstreamError(f"upstream_error:{response.status_code}")
    raise UpstreamError("upstream_error:unknown")


def llm_configured():
    return bool(settings.llm_base_url and settings.llm_api_key and settings.llm_model)


def redact(text):
    patterns = [
        (r"(?i)(api[_-]?key|token|password|secret)(\s*[:=]\s*)([^\s,;]+)", r"\1\2[REDACTED]"),
        (r"\bsk-[A-Za-z0-9_-]{12,}\b", "[REDACTED]"),
        (r"(?i)bearer\s+[A-Za-z0-9._-]{12,}", "Bearer [REDACTED]"),
    ]
    for pattern, replacement in patterns:
        text = re.sub(pattern, replacement, text)
    return text


def parse_json(text):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end >= start:
        text = text[start:end + 1]
    return json.loads(text)


async def chat_json(system, user, temperature=0.1):
    if not llm_configured():
        raise LLMNotConfigured("llm_not_configured")
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    async with http_client() as client:
        response = await post_with_retry(
            client,
            url,
            {"Authorization": f"Bearer {settings.llm_api_key}"},
            {
                "model": settings.llm_model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": redact(user)},
                ],
            },
            timeout=120,
        )
        data = response.json()
    try:
        return parse_json(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise UpstreamError(f"upstream_invalid_json:{type(exc).__name__}") from exc
