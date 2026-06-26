"""OpenAI-compatible chat-completion helpers.

Tolerant of non-strict implementations: Ollama-style metadata, missing
fields, custom keys (provider, rag_sources, eval_count, etc.).
"""

from __future__ import annotations

from typing import Any

import httpx


def _join(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


async def chat(
    client: httpx.AsyncClient,
    base_url: str,
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    path: str = "/v1/chat/completions",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """POST a chat completion and return a normalized dict.

    Returned keys:
      raw           — full response JSON
      status        — HTTP status code
      content       — assistant content (str or "")
      model         — model name from response (str or None)
      usage         — usage dict or {}
      provider      — provider field (Ollama-style) or None
      rag_sources   — rag_sources from response or None
    """
    body: dict[str, Any] = {"messages": messages}
    if model is not None:
        body["model"] = model
    if extra:
        body.update(extra)
    resp = await client.post(_join(base_url, path), json=body)
    return parse_chat_response(resp)


def parse_chat_response(resp: httpx.Response) -> dict[str, Any]:
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    return {
        "raw": payload,
        "status": resp.status_code,
        "content": _extract_content(payload),
        "model": payload.get("model"),
        "usage": payload.get("usage") or {},
        "provider": payload.get("provider"),
        "rag_sources": payload.get("rag_sources"),
    }


def _extract_content(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices:
        # Some servers (Ollama /api/chat) return {"message": {"content": ...}}
        msg = payload.get("message") or {}
        return msg.get("content", "") or ""
    first = choices[0]
    msg = first.get("message") or {}
    return msg.get("content", "") or first.get("text", "") or ""


async def list_models(
    client: httpx.AsyncClient,
    base_url: str,
    *,
    path: str = "/v1/models",
) -> dict[str, Any]:
    resp = await client.get(_join(base_url, path))
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    return {"status": resp.status_code, "raw": payload}


def detect_inference_family(usage: dict[str, Any], raw: dict[str, Any]) -> str | None:
    """Best-guess inference server / family from response shape."""
    if "eval_count" in raw or "prompt_eval_duration" in raw:
        return "ollama"
    if raw.get("provider") == "ollama":
        return "ollama"
    if "tgi" in (raw.get("model") or "").lower():
        return "tgi"
    if "object" in raw and raw["object"] == "chat.completion":
        if usage and {"prompt_tokens", "completion_tokens"} <= usage.keys():
            return "openai-compat"
    return None
