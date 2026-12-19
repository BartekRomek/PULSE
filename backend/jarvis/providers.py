"""Provider abstractions for JARVIS language models."""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from collections.abc import Iterator
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

LOGGER = logging.getLogger("pulse.jarvis.ollama")


class ProviderError(RuntimeError):
    """A safe, user-facing provider failure without secret details."""


def _safe_error_detail(error: urllib.error.HTTPError) -> str:
    """Extract only Ollama's short error field; never expose request content."""
    try:
        raw = error.read(2048).decode("utf-8", "replace")
        parsed = json.loads(raw)
        detail = parsed.get("error", "") if isinstance(parsed, dict) else ""
    except (OSError, UnicodeError, json.JSONDecodeError):
        detail = ""
    detail = re.sub(r"\s+", " ", str(detail)).strip()
    return detail[:300]


def _payload_summary(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Return diagnostic fields without logging messages, prompts, or arguments."""
    if not payload:
        return {"has_payload": False}
    options = payload.get("options")
    return {
        "has_payload": True,
        "model": payload.get("model"),
        "stream": payload.get("stream"),
        "think": payload.get("think"),
        "keep_alive": payload.get("keep_alive"),
        "num_predict": options.get("num_predict") if isinstance(options, dict) else None,
        "message_count": len(payload.get("messages", [])) if isinstance(payload.get("messages"), list) else None,
        "tool_count": len(payload.get("tools", [])) if isinstance(payload.get("tools"), list) else 0,
    }


class ProviderInterface(ABC):
    name: str

    @abstractmethod
    def available(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def stream_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        raise NotImplementedError


@dataclass
class OllamaProvider(ProviderInterface):
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:1.7b"
    fallback_model: str = "qwen3:8b"
    name: str = "ollama"

    def __post_init__(self) -> None:
        self.base_url = os.getenv("JARVIS_OLLAMA_URL", self.base_url).rstrip("/")
        self.model = os.getenv("JARVIS_OLLAMA_MODEL", self.model).strip()
        self.fallback_model = os.getenv("JARVIS_OLLAMA_FALLBACK_MODEL", self.fallback_model).strip()

    def _request(self, path: str, payload: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
        LOGGER.info("ollama_request_start stage=request path=%s %s", path, _payload_summary(payload))
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": "PULSE-JARVIS/0.1"},
            method="POST" if payload is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                LOGGER.info("ollama_response stage=request path=%s status=%s", path, response.status)
                return json.loads(response.read())
        except TimeoutError as error:
            raise ProviderError("Ollama przekroczyła limit czasu odpowiedzi.") from error
        except urllib.error.HTTPError as error:
            detail = _safe_error_detail(error)
            LOGGER.warning("ollama_http_error stage=request path=%s status=%s detail=%s", path, error.code, detail or "unavailable")
            suffix = f": {detail}" if detail else "."
            raise ProviderError(f"Ollama zwróciła błąd HTTP {error.code}{suffix}") from error
        except urllib.error.URLError as error:
            LOGGER.warning("ollama_connection_error stage=request path=%s reason=%s", path, str(error.reason)[:160])
            if isinstance(error.reason, TimeoutError):
                raise ProviderError("Ollama przekroczyła limit czasu odpowiedzi.") from error
            raise ProviderError("Lokalny serwer Ollama jest niedostępny.") from error
        except json.JSONDecodeError as error:
            raise ProviderError("Ollama nie zwróciła poprawnej odpowiedzi.") from error

    def available(self) -> dict[str, Any]:
        try:
            tags = self._request("/api/tags", timeout=5)
            models = [item.get("name") for item in tags.get("models", []) if item.get("name")]
            candidates = [candidate for candidate in (self.model, self.fallback_model) if candidate]
            selected = next((candidate for candidate in candidates if candidate in models), "")
            model_available = selected in models
            return {"available": model_available, "model": selected, "models": models, "configured_model": self.model, "fallback_model": self.fallback_model, **({} if model_available else {"message": f"Modele {self.model or 'qwen3:1.7b'} ani fallback {self.fallback_model or 'qwen3:8b'} nie są dostępne w Ollama."})}
        except ProviderError as error:
            return {"available": False, "model": self.model, "models": [], "configured_model": self.model, "fallback_model": self.fallback_model, "message": str(error)}

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        status = self.available()
        if not status["available"]:
            raise ProviderError(status.get("message") or "Ollama nie ma pobranego modelu.")
        model = self.model or status["model"]
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "think": False, "keep_alive": "24h", "options": {"temperature": 0.4, "num_predict": 512}}
        if tools:
            payload["tools"] = tools
        response = self._request("/api/chat", payload, timeout=float(os.getenv("JARVIS_OLLAMA_TIMEOUT_SECONDS", "120")))
        message = response.get("message") or {}
        if not isinstance(message, dict):
            raise ProviderError("Ollama zwróciła nieprawidłowy format wiadomości.")
        return {"message": message, "model": response.get("model", model), "done": response.get("done", True)}

    def stream_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        status = self.available()
        if not status["available"]:
            raise ProviderError(status.get("message") or "Ollama nie ma pobranego modelu.")
        model = self.model or status["model"]
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": True, "think": False, "keep_alive": "24h", "options": {"temperature": 0.4, "num_predict": 512}}
        if tools:
            payload["tools"] = tools
        LOGGER.info("ollama_request_start stage=stream path=/api/chat %s", _payload_summary(payload))
        request = urllib.request.Request(f"{self.base_url}/api/chat", data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json", "User-Agent": "PULSE-JARVIS/0.1"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=float(os.getenv("JARVIS_OLLAMA_TIMEOUT_SECONDS", "120"))) as response:
                LOGGER.info("ollama_response stage=stream path=/api/chat status=%s", response.status)
                for raw_line in response:
                    if not raw_line.strip():
                        continue
                    try:
                        item = json.loads(raw_line)
                    except json.JSONDecodeError as error:
                        raise ProviderError("Ollama zwróciła nieprawidłowy fragment streamu.") from error
                    message = item.get("message") or {}
                    if message.get("content"):
                        yield {"type": "token", "content": message["content"]}
                    if message.get("tool_calls"):
                        yield {"type": "tool_calls", "tool_calls": message["tool_calls"]}
                    if item.get("done"):
                        yield {"type": "done", "model": item.get("model", model), "eval_count": item.get("eval_count", 0), "eval_duration": item.get("eval_duration", 0)}
        except urllib.error.HTTPError as error:
            detail = _safe_error_detail(error)
            LOGGER.warning("ollama_http_error stage=stream path=/api/chat status=%s detail=%s", error.code, detail or "unavailable")
            suffix = f": {detail}" if detail else "."
            raise ProviderError(f"Ollama zwróciła błąd HTTP {error.code}{suffix}") from error
        except urllib.error.URLError as error:
            LOGGER.warning("ollama_connection_error stage=stream path=/api/chat reason=%s", str(error.reason)[:160])
            raise ProviderError("Lokalny serwer Ollama jest niedostępny.") from error
        except TimeoutError as error:
            raise ProviderError("Ollama przekroczyła limit czasu odpowiedzi.") from error


class UnsupportedProvider(ProviderInterface):
    """Configuration placeholder; it never silently calls a paid provider."""

    def __init__(self, name: str) -> None:
        self.name = name

    def available(self) -> dict[str, Any]:
        return {"available": False, "message": f"Provider {self.name} nie jest jeszcze aktywowany."}

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        raise ProviderError(f"Provider {self.name} nie jest jeszcze aktywowany.")

    def stream_chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        raise ProviderError(f"Provider {self.name} nie jest jeszcze aktywowany.")


class ProviderRegistry:
    def __init__(self) -> None:
        self.providers = {
            "ollama": OllamaProvider(),
            "openai": UnsupportedProvider("openai"),
            "anthropic": UnsupportedProvider("anthropic"),
            "gemini": UnsupportedProvider("gemini"),
        }

    def get(self, name: str | None = None) -> ProviderInterface:
        selected = name or os.getenv("JARVIS_PROVIDER", "ollama")
        return self.providers.get(selected, self.providers["ollama"])

    def status(self) -> dict[str, Any]:
        return {name: provider.available() for name, provider in self.providers.items()}
