# tests/conftest.py

import os              # нужен, чтобы читать/устанавливать переменные окружения
import pytest          # pytest — тестовый фреймворк, предоставляет механизм фикстур
import redis           # redis-py — клиент для подключения к Redis (используется в тестах)

from app import create_app             # фабрика Flask-приложения (создаёт app для тестов)
from app.config import TestConfig      # тестовая конфигурация (eager-mode для Celery и др. настройки)


@pytest.fixture(scope="session")
def redis_url():
    """
    Фикстура возвращает URL Redis для тестов.

    - Сначала пытаемся взять из переменной окружения REDIS_URL (удобно в Docker).
    - Если переменная не задана, используем дефолт: redis://localhost:6379/15

    Важно:
    - Используется DB /15, чтобы не затронуть рабочую Redis DB (/0).
    """
    return os.getenv("REDIS_URL", "redis://localhost:6379/15")


@pytest.fixture(autouse=True)
def flush_redis(redis_url):
    """
    Авто-фикстура: выполняется для КАЖДОГО теста автоматически.

    Логика:
    - До теста: r.flushdb() очищает выбранную Redis DB
    - После теста: снова flushdb() для гарантии чистого состояния

    Зачем:
    - Тесты используют Redis как хранилище upload/processed ключей и как backend Celery.
    - Если не чистить Redis, тесты начнут зависеть друг от друга (flaky tests).
    """
    r = redis.Redis.from_url(redis_url)
    r.flushdb()
    yield
    r.flushdb()


@pytest.fixture()
def app(redis_url):
    """
    Создаёт Flask-приложение в режиме тестирования.

    Важный момент:
    - Мы устанавливаем os.environ["REDIS_URL"] = redis_url перед create_app().
      Это нужно, потому что Config/TestConfig читают переменные окружения при загрузке,
      и таким образом тесты точно используют тестовую Redis DB (/15).

    create_app(TestConfig) включает:
    - TESTING=True
    - Celery eager mode (задачи выполняются синхронно)
    - настройки broker/backend на тестовый Redis
    """
    os.environ["REDIS_URL"] = redis_url
    app = create_app(TestConfig)
    return app


@pytest.fixture()
def client(app):
    """
    Возвращает Flask test client.

    Это удобный HTTP-клиент, который:
    - позволяет вызывать роуты Flask напрямую без реального сервера
    - возвращает объект response с status_code, json, data и т.д.

    Используется в тестах так:
        resp = client.post("/upscale", ...)
        resp2 = client.get("/tasks/<id>")
    """
    return app.test_client()
