"""Типы данных для markdown-субагентов и диагностики их обнаружения"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SubagentDiagnostic:
    """Хранит результат диагностики discovery (обнаружения) одного субагента.
 
       Если произошла ошибка (error), то markdown-файл следует пропустить и 
       не помещать в каталог доступных субагентов. Предупреждение (warning) 
       говорит о том, что файл тоже не помещается в каталог субагентов. Но 
       это связано не с ошибкой в его форматере, а с конфликтом имен, из-за 
       чего он будет либо пропущен, либо перекрыт более приоритетной копией. 
    """

    severity: str  # error или warning
    path: str  # путь к файлу субагента
    message: str  # текст диагностики

    def as_dict(self) -> dict[str, str]:
        """Отдаем диагностику в JSON-представлении для trace и CLI"""

        return {
            "severity": self.severity,
            "path": self.path,
            "message": self.message,
        }


@dataclass(frozen=True)
class Subagent:
    """Хранит конфигурацию одного субагента из разобранного markdown-файла.

    В каталог попадают только валидные экземпляры субагентов с заполненными 
    name, description, profile, tools и промптом из тела файла. Поле name 
    становится ключом каталога и аргументом для delegate_task, description 
    модель видит в списке доступных ролей. Поле profile задает потолок прав 
    (read-only или writable), tools – список доступных субагенту инструментов.

    Промпт из тела markdown-файла подставляется в системный контекст 
    запускаемого субагента, тогда как max_turns и context_max_tokens 
    необязательны и могут использовать значения по умолчанию. Полем 
    builtin=True помечаются встроенные субагента, а override отвечает за то, 
    может ли этот субагент быть переопределен или нет. """

    name: str  # имя субагента
    description: str  # описание субагента
    profile: str  # профиль записи (read-only или writable)
    tools: tuple[str, ...]  # разрешенные инструменты
    prompt: str  # текст из тела файла
    source: str  # источник (builtin или project)
    location: str  # путь к файлу
    max_turns: int | None = None  # лимит ходов, если задан
    context_max_tokens: int | None = None  # лимит контекста, если задан
    metadata: dict[str, str] = field(default_factory=dict)  # доп. метаданные
    builtin: bool = False  # встроенная роль или нет
    # разрешено ли перекрытие встроенного субагента с тем же именем
    override: bool = False  


@dataclass(frozen=True)
class SubagentIndex:
    """Хранит список найденных субагентов и результат их диагностики"""

    subagents: dict[str, Subagent]  # каталог субагентов с ключом по имени
    diagnostics: tuple[SubagentDiagnostic, ...] = ()  # диагностика загрузки

    def names(self) -> list[str]:
        """Возвращаем имена субагентов в отсортированном порядке 
        для enum и CLI."""

        return sorted(self.subagents)
