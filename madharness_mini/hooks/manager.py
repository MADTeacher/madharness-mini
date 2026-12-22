"""Синхронный диспетчер пользовательских хуков."""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..policy import Policy
from ..trace import Trace
from ..utils import clipped
from .commands import CommandHookProvider
from .config import load_command_hook_configs
from .redaction import compact_payload
from .types import HookDecision, HookEvent, HookProvider


class HookManager:
    """В порядке очередности вызывает включённые хуки и записывает
    результаты в трассу.

    Компонент намеренно реализован как ограниченный диспетчер, а не как
    глобальная шина событий. Харнесс сам вызывает `emit()` в нескольких
    точках жизненного цикла, после чего менеджер синхронно получает первое
    блокирующее решение и прекращает обход остальных хуков.
    """

    def __init__(
        self,
        providers: list[HookProvider],
        trace: Trace | None = None,
    ):
        self.providers = providers
        self.trace = trace

    @classmethod
    def from_config(
        cls,
        cfg: Config,
        trace: Trace | None = None,
    ) -> "HookManager":
        """Создаёт менеджер по файлу `.madharness-mini/hooks.json`.

        Если файла нет, возвращается менеджер без провайдеров: вызовы
        `emit()` сразу возвращают разрешающее решение и ничего не пишут
        в трассу.
        """

        policy = Policy(cfg)
        providers = [
            CommandHookProvider(config)
            for config in load_command_hook_configs(cfg, policy)
        ]
        return cls(providers, trace)

    def with_trace(self, trace: Trace | None) -> "HookManager":
        """Создаёт менеджер с теми же провайдерами, но другой трассой.

        Так события субагента попадают в его локальную трассу, а не в трассу
        родительского запуска. Список провайдеров копируется, поэтому новый
        менеджер не разделяет его с исходным.
        """

        return HookManager(list(self.providers), trace)

    def emit(
        self,
        name: str,
        *,
        kind: str,
        data: dict[str, Any] | None = None,
    ) -> HookDecision:
        """Передает событие хукам и возвращает первое блокирующее решение.

        Данные события предварительно проходят через compact_payload, где
        длинные строки и списки обрезаются, а значения по чувствительным
        ключам заменяются заглушкой. В событие также записываются вид
        запуска kind (режим run, ask или subagent) и идентификатор 
        текущей трассы. Если трасса не передана – идентификатор остается 
        пустой строкой.
        Хуки обходятся в порядке очередности, и событие получают только те из 
        них, для которых matches() вернул True. Первый провайдер, вернувший
        ok=False останавливает обход и возвращается либо значение по 
        умолчанию (даем добро на операцию), либо явная блокировка события.
        """

        if not self.providers:
            return HookDecision()
        event = HookEvent(
            name=name,
            kind=kind,
            trace_id=self.trace.id if self.trace else "",
            data=compact_payload(data or {}),
        )
        for provider in self.providers:
            if not provider.matches(event):
                continue
            decision = self._handle_provider(provider, event)
            if not decision.ok:
                return decision
        return HookDecision()

    def _handle_provider(
        self,
        provider: HookProvider,
        event: HookEvent,
    ) -> HookDecision:
        """Вызывает один хук и записывает результат его работы в трассу.

        Перед вызовом хука записывается событие hook_started, после него –
        hook_finished, hook_blocked или hook_failed. Исключение не
        прерывает текущий запуск и сохраняется в трассу, после чего
        возвращается разрешающее решение и обход провайдеров продолжается.
        Длительность вызова измеряется в миллисекундах. """


        # time.monotonic() не зависит от изменения системных часов, поэтому
        # выбран именно этот способ измерения длительности.
        started = time.monotonic()
        self._write(
            "hook_started",
            hook=provider.id,
            hook_event=event.name,
            kind=event.kind,
        )
        try:
            decision = provider.handle(event)
        except Exception as exc:
            self._write(
                "hook_failed",
                hook=provider.id,
                hook_event=event.name,
                kind=event.kind,
                error=clipped(str(exc), 1000),
                elapsed_ms=_elapsed_ms(started),
            )
            # Ошибка уже в трассе: сбой хука не блокирует действие,
            # поэтому по умолчанию возвращаем разрешение на операцию
            return HookDecision()
        if decision.ok:
            self._write(
                "hook_finished",
                hook=provider.id,
                hook_event=event.name,
                kind=event.kind,
                message=clipped(decision.message, 1000),
                elapsed_ms=_elapsed_ms(started),
            )
            return decision
        self._write(
            "hook_blocked",
            hook=provider.id,
            hook_event=event.name,
            kind=event.kind,
            block=clipped(decision.block, 1000),
            message=clipped(decision.message, 1000),
            elapsed_ms=_elapsed_ms(started),
        )
        return decision

    def _write(self, event: str, **data: Any) -> None:
        """Записывает событие в трассу, если она была передана менеджеру.

        Если trace равен `None`, вызов ничего не делает и 
        менеджер продолжает работать без журналирования. """

        if self.trace:
            self.trace.write(event, **data)


def _elapsed_ms(started: float) -> int:
    """Возвращает длительность выполнения в миллисекундах.

    Дробную часть отбрасываем, поскольку для журнала такая точность
    избыточна.
    """

    return int((time.monotonic() - started) * 1000)
