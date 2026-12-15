"""Инструмент делегирования из родительского агента субагентам."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from ..tools.context import ToolContext
from ..tools.specs import ToolSpec
from ..utils import fail, obj, strp
from .types import Subagent, SubagentIndex

SubagentRunner = Callable[[ToolContext, Subagent, dict[str, Any]], dict[str, Any]]


class OrchestratorToolProvider:
    """Добавляет родительскому агенту инструмент делегирования."""

    def __init__(self, index: SubagentIndex, runner: SubagentRunner):
        self.index = index  # каталог субагентов
        self.runner = runner  # функция запуска из loop.py

    def specs(self, ctx: ToolContext) -> Iterable[ToolSpec]:
        """Возвращаем `delegate_task`, только если в каталоге есть субагенты."""

        # без субагентов инструмент не регистрируем
        if not self.index.subagents:
            return []
        # описываем delegate_task со списком ролей
        return [
            ToolSpec(
                "delegate_task",
                _delegate_description(self.index),
                obj(
                    {
                        "subagent": {
                            "type": "string",
                            "description": "Built-in role or project-local subagent name.",
                            "enum": self.index.names(),
                        },
                        "task": strp(
                            req=True,
                            desc="Small self-contained task for the subagent.",
                        ),
                        "context": strp(
                            "",
                            "Short parent context, constraints, or decisions the subagent should know.",
                        ),
                        "profile": {
                            "type": "string",
                            "description": "Optional requested profile. read-only can downgrade writable subagents; writable cannot upgrade read-only subagents.",
                            "enum": ["read-only", "writable"],
                        },
                    },
                    ["subagent", "task"],
                ),
                self.delegate,
            )
        ]

    def delegate(
        self,
        ctx: ToolContext,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """Находим субагента и передаём его функции запуска из loop.py."""

        # берем имя субагента из аргументов
        name = str(args.get("subagent") or "").strip()
        subagent = self.index.subagents.get(name)
        # неизвестное имя приводит к ошибке
        if not subagent:
            return fail("delegate_task", f"unknown subagent: {name}")

        # передаём на исполнение запуск функции из loop.py
        return self.runner(ctx, subagent, args)


def effective_tools(
    subagent: Subagent,
    requested_profile: str = "",
) -> tuple[str, ...]:
    """Считаем итоговый список разрешенных инструментов с учётом безопасного понижения прав."""

    # профиль должен быть корректным и содержать только read-only и writable
    if requested_profile and requested_profile not in {"read-only", "writable"}:
        raise RuntimeError(
            f"invalid requested profile: {requested_profile}",
        )
    # writable нельзя запросить для read-only роли
    if requested_profile == "writable" and subagent.profile != "writable":
        raise RuntimeError(
            f"subagent is not writable: {subagent.name}",
        )
    tools = list(subagent.tools)
    # read-only вырезает пишущие инструменты
    if requested_profile == "read-only":
        denied = {"apply_patch", "write_file", "run_shell"}
        tools = [name for name in tools if name not in denied]
    return tuple(tools)


def _delegate_description(index: SubagentIndex) -> str:
    """Готовим краткое описание инструмента delegate_task 
       со списком доступных исполнителей."""

    lines = [
        "Delegate a small task to a built-in or project-local subagent.",
        "The subagent runs in its own context with its own local trace.",
        "Available subagents:",
    ]
    # перечисляем доступных исполнителей
    for name in index.names():
        item = index.subagents[name]
        lines.append(f"- {item.name} ({item.profile}): {item.description}")
    return "\n".join(lines)
