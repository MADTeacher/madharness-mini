"""Поиск встроенных и проектных markdown-субагентов."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

from ..config import Config
from ..policy import Policy
from ..skills.loader import parse_skill_markdown, valid_skill_name
from .types import Subagent, SubagentDiagnostic, SubagentIndex

BUILTIN_SUBAGENTS_DIR = "prompts/subagents"
PROJECT_SUBAGENTS_DIR = ".madharness-mini/subagents"
MAX_SUBAGENT_FILE_BYTES = 200_000
PROFILE_VALUES = {"read-only", "writable"}


def discover_subagents(cfg: Config) -> SubagentIndex:
    """Собираем каталог из встроенных ролей, хранящихся в
       madharness_mini/prompts/subagents и проектных файлов субагентов в
       .madharness-mini/subagents/*.md.

    Если у проектного файла есть поле override: true и его имя совпадает с
    именем встроенного субагента, проектный субагент перекроет его. В
    противном случае встроенные субагенты имеют больше приоритет и выдавят
    проектного субагента из каталога."""

    found: dict[str, tuple[int, Subagent]] = {}  # найденные субагенты с приоритетом
    diagnostics: list[SubagentDiagnostic] = []  # диагностика загрузки

    # загружаем встроенные роли с приоритетом 10
    for subagent, diagnostic_items in _load_builtin_subagents():
        diagnostics.extend(diagnostic_items)
        if subagent:
            found[subagent.name] = (10, subagent)

    # проверяем безопаснен ли путь к каталогу проектных субагентов
    project_root, err = Policy(cfg).safe_path(PROJECT_SUBAGENTS_DIR)
    if err:
        diagnostics.append(
            SubagentDiagnostic("error", PROJECT_SUBAGENTS_DIR, err),
        )
    elif project_root and project_root.exists():
        if not project_root.is_dir():
            diagnostics.append(
                SubagentDiagnostic(
                    "error",
                    PROJECT_SUBAGENTS_DIR,
                    "subagent root is not a directory",
                )
            )
        else:
            # читаем каждый markdown-файл проекта
            for path in sorted(project_root.glob("*.md")):
                subagent, diagnostic_items = load_subagent_file(
                    path,
                    workspace_root=cfg.root,
                    source="project",
                    builtin=False,
                )
                diagnostics.extend(diagnostic_items)
                if subagent:
                    _put_subagent(
                        found,
                        diagnostics,
                        subagent,
                        priority=20,
                    )

    # собираем индекс в отсортированном порядке, чтобы гарантировать
    # стабильность возвращаемых значений
    return SubagentIndex(
        {name: item[1] for name, item in sorted(found.items())},
        tuple(diagnostics),
    )


def load_subagent_file(
    path: Path,
    *,
    workspace_root: Path | None = None,
    source: str,
    builtin: bool,
) -> tuple[Subagent | None, list[SubagentDiagnostic]]:
    """Читаем один markdown-файл субагента и проверяем его YAML-frontmatter """

    diagnostics: list[SubagentDiagnostic] = []  # данные о диагностике файлов
    location = _display_path(path, workspace_root)  # путь для сообщений об ошибках
    # если это не файл, пропускаем
    if not path.is_file():
        return None, [
            SubagentDiagnostic(
                "error",
                location,
                "subagent file is not a file",
            )
        ]
    # проверяем размер файла
    try:
        size = path.stat().st_size
    except OSError as exc:
        return None, [
            SubagentDiagnostic(
                "error",
                location,
                f"cannot stat subagent file: {exc}",
            )
        ]
    # слишком большой файл – не читаем его
    if size > MAX_SUBAGENT_FILE_BYTES:
        return None, [
            SubagentDiagnostic(
                "error",
                location,
                f"subagent file is too large: {size} bytes, "
                f"limit is {MAX_SUBAGENT_FILE_BYTES}",
            )
        ]
    # читаем markdown и разбираем frontmatter
    try:
        raw_text = path.read_text(encoding="utf-8", errors="replace")
        fields, body = parse_skill_markdown(raw_text)
    except ValueError as exc:
        return None, [SubagentDiagnostic("error", location, str(exc))]

    # превращаем frontmatter в Subagent
    subagent = _subagent_from_fields(
        fields,
        body,
        location=location,
        source=source,
        builtin=builtin,
        diagnostics=diagnostics,
    )

    # в случае нахождения диагностической ошибки 
    # отбрасываем субагента, чтобы он не был включен в каталог
    if any(item.severity == "error" for item in diagnostics):
        return None, diagnostics
    return subagent, diagnostics


def _load_builtin_subagents() -> list[tuple[Subagent | None, list[SubagentDiagnostic]]]:
    """Читаем markdown-файлы встроенных ролей из ресурсов пакета."""

    # каталог встроенных ролей внутри пакета
    root = resources.files("madharness_mini").joinpath(
        "prompts",
        "subagents",
    )
    loaded: list[
        tuple[Subagent | None, list[SubagentDiagnostic]]
    ] = []  # результат загрузки
    # перебираем встроенные markdown-файлы
    for item in sorted(root.iterdir(), key=lambda value: value.name):
        if not item.name.endswith(".md"):
            continue
        location = f"madharness_mini/{BUILTIN_SUBAGENTS_DIR}/{item.name}"
        # читаем файл и разбираем frontmatter
        try:
            raw_text = item.read_text(encoding="utf-8", errors="replace")
            fields, body = parse_skill_markdown(raw_text)
        except ValueError as exc:
            loaded.append(
                (None, [SubagentDiagnostic("error", location, str(exc))]),
            )
            continue
        diagnostics: list[SubagentDiagnostic] = []
        # собираем Subagent из frontmatter
        subagent = _subagent_from_fields(
            fields,
            body,
            location=location,
            source="builtin",
            builtin=True,
            diagnostics=diagnostics,
        )
        # в случае нахождения диагностической ошибки 
        # отбрасываем субагента, чтобы он не был включен в каталог
        if any(diagnostic.severity == "error" for diagnostic in diagnostics):
            loaded.append((None, diagnostics))
        else:
            loaded.append((subagent, diagnostics))
    return loaded


def _subagent_from_fields(
    fields: dict[str, Any],
    body: str,
    *,
    location: str,
    source: str,
    builtin: bool,
    diagnostics: list[SubagentDiagnostic],
) -> Subagent | None:
    """Превращаем frontmatter и тело markdown-файла в Subagent."""

    # достаём основные строковые поля
    name = _scalar(fields.get("name", ""))
    description = _scalar(fields.get("description", ""))
    profile = _scalar(fields.get("profile", ""))
    # проверяем имя субагента
    if not name:
        diagnostics.append(
            SubagentDiagnostic("error", location, "missing required name")
        )
    elif not valid_skill_name(name):
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                f"invalid subagent name: {name}",
            )
        )
    # описание обязательно
    if not description:
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                "missing required description",
            )
        )
    # профиль должен быть read-only или writable
    if profile not in PROFILE_VALUES:
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                f"invalid profile: {profile or '<empty>'}; "
                f"allowed: read-only, writable",
            )
        )
    # разбираем tools и числовые лимиты
    tools = _parse_tools(fields.get("tools"), location, diagnostics)
    max_turns = _optional_positive_int(
        fields.get("max_turns"), "max_turns", location, diagnostics
    )
    context_max_tokens = _optional_positive_int(
        fields.get("context_max_tokens"),
        "context_max_tokens",
        location,
        diagnostics,
    )
    # текст промпта берём из тела markdown-файла
    prompt = body.strip()
    if not prompt:
        diagnostics.append(
            SubagentDiagnostic("error", location, "missing prompt body"),
        )
    # при ошибках субагента не создаём
    if any(item.severity == "error" for item in diagnostics):
        return None
    # собираем готовый Subagent
    return Subagent(
        name=name,
        description=description,
        profile=profile,
        tools=tuple(tools),
        prompt=prompt,
        source=source,
        location=location,
        max_turns=max_turns,
        context_max_tokens=context_max_tokens,
        metadata=_metadata(fields.get("metadata")),
        builtin=_bool_field(fields.get("builtin", builtin)),
        override=_bool_field(fields.get("override", False)),
    )


def _parse_tools(
    raw: Any,
    location: str,
    diagnostics: list[SubagentDiagnostic],
) -> list[str]:
    """Читаем `tools` как список строк в JSON-формате из YAML-frontmatter."""

    # tools обязательны
    if raw is None or raw == "":
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                "missing required tools",
            )
        )
        return []
    value = raw
    # строку разбираем как JSON-список
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            diagnostics.append(
                SubagentDiagnostic(
                    "error",
                    location,
                    f"tools must be a JSON-style list of strings: {exc.msg}",
                )
            )
            return []
    # значение должно быть списком строк
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                "tools must be a list of strings",
            )
        )
        return []
    # чистим пробелы и пустые элементы
    tools = [item.strip() for item in value if item.strip()]
    # дубликаты инструментов запрещены
    if len(set(tools)) != len(tools):
        diagnostics.append(
            SubagentDiagnostic("error", location, "duplicate tool in tools")
        )
    # delegate_task внутри субагента запрещён
    if "delegate_task" in tools:
        diagnostics.append(
            SubagentDiagnostic(
                "error",
                location,
                "delegate_task is not allowed inside subagent tools",
            )
        )
    return tools


def _put_subagent(
    found: dict[str, tuple[int, Subagent]],
    diagnostics: list[SubagentDiagnostic],
    subagent: Subagent,
    *,
    priority: int,
) -> None:
    """Добавляем проектного субагента и обрабатываем совпадение имён по
    понятным правилам."""

    # проверяем есть ли субагент с таким именем в каталоге
    current = found.get(subagent.name)

    # записываем субагента с новым именем и возвращаем управление 
    if not current:
        found[subagent.name] = (priority, subagent)
        return
    existing = current[1]
    # встроенную роль нельзя перекрыть без явного указания override: true
    if existing.builtin and not subagent.override:
        diagnostics.append(
            SubagentDiagnostic(
                "warning",
                subagent.location,
                f"subagent shadows builtin name without override: {subagent.name}",
            )
        )
        return
    diagnostics.append(
        SubagentDiagnostic(
            "warning",
            existing.location,
            f"subagent shadowed by higher-priority copy: {subagent.name}",
        )
    )
    # заменяем существующего субагента
    found[subagent.name] = (priority, subagent)


def _optional_positive_int(
    raw: Any,
    name: str,
    location: str,
    diagnostics: list[SubagentDiagnostic],
) -> int | None:
    """Читаем положительное целое число из frontmatter, если поле задано."""

    # пустое поле оставляем None
    if raw in (None, ""):
        return None
    # разбираем целое число
    try:
        value = int(str(raw).strip())
    except ValueError:
        diagnostics.append(
            SubagentDiagnostic("error", location, f"{name} must be an integer")
        )
        return None
    # число должно быть положительным
    if value <= 0:
        diagnostics.append(
            SubagentDiagnostic("error", location, f"{name} must be positive")
        )
        return None
    return value


def _scalar(value: Any) -> str:
    """Приводим скалярное значение frontmatter к строке без лишних пробелов."""

    return str(value or "").strip()


def _bool_field(value: Any) -> bool:
    """Читаем простые булевы поля frontmatter."""

    if isinstance(value, bool):
        return value
    # приводим строки 1/true/yes/on к True
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _metadata(value: Any) -> dict[str, str]:
    """Приводим `metadata` к словарю строк."""

    if not isinstance(value, dict):
        return {}
    # ключи и значения приводим к строкам
    return {str(key): str(item) for key, item in value.items()}


def _display_path(path: Path, workspace_root: Path | None) -> str:
    """Показываем путь относительно рабочей области, если это возможно."""

    # пытаемся показать путь относительно рабочей области
    if workspace_root is not None:
        try:
            return str(
                path.resolve().relative_to(workspace_root.resolve()),
            )
        except ValueError:
            pass
    return str(path)
