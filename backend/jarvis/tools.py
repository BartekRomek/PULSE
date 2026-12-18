"""Validated read-only tools backed by existing PULSE services."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from typing import Any, Callable

from ..finance import store as finance_store
from ..integrations import analytics_properties
from ..news import store as news_store
from ..private_integrations import analytics_report, calendar_events
from ..weather import store as weather_store
from .permissions import PermissionPolicy


class ToolError(RuntimeError):
    pass


class ToolRegistry:
    def __init__(self, timeout_seconds: float = 8.0) -> None:
        self.timeout_seconds = timeout_seconds
        self.policy = PermissionPolicy()
        self._tools: dict[str, tuple[dict[str, Any], Callable[..., Any]]] = {
            "weather.read": ({"location": {"type": "string", "maxLength": 100}}, self._weather),
            "calendar.read": ({"start": {"type": "string", "maxLength": 40}, "end": {"type": "string", "maxLength": 40}}, self._calendar),
            "news.read": ({"category": {"type": "string", "maxLength": 40}, "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, self._news),
            "finance.read": ({}, self._finance),
            "analytics.read": ({"property_id": {"type": "string", "maxLength": 30}, "days": {"type": "integer", "minimum": 1, "maximum": 90}}, self._analytics),
        }

    def schemas(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": name, "description": self._description(name), "parameters": {"type": "object", "properties": properties, "additionalProperties": False}}} for name, (properties, _) in self._tools.items()]

    def _description(self, name: str) -> str:
        return {"weather.read": "Pobierz aktualną pogodę i prognozę dla lokalizacji.", "calendar.read": "Odczytaj wydarzenia z read-only kalendarza.", "news.read": "Pobierz najnowsze artykuły z News Center.", "finance.read": "Pobierz dostępne snapshoty danych finansowych.", "analytics.read": "Pobierz read-only raport GA4."}[name]

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.policy.check(name)
        if name not in self._tools:
            raise ToolError("Nieznane narzędzie.")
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
            clean[key] = value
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
