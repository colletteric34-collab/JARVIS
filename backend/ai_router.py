from __future__ import annotations
import httpx, json, time, logging
from typing import AsyncIterator

from backend.config import cfg

log = logging.getLogger("jarvis.ai")


class AIRouter:
    """Routes requests to the best available AI provider."""

    def __init__(self):
        self.providers: dict[str, dict] = {}
        self.active_provider: str = ""
        self.usage: dict[str, dict] = {}
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=120, limits=httpx.Limits(max_connections=10, max_keepalive_connections=5))
        return self._client

    def init(self):
        if cfg.anthropic_api_key:
            self.providers["claude"] = {
                "name": "Claude",
                "type": "anthropic",
                "url": "https://api.anthropic.com/v1/messages",
                "key": cfg.anthropic_api_key,
                "model": "claude-sonnet-4-20250514",
                "status": "ready",
            }
        # LM Studio is always available locally
        self.providers["local"] = {
            "name": "LM Studio (Gemma 12B)",
            "type": "openai_compat",
            "url": f"{cfg.lm_studio_url}/v1/chat/completions",
            "key": "not-needed",
            "model": "google/gemma-3-12b",
            "status": "ready",
        }
        if cfg.grok_api_key:
            self.providers["grok"] = {
                "name": "Grok",
                "type": "openai_compat",
                "url": "https://api.x.ai/v1/chat/completions",
                "key": cfg.grok_api_key,
                "model": "grok-3",
                "status": "ready",
            }
        self.active_provider = "claude" if "claude" in self.providers else "local"
        log.info(f"AI router ready. Active: {self.active_provider}. Available: {list(self.providers)}")

    async def complete(
        self,
        messages: list[dict],
        system: str = "",
        provider: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> str:
        prov = provider or self.active_provider
        if prov not in self.providers:
            prov = self.active_provider
        p = self.providers[prov]
        start = time.time()

        try:
            if p["type"] == "anthropic":
                result = await self._call_anthropic(p, messages, system, max_tokens, temperature)
            else:
                result = await self._call_openai_compat(p, messages, system, max_tokens, temperature)
            elapsed = time.time() - start
            self._track(prov, len(result), elapsed)
            return result
        except Exception as e:
            log.error(f"Provider {prov} failed: {e}")
            for fallback in self.providers:
                if fallback != prov:
                    try:
                        fb = self.providers[fallback]
                        if fb["type"] == "anthropic":
                            return await self._call_anthropic(fb, messages, system, max_tokens, temperature)
                        else:
                            return await self._call_openai_compat(fb, messages, system, max_tokens, temperature)
                    except Exception:
                        continue
            return f"All AI providers failed. Last error: {e}"

    async def _call_anthropic(self, p: dict, messages: list[dict], system: str,
                               max_tokens: int, temperature: float) -> str:
        body: dict = {
            "model": p["model"],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
        }
        if system:
            body["system"] = system
        client = self._get_client()
        r = await client.post(
            p["url"],
            headers={
                "x-api-key": p["key"],
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
        )
        r.raise_for_status()
        data = r.json()
        return data["content"][0]["text"]

    async def _call_openai_compat(self, p: dict, messages: list[dict], system: str,
                                   max_tokens: int, temperature: float) -> str:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.extend(messages)
        client = self._get_client()
        r = await client.post(
            p["url"],
            headers={
                "Authorization": f"Bearer {p['key']}",
                "Content-Type": "application/json",
            },
            json={
                "model": p["model"],
                "messages": msgs,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"]

    def _track(self, provider: str, chars: int, elapsed: float):
        if provider not in self.usage:
            self.usage[provider] = {"calls": 0, "chars": 0, "total_time": 0}
        self.usage[provider]["calls"] += 1
        self.usage[provider]["chars"] += chars
        self.usage[provider]["total_time"] += elapsed

    async def stream(
        self,
        messages: list[dict],
        system: str = "",
        provider: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        prov = provider or self.active_provider
        if prov not in self.providers:
            prov = self.active_provider
        p = self.providers[prov]
        start = time.time()
        full = []

        try:
            if p["type"] == "anthropic":
                async for chunk in self._stream_anthropic(p, messages, system, max_tokens, temperature):
                    full.append(chunk)
                    yield chunk
            else:
                async for chunk in self._stream_openai_compat(p, messages, system, max_tokens, temperature):
                    full.append(chunk)
                    yield chunk
            self._track(prov, sum(len(c) for c in full), time.time() - start)
        except Exception as e:
            log.error(f"Stream from {prov} failed: {e}")
            for fallback in self.providers:
                if fallback != prov:
                    try:
                        fb = self.providers[fallback]
                        if fb["type"] == "anthropic":
                            async for chunk in self._stream_anthropic(fb, messages, system, max_tokens, temperature):
                                full.append(chunk)
                                yield chunk
                        else:
                            async for chunk in self._stream_openai_compat(fb, messages, system, max_tokens, temperature):
                                full.append(chunk)
                                yield chunk
                        self._track(fallback, sum(len(c) for c in full), time.time() - start)
                        return
                    except Exception:
                        continue
            yield f"Error: All providers failed. Last: {e}"

    async def _stream_anthropic(self, p: dict, messages: list[dict], system: str,
                                 max_tokens: int, temperature: float) -> AsyncIterator[str]:
        body: dict = {
            "model": p["model"],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
            "stream": True,
        }
        if system:
            body["system"] = system
        client = self._get_client()
        async with client.stream(
            "POST", p["url"],
            headers={
                "x-api-key": p["key"],
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
        ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        data = line[6:]
                        if data == "[DONE]":
                            break
                        try:
                            evt = json.loads(data)
                            if evt.get("type") == "content_block_delta":
                                text = evt.get("delta", {}).get("text", "")
                                if text:
                                    yield text
                        except json.JSONDecodeError:
                            pass

    async def _stream_openai_compat(self, p: dict, messages: list[dict], system: str,
                                     max_tokens: int, temperature: float) -> AsyncIterator[str]:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.extend(messages)
        client = self._get_client()
        async with client.stream(
            "POST", p["url"],
            headers={
                "Authorization": f"Bearer {p['key']}",
                "Content-Type": "application/json",
            },
            json={
                "model": p["model"],
                "messages": msgs,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "stream": True,
            },
        ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        data = line[6:]
                        if data == "[DONE]":
                            break
                        try:
                            evt = json.loads(data)
                            text = evt.get("choices", [{}])[0].get("delta", {}).get("content", "")
                            if text:
                                yield text
                        except (json.JSONDecodeError, IndexError):
                            pass

    def get_status(self) -> dict:
        return {
            "active": self.active_provider,
            "providers": {
                k: {"name": v["name"], "model": v["model"], "status": v["status"]}
                for k, v in self.providers.items()
            },
            "usage": self.usage,
        }

    def set_provider(self, name: str) -> bool:
        if name in self.providers:
            self.active_provider = name
            return True
        return False


ai = AIRouter()
