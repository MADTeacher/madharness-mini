"""Компактное представление payload для пользовательских hooks и trace."""

from __future__ import annotations

from typing import Any

from ..utils import clipped

SENSITIVE_KEYS = {"apikey", "authorization", "password", "secret", "token"}


def compact_payload(
    value: Any,
    *,
    string_limit: int = 2000,
    list_limit: int = 20,
    depth: int = 5,
) -> Any:
    """Обрезаем большие значения и прячем очевидные секреты перед hook-командой.

    Hooks нужны для политики и аудита, но не должны случайно получать огромный
    prompt, base64 или ключи API. Поэтому передаём структуру, похожую на исходную,
    но с ограниченной глубиной и длиной строк.
    """

    # глубина исчерпана — обрезаем
    if depth <= 0:
        return "<max depth>"
    # словарь обрабатываем рекурсивно
    if isinstance(value, dict):
        compact: dict[str, Any] = {}
        for key, item in value.items():
            text_key = str(key)
            # чувствительные ключи прячем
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
    # список обрезаем по лимиту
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
            items.append(f"<clipped {len(value) - list_limit} items>")
        return items
    # кортеж превращаем в список
    if isinstance(value, tuple):
        return compact_payload(
            list(value),
            string_limit=string_limit,
            list_limit=list_limit,
            depth=depth,
        )
    # строку обрезаем по длине
    if isinstance(value, str):
        return clipped(value, string_limit)
    # скаляры возвращаем как есть
    if isinstance(value, int | float | bool) or value is None:
        return value
    # неизвестный тип превращаем в строку
    return clipped(str(value), string_limit)


def _is_sensitive_key(key: str) -> bool:
    """Отсекаем поля, которые обычно содержат токены или пароли."""

    # нормализуем ключ к нижнему регистру
    lowered = key.lower().replace("-", "_")
    parts = [part for part in lowered.split("_") if part]
    # отсекаем части-токены
    return (
        lowered.endswith("api_key")
        or lowered.endswith("_token")
        or "token" in parts
        or any(part in SENSITIVE_KEYS for part in parts)
    )
