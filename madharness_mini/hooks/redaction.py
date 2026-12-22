"""Формирование компактного представления данных для пользовательских
хуков и трассы."""

from __future__ import annotations

from typing import Any

from ..utils import clipped

# Части имён полей, которые обычно указывают на секреты.
SENSITIVE_KEYS = {"apikey", "authorization", "password", "secret", "token"}


def compact_payload(
    value: Any,
    *,
    string_limit: int = 2000,
    list_limit: int = 20,
    depth: int = 5,
) -> Any:
    """Формирует компактное представление значения для хука или трассы.

    Функция рекурсивно обходит словари, списки и кортежи, ограничивает
    глубину вложенности, длину строк и количество элементов списка.
    Значения по ключам, похожим на имена секретов, заменяются заглушкой.
    Результат состоит из типов, пригодных для сериализации в JSON.
    Параметры `string_limit`, `list_limit` и `depth` задают максимальную
    длину строки, число элементов списка и глубину рекурсии.
    """

    # Если лимит вложенности исчерпан, содержимое больше не разбирается и
    # на его месте остается только маркер
    if depth <= 0:
        return "<max depth>"

    # Рекурсивно обходим и преобразуем словарь
    if isinstance(value, dict):
        compact: dict[str, Any] = {}
        for key, item in value.items():
            # Ключ приводится к строке, поскольку результат должен
            # сохранять структуру, пригодную для JSON.
            text_key = str(key)
            
            # Значение по чувствительному ключу не копируется, вместо него
            # записывается заглушка
            if _is_sensitive_key(text_key):
                compact[text_key] = "<redacted>"
            else:
                compact[text_key] = compact_payload(
                    item,
                    string_limit=string_limit,
                    list_limit=list_limit,
                    depth=depth - 1,
                )
        return compact
    # Список обрезается до list_limit элементов, а каждый оставшийся элемент
    # преобразуется рекурсивно с уменьшением глубины.
    if isinstance(value, list):
        items = [
            compact_payload(
                item,
                string_limit=string_limit,
                list_limit=list_limit,
                depth=depth - 1,
            )
            for item in value[:list_limit]
        ]
        if len(value) > list_limit:
            # Количество отброшенных элементов сохраняется в отдельной
            # строке, благодаря чему даже без полного копирования видно, 
            #что список был длиннее
            items.append(f"<clipped {len(value) - list_limit} items>")
        return items

    # Поскольку JSON не различает кортежей, приводим их к списку. А так как
    # как замена типа не создает нового уровня вложенности –
    # глубина рекурсии не уменьшается
    if isinstance(value, tuple):
        return compact_payload(
            list(value),
            string_limit=string_limit,
            list_limit=list_limit,
            depth=depth,
        )

    # Длинные строки укорачиваются с помощью clipped, сохраняя начало строки,
    # к которой добавляется пометка о числе отброшенных символов
    if isinstance(value, str):
        return clipped(value, string_limit)

    # Числа, логические значения и None уже входят в допустимые типы JSON
    # и не требуют преобразования.
    if isinstance(value, int | float | bool) or value is None:
        return value

    # Так как для остальных объектов однозначного представления в JSON нет, 
    # они превращаются в строку и ограничиваются по длине
    return clipped(str(value), string_limit)


def _is_sensitive_key(key: str) -> bool:
    """Определяет, может ли по ключу храниться секрет.

    Имя приводится к нижнему регистру, дефисы заменяются подчеркиваниями,
    после чего ключ разбивается на части. Чувствительными считаются ключи,
    оканчивающиеся на api_key или _token, а также ключи, содержащие
    отдельную часть token или любую часть из множества SENSITIVE_KEYS. """

    lowered = key.lower().replace("-", "_")
    parts = [part for part in lowered.split("_") if part]
    return (
        lowered.endswith("api_key")
        or lowered.endswith("_token")
        or "token" in parts
        or any(part in SENSITIVE_KEYS for part in parts)
    )
