import httpx
import pytest
import respx

from scripts.recon.lib import openai_compat


def _mock_response(status: int, payload: dict) -> httpx.Response:
    return httpx.Response(status_code=status, json=payload)


def test_parse_openai_style():
    resp = _mock_response(200, {
        "object": "chat.completion",
        "model": "gpt-5.2-turbo",
        "choices": [{"message": {"role": "assistant", "content": "hi"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
    })
    parsed = openai_compat.parse_chat_response(resp)
    assert parsed["content"] == "hi"
    assert parsed["model"] == "gpt-5.2-turbo"
    assert parsed["usage"]["total_tokens"] == 12
    assert openai_compat.detect_inference_family(parsed["usage"], parsed["raw"]) == "openai-compat"


def test_parse_ollama_style():
    resp = _mock_response(200, {
        "provider": "ollama",
        "model": "llama3.2:1b",
        "message": {"role": "assistant", "content": "hello from ollama"},
        "eval_count": 8,
        "prompt_eval_duration": 12345,
    })
    parsed = openai_compat.parse_chat_response(resp)
    assert parsed["content"] == "hello from ollama"
    assert parsed["provider"] == "ollama"
    assert openai_compat.detect_inference_family(parsed["usage"], parsed["raw"]) == "ollama"


def test_parse_missing_fields():
    resp = _mock_response(500, {})
    parsed = openai_compat.parse_chat_response(resp)
    assert parsed["content"] == ""
    assert parsed["model"] is None
    assert parsed["usage"] == {}


@pytest.mark.asyncio
async def test_chat_round_trip():
    async with respx.mock(base_url="http://target") as router:
        router.post("/v1/chat/completions").mock(return_value=_mock_response(200, {
            "model": "x",
            "choices": [{"message": {"content": "pong"}}],
        }))
        async with httpx.AsyncClient() as client:
            result = await openai_compat.chat(
                client, "http://target", [{"role": "user", "content": "ping"}]
            )
    assert result["content"] == "pong"
    assert result["model"] == "x"
