"""Запуск пользовательских хуков-команд в дочернем процессе
без командной оболочки."""

from __future__ import annotations

import json
import os
import subprocess

from ..utils import clipped
from .config import CommandHookConfig
from .types import HookDecision, HookEvent

# Переменные окружения, которые разрешено наследовать хуку-команде.
# Они нужны локальным программам, но не относятся к внутренним
# настройкам харнесса.
SAFE_INHERITED_ENV = {
    "ComSpec",
    "HOME",
    "LANG",
    "LC_ALL",
    "PATH",
    "SystemRoot",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USER",
    "WINDIR",
}


class CommandHookProvider:
    """Реализует интерфейс `HookProvider` для хука-команды
    из `hooks.json`."""

    def __init__(self, config: CommandHookConfig):
        self.config = config
        # Идентификатор нужен менеджеру, который записывает события хука
        # в трассу.
        self.id = config.id

    def matches(self, event: HookEvent) -> bool:
        """Определяет, должно ли событие быть передано хуку.

        Имя события должно совпасть со значением поля `event`
        из конфигурации. Затем каждое условие из `match` сравнивается
        с соответствующим значением события. Если в условии указан список,
        достаточно вхождения значения в этот список. Скалярное условие
        выполняется только при точном равенстве.
        """

        if event.name != self.config.event:
            return False
        # Поля name, kind и trace_id находятся на верхнем уровне события,
        # а не в его словаре data. Поэтому условие kind читается из
        # event.kind, а остальные условия — из event.data.
        for key, expected in self.config.match.items():
            actual = event.kind if key == "kind" else event.data.get(key)
            if isinstance(expected, list):
                if actual not in expected:
                    return False
            elif actual != expected:
                return False
        return True

    def handle(self, event: HookEvent) -> HookDecision:
        """Выполняет хук-команду и преобразует ее вывод в решение.

        Событие сериализуется в JSON и передается команде через stdin.
        Команда запускается в отдельном дочернем процессе без командной
        оболочки. stdout и stderr перехватываются, а время работы ограничено
        значением timeout_seconds. По завершении процесса результат из stdout
        передается в _decision_from_stdout.
        """

        payload = json.dumps(event.as_dict(), ensure_ascii=False)
        # Команда и аргументы передаются отдельными элементами списка,
        # поэтому строка команды не попадает в командную оболочку.
        try:
            proc = subprocess.run(
                [self.config.command, *self.config.args],
                cwd=self.config.cwd,
                env=_hook_env(self.config.env),
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.config.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"hook timed out after {self.config.timeout_seconds:g}s"
            ) from exc
        # Ненулевой код возврата означает, что хук завершился с ошибкой.
        # Непустой stderr добавляется к тексту исключения.
        if proc.returncode != 0:
            stderr = clipped((proc.stderr or "").strip(), 1000)
            detail = f"hook exited with code {proc.returncode}"
            if stderr:
                detail = f"{detail}: {stderr}"
            raise RuntimeError(detail)
        return _decision_from_stdout(proc.stdout)


def _decision_from_stdout(stdout: str) -> HookDecision:
    """Преобразует вывод хука из stdout в объект HookDecision.

    Пустой вывод рассматривается как разрешение. В непустом выводе
    ожидается JSON-объект: поле ok по умолчанию равно True и должно иметь
    логический тип, а значения block и message приводятся к строкам.
    Решение является блокирующим, если ok равно False или строка block
    не пуста. В случае блокировки текстом служит значение block, при его
    отсутствии текст берется из message, а если пусты оба – 
    используется строка `blocked by hook`.
    """

    text = stdout.strip()
    if not text:
        return HookDecision()
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid hook stdout JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise RuntimeError("invalid hook stdout JSON: expected object")
    ok_value = raw.get("ok", True)
    if not isinstance(ok_value, bool):
        raise RuntimeError("invalid hook stdout JSON: ok must be boolean")
    block = str(raw.get("block") or "").strip()
    message = str(raw.get("message") or "").strip()
    if not ok_value or block:
        return HookDecision(
            ok=False,
            block=block or message or "blocked by hook",
            message=message,
        )
    return HookDecision(ok=True, message=message)


def _hook_env(explicit: dict[str, str]) -> dict[str, str]:
    """Формирует окружение дочернего процесса хука.

    Из окружения харнесса наследуются только переменные, перечисленные
    в `SAFE_INHERITED_ENV`; переменные с префиксом `MADHARNESS_MINI_`
    исключаются дополнительно. Переменные из `explicit`, заданные в
    конфигурации хука, перекрывают унаследованные значения.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if key in SAFE_INHERITED_ENV and not key.startswith("MADHARNESS_MINI_")
    }
    env.update(explicit)
    return env
