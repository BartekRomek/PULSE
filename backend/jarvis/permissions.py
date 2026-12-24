"""Tool permission policy for JARVIS."""
from __future__ import annotations


class PermissionPolicy:
    READ_ONLY = "read"
    CONFIRM_REQUIRED = "write"

    def __init__(self) -> None:
        self.allowed = {"weather.read", "calendar.read", "news.read", "finance.read", "analytics.read", "pulse.read"}
        self.confirmable = {"pulse.modify"}

    def allows(self, tool_name: str, operation: str = READ_ONLY) -> bool:
        return (operation == self.READ_ONLY and tool_name in self.allowed) or (operation == self.CONFIRM_REQUIRED and tool_name in self.confirmable)

    def check(self, tool_name: str, operation: str = READ_ONLY) -> None:
        if not self.allows(tool_name, operation):
            raise PermissionError("To działanie wymaga dodatkowego potwierdzenia użytkownika.")
