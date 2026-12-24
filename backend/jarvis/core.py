"""Provider-neutral JARVIS orchestration with bounded read-only tool calls."""
from __future__ import annotations

import json
import time
from typing import Any
from collections.abc import Iterator

from .conversation import ConversationManager
from .providers import ProviderError, ProviderRegistry
from .tools import ToolError, ToolRegistry


class JarvisCore:
    SYSTEM_PROMPT = (
        "Jesteś JARVIS, osobistym asystentem użytkownika w środowisku PULSE. "
        "Odpowiadasz domyślnie po polsku, spokojnie, profesjonalnie, naturalnie i rzeczowo. "
        "Nie przedstawiaj się jako Qwen i nie opisuj swojej architektury, chyba że użytkownik o to zapyta. "
        "Masz bezpieczny odczyt danych dostępnych w modułach PULSE przez narzędzie pulse.read; nigdy nie ujawniaj sekretów, tokenów OAuth ani surowej bazy. "
        "Modyfikacje wolno tylko zaproponować przez pulse.modify. Nie twierdź, że zmiana została wykonana: zawsze wymagaj jawnego potwierdzenia użytkownika. "
        "Zwracaj użytkownikowi tylko końcową odpowiedź, bez znaczników thinking, surowego JSON ani technicznych metadanych."
    )
    def __init__(self) -> None:
        self.providers = ProviderRegistry()
        self.conversations = ConversationManager()
        self.tools = ToolRegistry()

    def status(self) -> dict[str, Any]:
        return {"provider": self.providers.status(), "tools": [tool["function"]["name"] for tool in self.tools.schemas()], "memory": "ephemeral conversation context only"}

    def reset(self, conversation_id: str) -> bool:
        return self.conversations.reset(conversation_id)

    def confirm(self, confirmation_id: str, conversation_id: str | None = None) -> dict[str, Any]:
        try:
            return {"status": "ok", "result": self.tools.confirm(confirmation_id, conversation_id)}
        except ToolError as error:
            return {"status": "error", "message": str(error)}

    @staticmethod
    def _final_answer(content: Any) -> str:
        answer = str(content or "")
        while "<think>" in answer and "</think>" in answer:
            start = answer.index("<think>")
            end = answer.index("</think>", start) + len("</think>")
            answer = answer[:start] + answer[end:]
        return answer.strip()

    def chat(self, message: str, conversation_id: str | None = None, provider_name: str | None = None) -> dict[str, Any]:
        if not message.strip() or len(message) > 4000:
            return {"status": "error", "message": "Wiadomość musi zawierać od 1 do 4000 znaków."}
        identifier, history = self.conversations.get_or_create(conversation_id)
        messages = [{"role": "system", "content": self.SYSTEM_PROMPT}] + history + [{"role": "user", "content": message.strip()}]
        provider = self.providers.get(provider_name)
        tools_used: list[str] = []
        confirmations: list[str] = []
        try:
            for _ in range(3):
                result = provider.chat(messages, self.tools.schemas())
                assistant = result.get("message", {})
                tool_calls = assistant.get("tool_calls") or []
                messages.append(assistant)
                if not tool_calls:
                    answer = self._final_answer(assistant.get("content"))
                    if not answer:
                        answer = "Model nie zwrócił odpowiedzi tekstowej."
                    self.conversations.append(identifier, {"role": "user", "content": message.strip()}, {"role": "assistant", "content": answer})
                    return {"status": "ok", "conversation_id": identifier, "answer": answer, "provider": provider.name, "model": result.get("model"), "tools_used": tools_used, "confirmations": confirmations}
                for call in tool_calls:
                    name = call.get("function", {}).get("name", "")
                    raw_args = call.get("function", {}).get("arguments", {})
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    try:
                        tool_result = self.tools.execute(name, arguments if isinstance(arguments, dict) else {}, identifier)
                    except (ToolError, PermissionError) as error:
                        tool_result = {"status": "error", "message": str(error)}
                    tools_used.append(name)
                    if tool_result.get("status") == "confirmation_required" and tool_result.get("confirmation_id"):
                        confirmations.append(tool_result["confirmation_id"])
                    messages.append({"role": "tool", "content": json.dumps(tool_result, ensure_ascii=False)})
            return {"status": "error", "conversation_id": identifier, "message": "Przekroczono limit wywołań narzędzi."}
        except ProviderError as error:
            return {"status": "error", "conversation_id": identifier, "message": str(error), "provider": provider.name, "tools_used": tools_used}
        except (ValueError, TypeError, json.JSONDecodeError):
            return {"status": "error", "conversation_id": identifier, "message": "Model zwrócił nieprawidłowe wywołanie narzędzia.", "provider": provider.name, "tools_used": tools_used}

    def stream_chat(self, message: str, conversation_id: str | None = None, provider_name: str | None = None) -> Iterator[dict[str, Any]]:
        if not message.strip() or len(message) > 4000:
            yield {"event": "error", "message": "Wiadomość musi zawierać od 1 do 4000 znaków."}
            return
        identifier, history = self.conversations.get_or_create(conversation_id)
        messages = [{"role": "system", "content": self.SYSTEM_PROMPT}] + history + [{"role": "user", "content": message.strip()}]
        provider = self.providers.get(provider_name)
        tools_used: list[str] = []
        confirmations: list[str] = []
        started = time.perf_counter()
        first_token = None
        yield {"event": "meta", "conversation_id": identifier, "provider": provider.name}
        try:
            for _ in range(3):
                assistant: dict[str, Any] = {"role": "assistant", "content": ""}
                tool_calls: list[dict[str, Any]] = []
                model = None
                eval_count = 0
                eval_duration = 0
                for event in provider.stream_chat(messages, self.tools.schemas()):
                    if event["type"] == "token":
                        if first_token is None:
                            first_token = time.perf_counter()
                        assistant["content"] += event["content"]
                        yield {"event": "token", "content": event["content"]}
                    elif event["type"] == "tool_calls":
                        tool_calls.extend(event["tool_calls"])
                    elif event["type"] == "done":
                        model = event.get("model")
                        eval_count = event.get("eval_count", 0)
                        eval_duration = event.get("eval_duration", 0)
                if not tool_calls:
                    answer = self._final_answer(assistant.get("content")) or "Model nie zwrócił odpowiedzi tekstowej."
                    self.conversations.append(identifier, {"role": "user", "content": message.strip()}, {"role": "assistant", "content": answer})
                    elapsed = time.perf_counter() - started
                    tokens_per_second = (eval_count / (eval_duration / 1_000_000)) if eval_duration else 0
                    yield {"event": "done", "status": "ok", "conversation_id": identifier, "answer": answer, "provider": provider.name, "model": model, "tools_used": tools_used, "confirmations": confirmations, "metrics": {"time_to_first_token_ms": round(((first_token or time.perf_counter()) - started) * 1000, 1), "total_ms": round(elapsed * 1000, 1), "tokens_per_second": round(tokens_per_second, 2)}}
                    return
                assistant["tool_calls"] = tool_calls
                messages.append(assistant)
                for call in tool_calls:
                    name = call.get("function", {}).get("name", "")
                    raw_args = call.get("function", {}).get("arguments", {})
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    try:
                        tool_result = self.tools.execute(name, arguments if isinstance(arguments, dict) else {}, identifier)
                    except (ToolError, PermissionError) as error:
                        tool_result = {"status": "error", "message": str(error)}
                    tools_used.append(name)
                    if tool_result.get("status") == "confirmation_required" and tool_result.get("confirmation_id"):
                        confirmations.append(tool_result["confirmation_id"])
                    messages.append({"role": "tool", "content": json.dumps(tool_result, ensure_ascii=False)})
            yield {"event": "error", "conversation_id": identifier, "message": "Przekroczono limit wywołań narzędzi."}
        except ProviderError as error:
            yield {"event": "error", "conversation_id": identifier, "message": str(error), "provider": provider.name}
        except (ValueError, TypeError, json.JSONDecodeError):
            yield {"event": "error", "conversation_id": identifier, "message": "Model zwrócił nieprawidłowe wywołanie narzędzia.", "provider": provider.name}
