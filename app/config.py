# app/config.py

import os


class Config:
    """
    Базовая конфигурация приложения (prod/dev).

    Подход:
    - Все параметры читаются из переменных окружения (os.getenv),
      чтобы удобно настраивать через Docker Compose/CI без правок кода.
    """

    # -----------------------------
    # Redis: используется сразу для трёх целей
    # 1) broker Celery (очередь задач)
    # 2) result backend Celery (статусы/результаты задач)
    # 3) хранилище байтов (upload:<id>, processed:<id>) с TTL
    # -----------------------------
    REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

    # Отдельные переменные на брокер и backend позволяют при желании развести их по разным Redis/DB.
    # По умолчанию берут REDIS_URL.
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL)

    # -----------------------------
    # Путь к модели EDSR внутри окружения/контейнера
    # Обычно в docker-compose задано: MODEL_PATH=/app/EDSR_x2.pb
    # -----------------------------
    MODEL_PATH = os.getenv("MODEL_PATH", "EDSR_x2.pb")

    # -----------------------------
    # TTL (в секундах) для данных в Redis
    # upload:<task_id>    — исходные байты изображения (до обработки)
    # processed:<task_id> — результат апскейла (после обработки)
    # -----------------------------
    UPLOAD_TTL = int(os.getenv("UPLOAD_TTL", "3600"))
    PROCESSED_TTL = int(os.getenv("PROCESSED_TTL", "3600"))

    # -----------------------------
    # "Кнопки" для тестирования Celery
    #
    # task_always_eager:
    #   True  -> задачи выполняются синхронно в том же процессе (без реального воркера)
    #   False -> задачи уходят в очередь и выполняются воркером
    #
    # task_store_eager_result:
    #   True -> сохранять результат/статус, чтобы AsyncResult() видел SUCCESS/FAILURE
    # -----------------------------
    CELERY_TASK_ALWAYS_EAGER = os.getenv("CELERY_TASK_ALWAYS_EAGER", "0") == "1"
    CELERY_TASK_STORE_EAGER_RESULT = os.getenv("CELERY_TASK_STORE_EAGER_RESULT", "0") == "1"


class TestConfig(Config):
    """
    Конфигурация для тестов.

    Отличия от Config:
    - TESTING=True включает режим тестирования Flask.
    - Celery всегда eager (задачи выполняются сразу), чтобы тесты не зависели от отдельного воркера.
    - Используется отдельная Redis DB (по умолчанию /15), чтобы не портить рабочие данные.
    """

    TESTING = True

    # В тестах гарантируем синхронное выполнение задач и сохранение результатов.
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_STORE_EAGER_RESULT = True

    # Redis для тестов (по умолчанию localhost:6379/15).
    # В docker-compose для tests обычно прокидывается REDIS_URL=redis://redis:6379/15,
    # и тогда этот getenv переопределит значение.
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/15")

    # Чтобы Celery использовал тот же Redis, что и тестовая конфигурация.
    CELERY_BROKER_URL = REDIS_URL
    CELERY_RESULT_BACKEND = REDIS_URL
