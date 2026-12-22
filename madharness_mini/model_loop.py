"""Общий цикл model/tool вызовов для parent и субагентов."""

from __future__ import annotations

import time
from typing import Any

from .context import ContextManager
from .hooks import HookDecision, HookManager
from .model import ModelClient, ModelRateLimitError
from .tools import ToolRegistry
from .trace import Trace
from .utils import fail, parse_tool_args

# При 429 ждём Retry-After, но не дольше этой границы (секунды).
RATE_LIMIT_RETRY_MAX_SECONDS = 60


def call_model_with_rate_limit_retry(
    client: ModelClient,
    trace: Trace,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    **trace_data: Any,
) -> dict[str, Any]:
    """Зовём модель; при коротком 429 один раз ждём и повторяем запрос.

    Длинный Retry-After пробрасываем наверх — пользователь увидит ошибку в CLI.
    """

    try:
        return client.chat(messages, tools)
    except ModelRateLimitError as exc:
        wait_seconds = exc.retry_after_seconds
        if (
            wait_seconds is not None
            and 0 < wait_seconds <= RATE_LIMIT_RETRY_MAX_SECONDS
        ):
            trace.write(
                "model_rate_limit_retry",
                **trace_data,
                status=exc.status,
                retry_after=exc.retry_after,
                retry_after_seconds=wait_seconds,
            )
            time.sleep(wait_seconds)
            return client.chat(messages, tools)
        raise


def run_model_loop(
    client: ModelClient,
    trace: Trace,
    context: ContextManager,
    tools_registry: ToolRegistry,
    max_turns: int,
    *,
    hooks: HookManager | None = None,
    kind: str = "run",
) -> dict[str, Any]:
    """Ведём модель через ходы assistant/tool до финального результата."""

    for turn in range(max_turns):
        tool_schemas = tools_registry.schemas()
        try:
            messages = context.messages(tool_schemas)
        except RuntimeError as exc:
            trace.write(
                "context_error",
                turn=turn,
                error=str(exc),
                context_report=safe_context_report(context),
            )
            trace.write("session_end", result=f"error: {exc}")
            emit_session_error(hooks, kind, exc, turn=turn)
            raise
        context_report = context.report()
        trace.write(
            "model_call_started",
            turn=turn,
            tools_count=len(tool_schemas),
            context_report=context_report,
        )

        # передаем управление хуку, который работает 
        # с событием PreModelCall  и ждем его завершения
        emit_hook(
            hooks,
            "PreModelCall",
            kind=kind,
            data={
                "turn": turn,
                "tools_count": len(tool_schemas),
                "context_report": context_report,
            },
        )
        try:
            raw = call_model_with_rate_limit_retry(
                client, trace, messages, tool_schemas, turn=turn
            )
        except RuntimeError as exc:
            trace.write("model_error", turn=turn, error=str(exc))
            trace.write("session_end", result=f"error: {exc}")
            emit_session_error(hooks, kind, exc, turn=turn)
            raise
        # Запрос ушёл в API: тяжёлые вложения (base64-картинки) уже получены,
        # поэтому в следующих ходах держим лишь текстовую заглушку.
        context.mark_request_sent()
        message = raw["choices"][0]["message"]
        trace.write("model_call_finished", turn=turn, message=message)

        # передаем управление хуку, который работает 
        # с событием PostModelCall  и ждем его завершения
        emit_hook(
            hooks,
            "PostModelCall",
            kind=kind,
            data={
                "turn": turn,
                "message": model_message_summary(message),
            },
        )
        context.record_assistant(message)
        calls = message.get("tool_calls") or []
        if not calls:
            result = message.get("content") or ""
            trace.write("session_end", result=result)

            # передаем управление хуку, который работает 
            # с событием SessionEnd  и ждем его завершения
            emit_hook(
                hooks,
                "SessionEnd",
                kind=kind,
                data={
                    "status": "done",
                    "turns": turn + 1,
                    "result_preview": result[:1000],
                },
            )
            return {
                "status": "done",
                "result": result,
                "turns": turn + 1,
            }
        for call in calls:
            try:
                name, args = parse_tool_args(call)
                decision = emit_hook(
                    hooks,
                    "PreToolUse",
                    kind=kind,
                    data={
                        "turn": turn,
                        "call_id": str(call.get("id") or ""),
                        "tool": name,
                        "args": args,
                    },
                )
                if decision.ok:
                    obs = tools_registry.call(name, args)
                else:
                    obs = fail(
                        name,
                        f"blocked by hook: {decision.block}",
                        hook_blocked=True,
                    )
            except Exception as exc:
                name, args = "tool_call", {}
                obs = fail(name, f"invalid tool call: {exc}")
            followup_messages = obs.pop("_followup_messages", [])
            apply_hidden_observation_effects(context, trace, obs)
            trace.write(
                "tool_observation",
                tool=name,
                args=args,
                observation=obs,
            )
            emit_hook(
                hooks,
                "PostToolUse",
                kind=kind,
                data={
                    "turn": turn,
                    "tool": name,
                    "args": args,
                    "observation": obs,
                },
            )
            context.record_tool_result(
                call,
                obs,
                followup_messages,
            )
    result = "Agent stopped: max_turns exceeded."
    trace.write("session_end", result=result)
    emit_hook(
        hooks,
        "SessionEnd",
        kind=kind,
        data={
            "status": "max_turns",
            "turns": max_turns,
            "result_preview": result,
        },
    )
    return {
        "status": "max_turns",
        "result": result,
        "turns": max_turns,
    }


def emit_hook(
    hooks: HookManager | None,
    name: str,
    *,
    kind: str,
    data: dict[str, Any],
) -> HookDecision:
    """Вызываем хуки, если у текущей сессии есть экземпляр HookManager"""

    if hooks is None:
        return HookDecision()
    return hooks.emit(name, kind=kind, data=data)


def emit_session_error(
    hooks: HookManager | None,
    kind: str,
    exc: Exception,
    *,
    turn: int | None = None,
) -> None:
    """Сообщаем пользовательским хукам об ошибке в агентской сессии."""

    emit_hook(
        hooks,
        "SessionError",
        kind=kind,
        data={
            "turn": turn,
            "error_type": type(exc).__name__,
            "message": str(exc),
        },
    )


def model_message_summary(message: dict[str, Any]) -> dict[str, Any]:
    """Передаём hooks краткую сводку ответа модели без полного payload."""

    calls = message.get("tool_calls") or []
    content = message.get("content") or ""
    tools = []
    for call in calls:
        fn = call.get("function") or {}
        tools.append(
            {
                "id": str(call.get("id") or ""),
                "name": str(fn.get("name") or ""),
            }
        )
    return {
        "content_preview": str(content)[:1000],
        "tool_calls_count": len(calls),
        "tools": tools,
    }


def apply_hidden_observation_effects(
    context: ContextManager,
    trace: Trace,
    observation: dict[str, Any],
) -> None:
    """Применяем служебные эффекты tool observation, не отправляя их модели."""

    fragments = observation.pop("_context_fragments", [])
    for fragment in fragments:
        context.add_fragment(fragment)
    skill_event = observation.pop("_skill_event", None)
    if skill_event:
        trace.write("skill_activated", **skill_event)


def safe_context_report(context: ContextManager) -> dict[str, Any]:
    """Пишем context error в trace, даже если повторная сборка отчёта тоже падает."""

    try:
        return context.report()
    except Exception as exc:
        return {"error": str(exc)}
