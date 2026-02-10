# app/__init__.py

# Импортируем класс Flask — основной объект приложения.
from flask import Flask

# Импорт конфигурации по умолчанию (Config) и фабрики Celery-инстанса.
from .config import Config
from .celery_app import make_celery


def create_app(config_object=Config) -> Flask:
    """
    Фабрика приложения Flask.

    Зачем нужна фабрика:
    - Позволяет создавать приложение с разной конфигурацией (prod/test/dev),
      передавая нужный config_object.
    - Упрощает тестирование: в tests/conftest.py можно создать app с TestConfig.
    """

    # Создаём экземпляр Flask-приложения.
    app = Flask(__name__)

    # Загружаем настройки из объекта конфигурации.
    # Config обычно содержит: REDIS_URL, MODEL_PATH, TTL, celery eager flags и т.п.
    app.config.from_object(config_object)

    # Импортируем blueprint с роутами (POST /upscale, GET /tasks/<id>, GET /processed/<file>)
    # Импорт делается внутри функции, чтобы избежать циклических импортов при старте приложения.
    from .routes import bp as routes_bp

    # Регистрируем blueprint в приложении.
    # После этого все эндпоинты из app/routes.py становятся доступны в API.
    app.register_blueprint(routes_bp)

    # Создаём и настраиваем Celery, привязывая его к Flask app context.
    # make_celery(app) обычно:
    # - выставляет broker/backend (redis://...)
    # - настраивает выполнение задач (eager в тестах)
    # - обеспечивает доступ к current_app внутри задач
    #
    # Сохраняем Celery-инстанс в app.extensions, это стандартное место для расширений Flask.
    # Так в routes.py можно достать celery через current_app.extensions["celery"].
    app.extensions["celery"] = make_celery(app)

    # Возвращаем полностью настроенное Flask-приложение.
    return app
