"""Типы публичного контракта пользовательских hooks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

HOOK_SCHEMA_VERSION = 1  # версия JSON-контракта события

# события, которые харнесс рассылает хукам
HOOK_EVENTS = {
    "SessionStart",
    "PreModelCall",
    "PostModelCall",
    "PreToolUse",
    "PostToolUse",
    "SessionEnd",
    "SessionError",
}


@dataclass(frozen=True)
class HookEvent:
    """Одно событие харнесса, которое пользовательский хук получает в stdin."""

    name: str  # имя события
    kind: str  # вид сессии: ask или run
    trace_id: str  # идентификатор trace
    data: dict[str, Any]  # данные события

    def as_dict(self) -> dict[str, Any]:
        """Передаем hook-скрипту стабильный JSON-контракт события."""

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
    """Решение, которое выносит исполняемый хук (продолжить выполнение 
       или заблокировать действие)."""

    ok: bool = True  # продолжить выполнение
    block: str = ""  # текст блокировки
    message: str = ""  # сообщение для trace


class HookProvider(Protocol):
    """Минимальный provider, который обрабатывает одно событие."""

    id: str  # идентификатор hook

    def matches(self, event: HookEvent) -> bool:
        """Проверяем, должен ли provider увидеть это событие."""

        ...

    def handle(self, event: HookEvent) -> HookDecision:
        """Выполняем hook и возвращаем принятое на его уровне решение."""

        ...
