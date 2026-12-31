"""Provider-independent LLM adapters. Each one lists models and returns JSON text for a prompt and schema."""
import json

import anthropic
import httpx

from ..security import redact

TIMEOUT = 180
BASES = {"openai": "https://api.openai.com/v1", "deepseek": "https://api.deepseek.com",
         "gemini": "https://generativelanguage.googleapis.com/v1beta"}
CATALOG = [
    {"kind": "anthropic", "name": "Anthropic Claude", "needs_url": False},
    {"kind": "openai", "name": "OpenAI", "needs_url": False},
    {"kind": "gemini", "name": "Google Gemini", "needs_url": False},
    {"kind": "deepseek", "name": "DeepSeek", "needs_url": False},
    {"kind": "compatible", "name": "Other OpenAI-compatible", "needs_url": True},
]


class LLMError(Exception):
    pass


class Anthropic:
    # Models that accept the server-side retry when a safety classifier declines a request.
    FALLBACK = ("claude-opus-5", "claude-fable-5-", "claude-sonnet-5-5", "claude-sonnet-5-6")

    def __init__(self, key, base):
        self.key = key
        self.client = anthropic.AsyncAnthropic(api_key=key, timeout=TIMEOUT, max_retries=1, **({"base_url": base} if base else {}))

    async def _run(self, coro):
        try:
            return await coro
        except anthropic.AuthenticationError:
            raise LLMError("Anthropic did not accept the API key")
        except anthropic.NotFoundError:
            raise LLMError("Anthropic does not know that model")
        except anthropic.RateLimitError:
            raise LLMError("Anthropic rate limit reached. Try again shortly")
        except anthropic.APIStatusError as e:
            raise LLMError(redact(f"Anthropic answered HTTP {e.status_code}: {e.message}", self.key))
        except anthropic.APIConnectionError as e:
            raise LLMError(f"Cannot reach Anthropic: {type(e).__name__}")

    async def models(self):
        async def go():
            return [m.id async for m in self.client.models.list()]
        return await self._run(go())

    async def complete(self, model, system, prompt, schema):
        extra = {}
        if model.startswith(self.FALLBACK):
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        r = await self._run(self.client.beta.messages.create(
            model=model, max_tokens=16000, system=system, messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}}, **extra))
        if r.stop_reason != "end_turn":
            raise LLMError(f"The model stopped without an answer ({r.stop_reason})")
        text = next((b.text for b in reversed(r.content) if b.type == "text"), "")
        return text, {"input": r.usage.input_tokens, "output": r.usage.output_tokens}

    async def close(self):
        await self.client.close()


class _Http:
    def __init__(self, key, base):
        self.key, self.base = key, base.rstrip("/")
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT, connect=10), follow_redirects=False)

    async def _call(self, method, path, headers, **kw):
        try:
            r = await self.http.request(method, self.base + path, headers=headers, **kw)
        except httpx.HTTPError as e:
            raise LLMError(f"Cannot reach the provider: {type(e).__name__}")
        if r.status_code in (401, 403):
            raise LLMError("The provider did not accept the API key")
        if r.status_code >= 400:
            raise LLMError(redact(f"The provider answered HTTP {r.status_code}: {r.text[:300]}", self.key))
        try:
            return r.json()
        except ValueError:
            raise LLMError("The provider sent a reply that is not JSON")

    async def close(self):
        await self.http.aclose()


class OpenAICompatible(_Http):
    """OpenAI, DeepSeek and every server that speaks the chat completions format."""
    def _h(self):
        return {"Authorization": f"Bearer {self.key}"}

    async def models(self):
        return [m["id"] for m in (await self._call("GET", "/models", self._h())).get("data", [])]

    async def complete(self, model, system, prompt, schema):
        # json_object is the format all of these servers share, so the schema travels in the prompt.
        d = await self._call("POST", "/chat/completions", self._h(), json={
            "model": model, "response_format": {"type": "json_object"}, "messages": [
                {"role": "system", "content": f"{system}\n\nReply with one JSON object matching this JSON schema:\n{json.dumps(schema)}"},
                {"role": "user", "content": prompt}]})
        try:
            u = d.get("usage") or {}
            return d["choices"][0]["message"]["content"] or "", {"input": u.get("prompt_tokens"), "output": u.get("completion_tokens")}
        except (KeyError, IndexError, TypeError):
            raise LLMError("The provider's reply had no message")


class Gemini(_Http):
    def _h(self):
        return {"x-goog-api-key": self.key}

    async def models(self):
        d = await self._call("GET", "/models?pageSize=200", self._h())
        return [m["name"].removeprefix("models/") for m in d.get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])]

    async def complete(self, model, system, prompt, schema):
        d = await self._call("POST", f"/models/{model}:generateContent", self._h(), json={
            "systemInstruction": {"parts": [{"text": f"{system}\n\nReply with one JSON object matching this JSON schema:\n{json.dumps(schema)}"}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}})
        try:
            u = d.get("usageMetadata") or {}
            parts = d["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought")), \
                {"input": u.get("promptTokenCount"), "output": u.get("candidatesTokenCount")}
        except (KeyError, IndexError):
            raise LLMError("Gemini returned no answer")


def adapter(kind: str, key: str, base: str = ""):
    if kind == "anthropic":
        return Anthropic(key, base)
    if kind == "gemini":
        return Gemini(key, base or BASES["gemini"])
    base = base or BASES.get(kind, "")
    if not base.startswith(("https://", "http://localhost", "http://127.0.0.1", "http://host.docker.internal")):
        raise LLMError("The base URL must start with https://, or be on this computer")
    return OpenAICompatible(key, base)
