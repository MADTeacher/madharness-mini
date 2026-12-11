# Структура кода

## Основные модули

| Модуль | За что отвечает |
| --- | --- |
| `madharness_mini/cli.py` | Разбирает команды `init`, `ask`, `run`, `trace`, `skills` и `subagents`. |
| `madharness_mini/config.py` | Загружает настройки из defaults, локального конфига, `.env` и окружения. |
| `madharness_mini/context/` | Собирает prompt fragments, задачу пользователя, историю и бюджет контекста. |
| `madharness_mini/skills/` | Ищет skills, строит catalog, активирует `SKILL.md` и описывает resources. |
| `madharness_mini/mcp/` | Подключает stdio MCP tools через JSON-RPC. |
| `madharness_mini/subagents/` | Загружает роли, запускает дочерний loop и tools субагентов. |
| `madharness_mini/hooks/` | Читает hooks config, запускает command handlers, делает redaction и пишет hook events в trace. |
| `madharness_mini/prompts/subagents/` | Хранит встроенные роли `researcher`, `planner`, `implementer`, `reviewer`. |
| `madharness_mini/loop.py` | Собирает запуск: trace, hooks, model client, skills, subagents, MCP, context и registry. |
| `madharness_mini/model_loop.py` | Выполняет общий цикл model/tool calls и вызывает hooks вокруг model/tool событий. |
| `madharness_mini/tools/` | Описывает встроенные tools и общий `ToolRegistry`. |
| `madharness_mini/policy.py` | Проверяет workspace-границы, protected paths и shell-команды. |
| `madharness_mini/trace.py` | Пишет JSONL-трассу и краткую сводку. |

## Поток `madharness-mini run`

1. CLI создаёт `Config`.
2. `run_agent()` создаёт `Trace` и `HookManager`.
3. Hooks получают `session_start`.
4. Загружаются skills, subagents и MCP providers.
5. `base_context()` добавляет встроенный prompt и корневой `AGENTS.md`.
6. `ToolRegistry` получает встроенные tools, `activate_skill`, `delegate_task`
   и MCP tools из `mcp.json`.
7. Перед model call вызывается `before_model_call`, после ответа —
   `after_model_call`.
8. Если модель вызывает tool, `model_loop.py` вызывает `before_tool_call`.
9. Если hook блокирует действие, handler не запускается, а модель получает
   fail-observation. Если блокировки нет, `ToolRegistry.call()` выполняет handler.
10. После observation вызывается `after_tool_call`.
11. При `delegate_task` запускается дочерний loop с отдельным context, role
    prompt, allow-list tools и локальным trace.
12. Результат субагента возвращается parent как observation.
13. Если субагент вызвал `ask_user`, основной `run` печатает вопрос и завершается.
14. При нормальном завершении hooks получают `session_end`, при ошибке —
    `session_error`.

## Границы субагентов

Субагент не наследует полную историю parent. Он получает задачу делегации,
краткий parent context, свой markdown prompt и только разрешённые tools.

Встроенный `planner` дополнительно ограничен `.md` файлами, чтобы планирование
не превращалось в реализацию. Субагент не получает `delegate_task`, иначе
делегирование могло бы стать рекурсивным и плохо наблюдаемым.

Дочерний запуск переиспользует те же hook-провайдеры, но с новым дочерним
trace. Hook-события субагента помечены `kind: "subagent"`, поэтому правило с
`match: { "kind": "subagent" }` действует только внутри делегации.

## Границы hooks

Hook-команда — доверенный локальный код проекта, но harness удерживает несколько
границ: запуск без shell, workspace-relative `cwd`, безопасное окружение,
redaction payload и запись ошибок в trace. Hooks добавляют проектную политику,
но не отменяют `Policy.safe_path()` и shell-проверки.

## Тестовое покрытие

Основные сценарии hooks лежат в `tests/test_hooks.py`: no-op без конфига,
блокировка `before_tool_call`, падение hook-процесса и redaction окружения.
Остальные `tests/test_*.py` покрывают context, skills, MCP, subagents, policy и
базовые tools.
