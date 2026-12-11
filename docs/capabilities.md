# Возможности ветки

`07-hooks` — финальная учебная точка маршрута. Здесь собраны все механизмы
предыдущих веток и добавлен проектный слой lifecycle hooks. Компактные
субагенты сохранены как есть: делегирование идёт через `delegate_task`, а не
через переключатели режимов.

## Команды CLI

| Команда | Что делает |
| --- | --- |
| `madharness-mini init` | Создаёт или обновляет `.madharness-mini/config.json`. |
| `madharness-mini ask "..."` | Отправляет один запрос модели без tools. |
| `madharness-mini run "..."` | Запускает agent loop с tools, context, skills, MCP, subagents и hooks. |
| `madharness-mini trace <id>` | Показывает краткую сводку JSONL-трассы. |
| `madharness-mini skills list/show/validate` | Диагностирует project-local Agent Skills. |
| `madharness-mini subagents list/show/validate` | Диагностирует встроенных и project-local субагентов. |

## Hooks

Hooks настраиваются в:

```text
.madharness-mini/hooks.json
```

Hook — это локальная command handler, которая получает JSON-событие в stdin.
События: `session_start`, `before_model_call`, `after_model_call`,
`before_tool_call`, `after_tool_call`, `session_end`, `session_error`.

Только `before_tool_call` может остановить действие. Для блокировки hook
возвращает JSON:

```json
{ "ok": false, "block": "причина блокировки" }
```

Harness не запускает tool handler и возвращает модели обычное observation
`ok=false`.

## Делегирование

Инструмент `delegate_task` доступен ведущему агенту всегда, потому что
встроенные роли поставляются вместе с пакетом. Модель сама решает, делегировать
задачу роли или выполнить её самостоятельно.

## Субагенты

Встроенные роли лежат в `madharness_mini/prompts/subagents/`: `researcher`,
`planner`, `implementer`, `reviewer`.

Project-local роли добавляются в:

```text
.madharness-mini/subagents/<name>.md
```

Frontmatter задаёт `name`, `description`, `profile`, `tools`, `max_turns` и
другие лимиты. Markdown-body становится системным prompt роли.

`profile` помогает описать тип роли, но фактические полномочия задаёт список
`tools`. Субагент не получает `delegate_task`, чтобы не запускать рекурсивное
делегирование.

## Инструменты

К tools предыдущей ветки добавляются:

| Инструмент | Где доступен |
| --- | --- |
| `delegate_task` | Parent agent, в каждом запуске `run`. |
| `ask_user` | Только внутри субагента, если указан в его `tools`. |

`ask_user` не читает stdin. Он завершает текущую делегацию статусом
`needs_user_input`, а основной `run` печатает вопрос пользователю.

## Trace

У субагента появляется отдельный дочерний trace-файл. Родительская трасса пишет
`subagent_started`, `subagent_finished` или `subagent_failed` и ссылку на этот
локальный trace.

Hooks пишут собственные события в тот же JSONL trace: `hook_started`,
`hook_finished`, `hook_blocked` и `hook_failed`.

## Безопасность hooks

- command и args запускаются без shell;
- `cwd` должен быть внутри workspace;
- payload обрезается и проходит redaction очевидных секретов;
- `MADHARNESS_MINI_*` не наследуются hook-командой автоматически;
- ошибки audit hooks пишутся в trace и обычно не ломают запуск;
- блокировка имеет смысл только для `before_tool_call`.

Hooks не заменяют `Policy`. Они добавляют проектные правила поверх общей защиты
workspace, shell-команд и protected paths.
