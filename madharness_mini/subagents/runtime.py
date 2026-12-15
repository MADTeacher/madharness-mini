"""Сводки локальных трасс субагентов."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def trace_path_for_observation(path: Path, root: Path) -> str:
    """Показываем путь к трассе относительно рабочей области или текущего
    каталога, если это возможно."""

    # путь относительно root, если это возможно
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def summarize_subagent_trace(path: Path) -> dict[str, Any]:
    """Собираем короткую сводку локальной трассы субагента для родителя."""

    events = _read_trace_events(path)  # читаем все события трассы
    # считаем вызовы инструментов и модели
    tools = [event for event in events if event.get("event") == "tool_observation"]
    changed = changed_files_from_events(events)
    model_calls = [
        event for event in events if event.get("event") == "model_call_finished"
    ]
    # собираем сводку для родителя
    return {
        "tool_calls": len(tools),
        "model_calls": len(model_calls),
        "changed_files": changed,
        "summary": (
            f"{len(model_calls)} model calls, "
            f"{len(tools)} tool calls, "
            f"{len(changed)} changed files"
        ),
    }


def changed_files_from_events(
    events: list[dict[str, Any]],
) -> list[str]:
    """Достаём пути изменённых файлов из аргументов `write_file` и `apply_patch`
    в локальной трассе."""

    changed: list[str] = []
    for event in events:
        # файлы меняют только события tool_observation
        if event.get("event") != "tool_observation":
            continue
        tool = event.get("tool")
        args = event.get("args")
        if not isinstance(args, dict):
            continue
        # извлекаем пути к файлам, которые правились write_file 
        if tool == "write_file" and isinstance(
            args.get("path"),
            str,
        ):
            changed.append(args["path"])
        # извлекаем пути из событий применения apply_patch
        if tool == "apply_patch" and isinstance(
            args.get("patch"),
            str,
        ):
            changed.extend(_paths_from_patch(args["patch"]))
    # возвращаем отсортированный список, не содержащий повторений
    return sorted(set(changed))


def _read_trace_events(path: Path) -> list[dict[str, Any]]:
    """Читаем трассу в формате JSONL без падения из-за одной битой строки."""

    events: list[dict[str, Any]] = []
    if not path.exists():     # нет файла – возвращаем пустой список
        return events

    # читаем JSONL построчно
    for line in path.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines():
        if not line.strip(): # битую строку пропускаем
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _paths_from_patch(patch: str) -> list[str]:
    """Извлекаем имена файлов из текста инструмента apply_patch."""

    paths: list[str] = []
    # формируем шаблоны заголовков файлов в патче
    pattern = re.compile(
        r"^\*\*\* (?:Add|Update|Delete) File: (.+)$",
    )
    move_pattern = re.compile(r"^\*\*\* Move to: (.+)$")
    for line in patch.splitlines():
        match = pattern.match(line) or move_pattern.match(line)
        # извлекаем имя файла из совпадения
        if match:
            paths.append(match.group(1).strip())
    return paths
