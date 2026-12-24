"""Validated read-only tools backed by existing PULSE services."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone
import secrets
from typing import Any, Callable

from ..finance import store as finance_store
from ..entertainment import store as entertainment_store
from ..integrations import analytics_properties
from ..news import store as news_store
from ..private_integrations import analytics_report, calendar_events
from ..private_integrations import gmail_messages
from ..sports import store as sports_store
from ..weather import store as weather_store
from .permissions import PermissionPolicy


class ToolError(RuntimeError):
    pass


class ToolRegistry:
    def __init__(self, timeout_seconds: float = 8.0) -> None:
        self.timeout_seconds = timeout_seconds
        self.policy = PermissionPolicy()
        self._pending: dict[str, dict[str, Any]] = {}
        self._tools: dict[str, tuple[dict[str, Any], Callable[..., Any]]] = {
            "weather.read": ({"location": {"type": "string", "maxLength": 100}}, self._weather),
            "calendar.read": ({"start": {"type": "string", "maxLength": 40}, "end": {"type": "string", "maxLength": 40}}, self._calendar),
            "news.read": ({"category": {"type": "string", "maxLength": 40}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, self._news),
            "finance.read": ({}, self._finance),
            "analytics.read": ({"property_id": {"type": "string", "maxLength": 30}, "days": {"type": "integer", "minimum": 1, "maximum": 90}}, self._analytics),
            "pulse.read": ({"module": {"type": "string", "maxLength": 30}, "location": {"type": "string", "maxLength": 100}, "limit": {"type": "integer", "minimum": 1, "maximum": 20}}, self._pulse_read),
            "pulse.modify": ({"module": {"type": "string", "maxLength": 30}, "operation": {"type": "string", "maxLength": 50}, "arguments": {"type": "object"}}, self._pulse_modify),
        }

    def schemas(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": name, "description": self._description(name), "parameters": {"type": "object", "properties": properties, "additionalProperties": False}}} for name, (properties, _) in self._tools.items()]

    def _description(self, name: str) -> str:
        return {"weather.read": "Pobierz aktualną pogodę i prognozę dla lokalizacji.", "calendar.read": "Odczytaj wydarzenia z read-only kalendarza.", "news.read": "Pobierz najnowsze artykuły z News Center.", "finance.read": "Pobierz dostępne snapshoty danych finansowych.", "analytics.read": "Pobierz read-only raport GA4.", "pulse.read": "Odczytaj dane dowolnego modułu PULSE: dashboard, news, sports, finance, weather, entertainment, analytics, gmail, calendar lub jarvis. Nigdy nie zwracaj sekretów, tokenów ani surowej bazy.", "pulse.modify": "Zaproponuj zmianę w PULSE. To narzędzie nigdy nie wykonuje zmiany bez jawnego potwierdzenia użytkownika."}[name]

    def execute(self, name: str, arguments: dict[str, Any], conversation_id: str | None = None) -> dict[str, Any]:
        if name not in self._tools:
            self.policy.check(name)
            raise ToolError("Nieznane narzędzie.")
        self.policy.check(name, PermissionPolicy.CONFIRM_REQUIRED if name == "pulse.modify" else PermissionPolicy.READ_ONLY)
        properties, function = self._tools[name]
        clean: dict[str, Any] = {}
        for key, value in arguments.items():
            if key not in properties:
                raise ToolError("Nieprawidłowy argument narzędzia.")
            definition = properties[key]
            if definition["type"] == "string" and (not isinstance(value, str) or len(value) > definition["maxLength"]):
                raise ToolError("Nieprawidłowa wartość argumentu.")
            if definition["type"] == "integer" and (not isinstance(value, int) or not definition["minimum"] <= value <= definition["maximum"]):
                raise ToolError("Nieprawidłowa wartość argumentu.")
            if definition["type"] == "object" and not isinstance(value, dict):
                raise ToolError("Nieprawidłowe argumenty zmiany.")
            clean[key] = value
        if name == "pulse.modify":
            return function(**clean, conversation_id=conversation_id)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(function, **clean).result(timeout=self.timeout_seconds)
            return {"status": "ok", "data": result}
        except FutureTimeoutError as error:
            raise ToolError("Narzędzie przekroczyło limit czasu.") from error
        except PermissionError:
            raise
        except Exception as error:
            raise ToolError("Nie udało się pobrać danych narzędzia.") from error

    def _weather(self, location: str = "Skawina") -> Any:
        return weather_store.get(location=location)

    def _calendar(self, start: str | None = None, end: str | None = None) -> Any:
        return calendar_events(start=start, end=end)

    def _news(self, category: str | None = None, limit: int = 5) -> Any:
        return news_store.list_articles(category=category or None, limit=limit, offset=0)

    def _finance(self) -> Any:
        return finance_store.quotes()

    def _analytics(self, property_id: str | None = None, days: int = 7) -> Any:
        if property_id and property_id not in {item["id"] for item in analytics_properties()}:
            raise ToolError("Wybrana właściwość Analytics nie jest skonfigurowana.")
        return analytics_report(property_id, days)

    def _pulse_read(self, module: str, location: str = "Skawina", limit: int = 10) -> Any:
        readers = {
            "dashboard": lambda: {"news": news_store.list_articles(limit=min(limit, 10)), "finance": finance_store.quotes(), "weather": weather_store.get(location=location)},
            "news": lambda: news_store.list_articles(limit=min(limit, 20)),
            "sports": sports_store.overview,
            "finance": finance_store.quotes,
            "weather": lambda: weather_store.get(location=location),
            "entertainment": lambda: entertainment_store.trending("all", "week"),
            "analytics": lambda: analytics_report(None, 7),
            "gmail": lambda: gmail_messages(limit=min(limit, 20)),
            "calendar": lambda: calendar_events(),
            "jarvis": lambda: {"status": "ok", "tools": self.schemas()},
        }
        reader = readers.get(module.strip().lower())
        if not reader:
            raise ToolError("Nieznany moduł PULSE do odczytu.")
        return reader()

    def _pulse_modify(self, module: str, operation: str, arguments: dict[str, Any], conversation_id: str | None = None) -> dict[str, Any]:
        allowed = {"sports.favorite.add", "sports.favorite.remove"}
        action = f"{module.strip().lower()}.{operation.strip().lower()}"
        if action not in allowed:
            raise ToolError("Ta modyfikacja nie jest jeszcze dostępna przez JARVIS.")
        token = secrets.token_urlsafe(24)
        self._pending[token] = {"conversation_id": conversation_id, "action": action, "arguments": arguments, "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5)}
        return {"status": "confirmation_required", "confirmation_id": token, "message": "Zmiana nie została wykonana. Wymaga jawnego potwierdzenia użytkownika."}

    def confirm(self, confirmation_id: str, conversation_id: str | None = None) -> dict[str, Any]:
        pending = self._pending.pop(confirmation_id, None)
        if not pending or pending["expires_at"] < datetime.now(timezone.utc) or (pending["conversation_id"] and pending["conversation_id"] != conversation_id):
            raise ToolError("Potwierdzenie jest nieprawidłowe, wygasło albo należy do innej rozmowy.")
        if pending["action"] == "sports.favorite.add":
            return sports_store.add_favorite(pending["arguments"])
        if pending["action"] == "sports.favorite.remove":
            return sports_store.remove_favorite(int(pending["arguments"].get("favorite_id", 0)))
        raise ToolError("Nieznana modyfikacja.")
