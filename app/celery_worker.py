# app/celery_worker.py

from __future__ import annotations

# Импортируем фабрику Flask-приложения.
# Важно: мы импортируем create_app так, чтобы создать полноценный Flask app
# и получить из него уже настроенный Celery-инстанс.
from app.__init__ import create_app

# Импортируем базовую конфигурацию.
# В ней, как правило, прописаны:
# - CELERY_BROKER_URL / CELERY_RESULT_BACKEND (Redis),
# - MODEL_PATH,
# - TTL значения и т.п.
from app.config import Config

# Создаём Flask-приложение (полностью настроенное: конфиг, роуты, celery extension).
# Это происходит при импорте модуля celery_worker.
flask_app = create_app(Config)

# Забираем Celery-инстанс из app.extensions.
# Это тот же Celery, что используется во Flask-роутах через current_app.extensions["celery"].
celery = flask_app.extensions["celery"]

# ВАЖНО:
# Celery worker должен "увидеть" (импортировать) модуль, где определены задачи,
# иначе задачи не будут зарегистрированы и воркер будет писать:
#   "Received unregistered task of type 'tasks.upscale_task'"
#
# Этот импорт гарантирует регистрацию задач из tasks.py при старте воркера.
# noqa: F401 — чтобы линтер не ругался, что импорт "не используется" напрямую.
import tasks  # noqa: F401
