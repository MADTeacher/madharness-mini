"""Запуск делегированного агентского цикла для субагентов."""

from __future__ import annotations

from typing import Any

from ..config import Config
from ..context import ContextFragment
from ..context.bootstrap import base_context
from ..hooks import HookManager
from ..model import ModelClient
from ..model_loop import emit_session_error, run_model_loop
from ..tools import ToolRegistry
from ..trace import Trace
from ..utils import fail, ok
from .runtime import summarize_subagent_trace, trace_path_for_observation
from .tools import effective_tools
from .types import Subagent


def run_subagent(
    cfg: Config,
    client: ModelClient,
    parent_trace: Trace,
    subagent: Subagent,
    args: dict[str, Any],
    hooks: HookManager | None = None,
) -> dict[str, Any]:
    """Запускаем делегированный агентский цикл с локальной трассой и
    своим списком доступных субагенту инструментов."""

    # извлекаем поставленную главным агентом задачу
    task = str(args.get("task") or "").strip()
    # если задачи нет — возвращаем ошибку
    if not task:
        return fail("delegate_task", "empty subagent task", subagent=subagent.name)
    # извлекаем профиль, запрошенный родителем
    requested_profile = str(args.get("profile") or "").strip()
    # подготавливаем итоговый список разрешенных инструментов
    try:
        allowed_tools = effective_tools(subagent, requested_profile)
    except RuntimeError as exc:
        return fail("delegate_task", str(exc), subagent=subagent.name)
    # Формируем локальную трассу для записи сессии субагента
    sub_trace = parent_trace.child("subagent", f"subagent-{subagent.name}")

    # при наличии хуков их менеджер получает локальную трассу, благодаря чему
    # события хуков субагента не смешиваются с событиями
    # родительской сессии
    sub_hooks = hooks.with_trace(sub_trace) if hooks else None

    # если менеджер хуков передан, он получает событие SessionStart с
    # источником запуска "subagent". В данных события указаны
    # имя роли, фрагмент задачи и идентификатор родительской трассы
    if sub_hooks:
        sub_hooks.emit(
            "SessionStart",
            kind="subagent",
            data={
                "subagent": subagent.name,
                "task_preview": task[:1000],
                "parent_trace_id": parent_trace.id,
            },
        )
    # путь к трассе для наблюдения
    trace_path = trace_path_for_observation(sub_trace.path, cfg.cwd)
    # добавляем событие старта субагента в родительскую трассу
    parent_trace.write(
        "subagent_started",
        name=subagent.name,
        profile=requested_profile or subagent.profile,
        trace_id=sub_trace.id,
        trace_path=trace_path,
    )
    # запускаем субагента
    try:
        loop_result = _run_subagent_loop(
            cfg,
            client,
            sub_trace,
            subagent,
            task,
            str(args.get("context") or "").strip(),
            allowed_tools,
            sub_hooks,
        )
    except RuntimeError as exc:
        # фиксируем ошибку в трассе и возвращаем неуспешный результат
        parent_trace.write(
            "subagent_failed",
            name=subagent.name,
            trace_id=sub_trace.id,
            trace_path=trace_path,
            error=str(exc),
        )

        # при наличии менеджера хуков ошибка субагента дополнительно
        # передается им как событие SessionError с типом источника
        # события – "subagent"
        if sub_hooks:
            emit_session_error(sub_hooks, "subagent", exc)
        return fail(
            "delegate_task",
            f"subagent failed: {exc}",
            subagent=subagent.name,
            subagent_trace_id=sub_trace.id,
            subagent_trace_path=trace_path,
        )
    # формируем итоговую сводку на основе записей в локальной трассе
    summary = summarize_subagent_trace(sub_trace.path)
    # добавляем в родительскую трассу событие о завершении работы субагента
    parent_trace.write(
        "subagent_finished",
        name=subagent.name,
        status=loop_result["status"],
        trace_id=sub_trace.id,
        trace_path=trace_path,
        turns=loop_result["turns"],
        trace_summary=summary["summary"],
    )
    # поля результата, общие для успешного и неуспешного завершения цикла
    base = {
        "subagent": subagent.name,
        "status": loop_result["status"],
        "turns": loop_result["turns"],
        "subagent_trace_id": sub_trace.id,
        "subagent_trace_path": trace_path,
        "trace_summary": summary["summary"],
        "changed_files": summary["changed_files"],
    }
    # успешное завершение
    if loop_result["status"] == "done":
        return ok(
            "delegate_task",
            f"{subagent.name} finished in {loop_result['turns']} turns",
            answer=loop_result["result"],
            **base,
        )
    # когда что-то пошло не так
    return fail(
        "delegate_task",
        str(loop_result["result"]),
        **base,
    )


def _run_subagent_loop(
    cfg: Config,
    client: ModelClient,
    trace: Trace,
    subagent: Subagent,
    task: str,
    parent_context: str,
    allowed_tools: tuple[str, ...],
    hooks: HookManager | None = None,
) -> dict[str, Any]:
    """Готовим контекст и инструменты одного субагента,
    затем запускаем его агентский цикл."""

    # лимит контекста субагента
    context_max_tokens = subagent.context_max_tokens or int(
        cfg.data.get("subagent_context_max_tokens")
        or cfg.data.get("context_max_tokens", 60000)
    )
    delegated_task = task
    # добавляем родительский контекст к задаче
    if parent_context:
        delegated_task = f"{task}\n\n# Parent context\n\n{parent_context}"
    # извлекаем базовый контекст из задачи
    context = base_context(cfg, delegated_task, max_tokens=context_max_tokens)
    # добавляем промпт субагента как системный фрагмент
    context.add_fragment(
        ContextFragment(
            id=f"subagent:{subagent.name}",
            source=subagent.location,
            text=_render_subagent_prompt(subagent, allowed_tools),
            priority=5,
            placement="system",
        )
    )
    # формируем реестр доступных субагенту инструментов
    registry = ToolRegistry(
        cfg,
        trace=trace,
        allowed_tools=allowed_tools,
        writable_suffixes=_subagent_writable_suffixes(subagent),
        write_scope_description=_subagent_write_scope_description(subagent),
    )
    try:
        # извлекаем лимит ходов субагента
        max_turns = subagent.max_turns or int(
            cfg.data.get("subagent_max_turns", 10),
        )
        # и запускаем его агентский цикл
        
        # менеджер хуков получает локальную трассу, а тип источника запуска 
        # – "subagent", что позволяет хукам отличать события 
        # субагентов от событий сессии главного агента.
        return run_model_loop(
            client,
            trace,
            context,
            registry,
            max_turns,
            hooks=hooks,
            kind="subagent",
        )
    finally:
        registry.close()  # что бы ни произошло, закрываем реестр


def _render_subagent_prompt(subagent: Subagent, allowed_tools: tuple[str, ...]) -> str:
    """Добавляем к промпту субагента его видимую конфигурацию."""

    # список инструментов для отправки субагенту
    tools = ", ".join(allowed_tools) if allowed_tools else "none"
    # собираем системный контекст субагента
    return (
        f"# Subagent: {subagent.name}\n\n"
        f"description: {subagent.description}\n"
        f"profile: {subagent.profile}\n"
        f"tools: {tools}\n"
        f"source: {subagent.location}\n\n"
        f"{subagent.prompt}"
    )


def _subagent_writable_suffixes(subagent: Subagent) -> tuple[str, ...] | None:
    """Ограничиваем работу planner-субагента, разрешив ему записывать
    только markdown-файлы."""

    if subagent.name == "planner":
        return (".md",)
    return None


def _subagent_write_scope_description(subagent: Subagent) -> str:
    """Даем инструментам понятное сообщение об ограничении записи."""

    # сообщение об ограничении записи для planner
    if subagent.name == "planner":
        return "planner may write only Markdown plan files (.md)"
    return ""
