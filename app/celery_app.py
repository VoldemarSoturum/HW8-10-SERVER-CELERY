# app/celery_app.py

from __future__ import annotations

# Celery — библиотека для фоновых задач/очередей.
from celery import Celery

# Flask нужен только для типизации аргумента (и понимания, что это Flask app).
from flask import Flask


def make_celery(app: Flask) -> Celery:
    """
    Создаёт и настраивает Celery-инстанс для конкретного Flask-приложения.

    Главная цель:
    - связать Celery с конфигом Flask (broker/backend),
    - обеспечить доступ к flask.current_app / app.config внутри задач,
    - корректно работать в тестах (eager mode).
    """

    # Создаём объект Celery.
    # app.import_name обычно соответствует имени пакета (например "app"),
    # это используется Celery как имя приложения.
    celery = Celery(
        app.import_name,
        # broker — куда отправляются задачи (у нас Redis)
        broker=app.config["CELERY_BROKER_URL"],
        # backend — где хранится статус/результат задач (тоже Redis)
        backend=app.config["CELERY_RESULT_BACKEND"],
    )

    # Обновляем конфиг Celery.
    celery.conf.update(
        # Как сериализовать сообщения (аргументы/результаты) в очереди.
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",

        # Временная зона для Celery.
        timezone="UTC",
        enable_utc=True,

        # В тестах удобно выполнять задачи синхронно, без реального воркера.
        # Эти флаги берутся из Flask config:
        # - CELERY_TASK_ALWAYS_EAGER=True  -> задача выполняется сразу при вызове apply_async()
        # - CELERY_TASK_STORE_EAGER_RESULT=True -> результат сохраняется, чтобы AsyncResult видел SUCCESS
        task_always_eager=app.config.get("CELERY_TASK_ALWAYS_EAGER", False),
        task_store_eager_result=app.config.get("CELERY_TASK_STORE_EAGER_RESULT", False),
    )

    # Контекстная задача: оборачиваем выполнение Celery-task во Flask app_context.
    #
    # Зачем это нужно:
    # - внутри tasks.py используется flask.current_app (например current_app.config["MODEL_PATH"])
    # - без app_context это вызовет ошибку "Working outside of application context"
    #
    # Мы переопределяем __call__, чтобы перед run() открыть контекст Flask.
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            # Поднимаем контекст Flask на время выполнения задачи.
            with app.app_context():
                return self.run(*args, **kwargs)

    # Подменяем базовый класс задач Celery на наш ContextTask.
    # Теперь все задачи, зарегистрированные в этом celery-инстансе, будут выполняться в app_context.
    celery.Task = ContextTask

    # Возвращаем готовый Celery-инстанс.
    return celery
