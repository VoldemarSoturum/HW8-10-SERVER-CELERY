# app/redis_client.py

from __future__ import annotations

# redis-py — официальный клиент Redis для Python.
import redis

# current_app — прокси на текущее Flask-приложение в рамках активного app context.
# Нужен, чтобы достать конфигурацию (REDIS_URL) без глобальных переменных.
from flask import current_app


def get_redis() -> redis.Redis:
    """
    Возвращает Redis-клиент, настроенный по текущей конфигурации Flask.

    Как используется в проекте:
    - routes.py кладёт исходные байты изображения в ключ `upload:<task_id>` с TTL
    - tasks.py читает `upload:<task_id>`, пишет результат в `processed:<task_id>`, тоже с TTL

    Важные детали:
    - url берётся из current_app.config["REDIS_URL"], то есть:
        * в Docker это обычно redis://redis:6379/0
        * в tests сервисе — redis://redis:6379/15 (отдельная DB для тестов)
    - decode_responses=False означает, что Redis возвращает "сырые" bytes,
      что критично для хранения бинарных данных изображений.
    """
    url = current_app.config["REDIS_URL"]

    # from_url создаёт Redis клиент сразу с нужными параметрами подключения.
    return redis.Redis.from_url(url, decode_responses=False)
