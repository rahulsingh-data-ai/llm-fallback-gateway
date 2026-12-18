"""Explicit adapters for three single-turn provider APIs."""
import os
import httpx


class Unavailable(Exception):
    pass


class Rejected(Exception):
    pass


def complete(provider, prompt):
    if provider == "demo-offline":
        raise Unavailable()
    if provider == "demo-local":
        return "Demo acknowledgement: " + prompt
    messages = [{"role": "user", "content": prompt}]
    if provider == "openai":
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}
        payload = dict(model=os.environ["OPENAI_MODEL"], messages=messages, max_completion_tokens=256)
    elif provider == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}
        payload = dict(model=os.environ["ANTHROPIC_MODEL"], messages=messages, max_tokens=256)
    elif provider == "ollama":
        url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
        headers = {}
        payload = dict(model=os.environ["OLLAMA_MODEL"], messages=messages, stream=False,
                       options={"num_predict": 256})
    else:
        raise ValueError("Unknown provider")
    try:
        reply = httpx.post(url, headers=headers, json=payload, timeout=20)
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        raise Unavailable() from exc
    if reply.status_code in (408, 429, 500, 502, 503, 504):
        raise Unavailable()
    if not reply.is_success:
        raise Rejected()
    data = reply.json()
    if provider == "openai":
        message = data["choices"][0]["message"]
        text = message.get("refusal") or message.get("content")
    elif provider == "anthropic":
        text = "\n".join(part["text"] for part in data["content"] if part["type"] == "text")
    else:
        text = data["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise Rejected()
    return text
