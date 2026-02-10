# app/wsgi.py

# Импортируем фабрику Flask-приложения.
# create_app() собирает приложение: загружает конфиг, регистрирует роуты и подключает Celery.
from app.__init__ import create_app

# Создаём WSGI-приложение, которое будет подхватывать gunicorn.
# Gunicorn обычно запускается примерно так:
#   gunicorn -b 0.0.0.0:5000 app.wsgi:app
# Здесь "app" — это переменная ниже.
app = create_app()
