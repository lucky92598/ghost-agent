"""
LLM provider backends for Ghost Agent.
All providers implement the OpenAI chat-completions wire format,
which is supported by: OpenAI, Ollama, llama.cpp server, LM Studio,
OpenRouter, and any other OpenAI-compatible endpoint.
"""
import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Generator, List, Optional


# ---------------------------------------------------------------------------
# Minimal HTTP client (no third-party deps — works on Alpine musl)
# ---------------------------------------------------------------------------

def _http_post(
    url: str,
    payload: Dict,
    api_key: str,
    timeout: int = 120,
    stream: bool = False,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Any:
    """
    POST JSON payload to url.  Returns parsed JSON for non-streaming,
    or a file-like object for streaming (SSE).
    """
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "ghost-agent/0.1",
    }
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise LLMError(f"HTTP {exc.code}: {body}") from exc
    except (urllib.error.URLError, socket.timeout) as exc:
        raise LLMError(f"Connection error: {exc}") from exc

    if stream:
        return resp  # caller will iterate lines
    raw = resp.read().decode("utf-8")
    return json.loads(raw)


def _stream_sse(resp) -> Generator[str, None, None]:
    """Yield text deltas from a server-sent-events stream."""
    for raw_line in resp:
        line = raw_line.decode("utf-8").rstrip("\n").rstrip("\r")
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        choices = chunk.get("choices", [])
        if not choices:
            continue
        delta = choices[0].get("delta", {})
        if "content" in delta and delta["content"]:
            yield delta["content"]
        # Tool call deltas — accumulate them for the agent loop
        if "tool_calls" in delta:
            yield "\x00TOOL_DELTA\x00" + json.dumps(delta["tool_calls"])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class LLMError(Exception):
    pass


class Message:
    __slots__ = ("role", "content", "tool_calls", "tool_call_id", "name")

    def __init__(
        self,
        role: str,
        content: str = "",
        tool_calls: Optional[List[Dict]] = None,
        tool_call_id: Optional[str] = None,
        name: Optional[str] = None,
    ):
        self.role = role
        self.content = content
        self.tool_calls = tool_calls
        self.tool_call_id = tool_call_id
        self.name = name

    def to_dict(self) -> Dict:
        d: Dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        if self.name:
            d["name"] = self.name
        return d

    def __repr__(self) -> str:
        return f"Message(role={self.role!r}, content={self.content[:60]!r})"


class LLMResponse:
    __slots__ = ("content", "tool_calls", "finish_reason", "usage")

    def __init__(
        self,
        content: str = "",
        tool_calls: Optional[List[Dict]] = None,
        finish_reason: str = "stop",
        usage: Optional[Dict] = None,
    ):
        self.content = content
        self.tool_calls = tool_calls or []
        self.finish_reason = finish_reason
        self.usage = usage or {}


class OpenAICompatibleProvider:
    """
    Works with any OpenAI-compatible endpoint:
    - OpenAI
    - Ollama  (http://localhost:11434/v1)
    - llama.cpp server (http://localhost:8080/v1)
    - LM Studio  (http://localhost:1234/v1)
    - OpenRouter (https://openrouter.ai/api/v1)
    - Gemma via Ollama or OpenRouter
    """

    def __init__(self, config: Dict):
        self.base_url = config["base_url"].rstrip("/")
        self.api_key = config.get("api_key", "none") or "none"
        self.model = config.get("model", "gpt-4o-mini")
        self.max_tokens = int(config.get("max_tokens", 4096))
        self.extra_headers: Dict[str, str] = {}
        # OpenRouter wants a Referer header
        if "openrouter.ai" in self.base_url:
            self.extra_headers["HTTP-Referer"] = "https://github.com/ghost-agent"
            self.extra_headers["X-Title"] = "Ghost Agent"

    def complete(
        self,
        messages: List[Message],
        tools: Optional[List[Dict]] = None,
        stream_callback: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        """
        Send a chat completion request.
        If stream_callback is provided, tokens are yielded to it in real-time
        and the method still returns a complete LLMResponse at the end.
        """
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "max_tokens": self.max_tokens,
            "stream": stream_callback is not None,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        url = f"{self.base_url}/chat/completions"

        # --- Non-streaming path ---
        if stream_callback is None:
            data = _http_post(url, payload, self.api_key,
                              extra_headers=self.extra_headers)
            return self._parse_response(data)

        # --- Streaming path ---
        resp = _http_post(url, payload, self.api_key, stream=True,
                          extra_headers=self.extra_headers)
        full_content = []
        tool_delta_accumulator: Dict[int, Dict] = {}

        for chunk in _stream_sse(resp):
            if chunk.startswith("\x00TOOL_DELTA\x00"):
                # Accumulate tool call fragments
                deltas = json.loads(chunk[len("\x00TOOL_DELTA\x00"):])
                for tc in deltas:
                    idx = tc.get("index", 0)
                    if idx not in tool_delta_accumulator:
                        tool_delta_accumulator[idx] = {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        }
                    acc = tool_delta_accumulator[idx]
                    if tc.get("id"):
                        acc["id"] += tc["id"]
                    fn = tc.get("function", {})
                    if fn.get("name"):
                        acc["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        acc["function"]["arguments"] += fn["arguments"]
            else:
                full_content.append(chunk)
                stream_callback(chunk)

        tool_calls = list(tool_delta_accumulator.values()) if tool_delta_accumulator else []
        # Also call stream_callback with None to signal end-of-stream
        stream_callback(None)
        return LLMResponse(
            content="".join(full_content),
            tool_calls=tool_calls,
            finish_reason="tool_calls" if tool_calls else "stop",
        )

    def _parse_response(self, data: Dict) -> LLMResponse:
        choice = data["choices"][0]
        msg = choice["message"]
        content = msg.get("content") or ""
        tool_calls = msg.get("tool_calls") or []
        finish_reason = choice.get("finish_reason", "stop")
        usage = data.get("usage", {})
        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
        )


def build_provider(provider_config: Dict) -> OpenAICompatibleProvider:
    """Factory — currently all providers use the OpenAI-compatible path."""
    ptype = provider_config.get("type", "openai_compatible")
    if ptype == "openai_compatible":
        return OpenAICompatibleProvider(provider_config)
    raise ValueError(f"Unknown provider type: {ptype!r}")
