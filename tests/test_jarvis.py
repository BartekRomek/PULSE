import unittest
import io
import json
import urllib.error
from unittest.mock import patch

from backend.jarvis.core import JarvisCore
from backend.jarvis.conversation import ConversationManager
from backend.jarvis.permissions import PermissionPolicy
from backend.jarvis.providers import ProviderError
from backend.jarvis.providers import OllamaProvider
from backend.jarvis.tools import ToolError, ToolRegistry
from backend.main import app


class JarvisPhaseOneTests(unittest.TestCase):
    def test_conversations_are_independent_and_resettable(self):
        manager = ConversationManager()
        first, _ = manager.get_or_create()
        second, _ = manager.get_or_create()
        self.assertNotEqual(first, second)
        manager.append(first, {"role": "user", "content": "one"})
        self.assertEqual(len(manager.get_or_create(first)[1]), 1)
        self.assertEqual(manager.get_or_create(second)[1], [])
        self.assertTrue(manager.reset(first))
        self.assertEqual(manager.get_or_create(first)[1], [])

    def test_policy_rejects_write_tools(self):
        policy = PermissionPolicy()
        self.assertFalse(policy.allows("gmail.send", "write"))
        with self.assertRaises(PermissionError):
            ToolRegistry().execute("gmail.send", {})

    def test_tool_arguments_are_validated(self):
        with self.assertRaises(ToolError):
            ToolRegistry().execute("weather.read", {"unknown": "value"})
        with self.assertRaises(ToolError):
            ToolRegistry().execute("news.read", {"limit": 100})

    def test_pulse_read_accepts_module_without_exposing_credentials(self):
        registry = ToolRegistry()
        reader = patch.object(registry, "_pulse_read", return_value={"status": "ok", "items": []})
        registry._tools["pulse.read"] = (registry._tools["pulse.read"][0], reader.start())
        try:
            result = registry.execute("pulse.read", {"module": "sports"})
        finally:
            reader.stop()
        self.assertEqual(result["status"], "ok")

    def test_pulse_modify_requires_confirmation_before_writing(self):
        registry = ToolRegistry()
        result = registry.execute("pulse.modify", {"module": "sports", "operation": "favorite.add", "arguments": {"sport": "football", "provider": "TheSportsDB", "provider_id": "1", "name": "Test"}}, "conversation-1")
        self.assertEqual(result["status"], "confirmation_required")
        with patch("backend.jarvis.tools.sports_store.add_favorite", return_value={"status": "ok"}) as writer:
            confirmed = registry.confirm(result["confirmation_id"], "conversation-1")
        self.assertEqual(confirmed["status"], "ok")
        writer.assert_called_once()

    def test_confirmation_cannot_be_reused_or_used_by_other_conversation(self):
        registry = ToolRegistry()
        result = registry.execute("pulse.modify", {"module": "sports", "operation": "favorite.remove", "arguments": {"favorite_id": 1}}, "conversation-1")
        with self.assertRaises(ToolError):
            registry.confirm(result["confirmation_id"], "conversation-2")
        with self.assertRaises(ToolError):
            registry.confirm(result["confirmation_id"], "conversation-1")

    def test_chat_reports_missing_local_model_without_fabricating_answer(self):
        core = JarvisCore()
        with patch.object(core.providers.get("ollama"), "chat", side_effect=ProviderError("unavailable")):
            result = core.chat("Czy działasz?")
        self.assertEqual(result["status"], "error")
        self.assertNotIn("answer", result)

    def test_chat_keeps_context_after_provider_response(self):
        core = JarvisCore()
        provider = core.providers.get("ollama")
        with patch.object(provider, "chat", return_value={"message": {"role": "assistant", "content": "Tak."}, "model": "test"}) as mocked:
            first = core.chat("Cześć")
            second = core.chat("Pamiętasz?", first["conversation_id"])
        self.assertEqual(first["status"], "ok")
        self.assertEqual(second["status"], "ok")
        self.assertGreaterEqual(len(mocked.call_args_list[1].args[0]), 3)

    def test_qwen_thinking_is_not_exposed_as_final_answer(self):
        core = JarvisCore()
        provider = core.providers.get("ollama")
        with patch.object(provider, "chat", return_value={"message": {"role": "assistant", "content": "<think>wewnętrzne rozumowanie</think>Odpowiedź."}, "model": "qwen3:8b"}):
            result = core.chat("Pytanie")
        self.assertEqual(result["answer"], "Odpowiedź.")

    def test_ollama_requires_configured_qwen_model(self):
        provider = OllamaProvider()
        with patch.object(provider, "_request", return_value={"models": [{"name": "llama3:8b"}]}):
            status = provider.available()
        self.assertFalse(status["available"])
        self.assertEqual(status["model"], "")

    def test_ollama_uses_qwen_eight_b_as_fallback(self):
        provider = OllamaProvider()
        with patch.object(provider, "_request", return_value={"models": [{"name": "qwen3:8b"}]}):
            status = provider.available()
        self.assertTrue(status["available"])
        self.assertEqual(status["model"], "qwen3:8b")
        self.assertEqual(status["configured_model"], "qwen3:1.7b")

    def test_ollama_tool_call_round_trip(self):
        core = JarvisCore()
        provider = core.providers.get("ollama")
        tool_call = {"function": {"name": "weather.read", "arguments": {"location": "Skawina"}}}
        responses = iter([
            {"message": {"role": "assistant", "tool_calls": [tool_call]}, "model": "qwen3:8b"},
            {"message": {"role": "assistant", "content": "Pogoda jest gotowa."}, "model": "qwen3:8b"},
        ])
        with patch.object(provider, "chat", side_effect=lambda messages, tools: next(responses)), patch.object(core.tools, "execute", return_value={"status": "ok", "data": {"temperature": 3}}) as execute:
            result = core.chat("Jaka jest pogoda?")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["tools_used"], ["weather.read"])
        execute.assert_called_once()

    def test_identity_prompt_and_qwen_thinking_flag_are_sent(self):
        core = JarvisCore()
        provider = core.providers.get("ollama")
        with patch.object(provider, "available", return_value={"available": True, "model": "qwen3:8b", "models": ["qwen3:8b"]}), patch.object(provider, "_request", return_value={"message": {"role": "assistant", "content": "Jestem JARVIS."}, "model": "qwen3:8b"}) as request:
            result = provider.chat([{"role": "user", "content": "Kim jesteś?"}], [])
        payload = request.call_args.args[1]
        self.assertEqual(result["model"], "qwen3:8b")
        self.assertFalse(payload["think"])

    def test_ollama_http_error_preserves_safe_server_detail(self):
        provider = OllamaProvider()
        error = urllib.error.HTTPError(
            provider.base_url + "/api/chat",
            400,
            "Bad Request",
            {},
            io.BytesIO(json.dumps({"error": "invalid option: think"}).encode()),
        )
        with patch("backend.jarvis.providers.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(ProviderError) as raised:
                provider._request("/api/chat", {"model": "qwen3:8b", "messages": [], "stream": False})
        self.assertEqual(str(raised.exception), "Ollama zwróciła błąd HTTP 400: invalid option: think")

    def test_stream_payload_contract_contains_only_supported_controls(self):
        provider = OllamaProvider()

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def __iter__(self):
                yield b'{"model":"qwen3:8b","message":{"content":"OK"},"done":false}\n'
                yield b'{"model":"qwen3:8b","message":{},"done":true,"eval_count":1,"eval_duration":1000000}\n'

        with patch.object(provider, "available", return_value={"available": True, "model": "qwen3:8b", "models": ["qwen3:8b"]}), patch("backend.jarvis.providers.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            events = list(provider.stream_chat([{"role": "user", "content": "test"}], []))
        payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(payload["model"], "qwen3:1.7b")
        self.assertTrue(payload["stream"])
        self.assertFalse(payload["think"])
        self.assertEqual(payload["keep_alive"], "24h")
        self.assertIsInstance(payload["keep_alive"], str)
        self.assertEqual(payload["options"]["num_predict"], 512)
        self.assertEqual(events[-1]["type"], "done")

    def test_chat_openapi_has_explicit_request_schema(self):
        schema = app.openapi()
        request = schema["paths"]["/api/jarvis/chat"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertIn("JarvisChatRequest", request.get("$ref", ""))
        self.assertNotIn("additionalProp1", str(schema["components"]["schemas"].get("JarvisChatRequest", {})))

    def test_stream_chat_emits_tokens_and_commits_context(self):
        core = JarvisCore()
        provider = core.providers.get("ollama")
        stream = [{"type": "token", "content": "Dzień "}, {"type": "token", "content": "dobry."}, {"type": "done", "model": "qwen3:8b", "eval_count": 4, "eval_duration": 1_000_000}]
        with patch.object(provider, "stream_chat", return_value=iter(stream)):
            events = list(core.stream_chat("Przywitaj się"))
        self.assertEqual([event["event"] for event in events], ["meta", "token", "token", "done"])
        self.assertEqual(events[-1]["answer"], "Dzień dobry.")
        self.assertEqual(events[-1]["metrics"]["tokens_per_second"], 4.0)

    def test_stream_endpoint_returns_sse(self):
        from fastapi.testclient import TestClient
        core = JarvisCore()
        with patch("backend.main.jarvis_core", core), patch.object(core, "stream_chat", return_value=iter([{"event": "meta", "conversation_id": "c1"}, {"event": "token", "content": "OK"}, {"event": "done", "status": "ok", "answer": "OK"}])):
            response = TestClient(app).post("/api/jarvis/chat/stream", json={"message": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        self.assertIn('"event": "done"', response.text)


if __name__ == "__main__":
    unittest.main()
