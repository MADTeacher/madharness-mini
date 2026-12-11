"""Типы данных для markdown-субагентов и диагностики discovery."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SubagentDiagnostic:
    """Диагностика discovery: ошибка пропускает файл, warning оставляет каталог живым."""

    severity: str  # уровень: error или warning
    path: str  # путь к файлу субагента
    message: str  # текст диагностики

    def as_dict(self) -> dict[str, str]:
        """Отдаём диагностику в JSON-friendly виде для trace и CLI."""

        return {
            "severity": self.severity,
            "path": self.path,
            "message": self.message,
        }


@dataclass(frozen=True)
class Subagent:
    """Один markdown-субагент: конфигурация из frontmatter и prompt из body."""

    name: str  # имя субагента
    description: str  # описание субагента
    profile: str  # профиль записи: read-only или writable
    tools: tuple[str, ...]  # разрешённые инструменты
    prompt: str  # текст prompt из body
    source: str  # источник: builtin или project
    location: str  # путь к файлу
    max_turns: int | None = None  # лимит ходов, если задан
    context_max_tokens: int | None = None  # лимит контекста, если задан
    metadata: dict[str, str] = field(default_factory=dict)  # доп. метаданные
    builtin: bool = False  # встроенная роль
    override: bool = False  # разрешено перекрытие


@dataclass(frozen=True)
class SubagentIndex:
    """Результат discovery: доступные субагенты и диагностика загрузки."""

    subagents: dict[str, Subagent]  # каталог субагентов по имени
    diagnostics: tuple[SubagentDiagnostic, ...] = ()  # диагностика загрузки

    def names(self) -> list[str]:
        """Возвращаем имена субагентов в стабильном порядке для enum и CLI."""

        return sorted(self.subagents)
