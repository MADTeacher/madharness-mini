"""Типы публичного контракта пользовательских hooks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

HOOK_SCHEMA_VERSION = 1  # версия JSON-контракта события

# события, которые харнесс рассылает hooks
HOOK_EVENTS = {
    "session_start",
    "before_model_call",
    "after_model_call",
    "before_tool_call",
    "after_tool_call",
    "session_end",
    "session_error",
}


@dataclass(frozen=True)
class HookEvent:
    """Одно событие харнесса, которое пользовательский hook получает в stdin."""

    name: str  # имя события
    kind: str  # вид сессии: ask или run
    trace_id: str  # идентификатор trace
    data: dict[str, Any]  # данные события

    def as_dict(self) -> dict[str, Any]:
        """Передаём hook-скрипту стабильный JSON-контракт события."""

        # собираем JSON-контракт для hook-скрипта
        return {
            "version": HOOK_SCHEMA_VERSION,
            "event": self.name,
            "kind": self.kind,
            "trace_id": self.trace_id,
            "data": self.data,
        }


@dataclass(frozen=True)
class HookDecision:
    """Решение hook: продолжить выполнение или заблокировать действие."""

    ok: bool = True  # продолжить выполнение
    block: str = ""  # текст блокировки
    message: str = ""  # сообщение для trace


class HookProvider(Protocol):
    """Минимальный provider, который обрабатывает одно событие hooks."""

    id: str  # идентификатор hook

    def matches(self, event: HookEvent) -> bool:
        """Проверяем, должен ли provider увидеть это событие."""

        ...

    def handle(self, event: HookEvent) -> HookDecision:
        """Выполняем hook и возвращаем решение для manager-а."""

        ...
