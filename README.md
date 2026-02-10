# Домашнее задание к лекции «Celery» — сервис апскейлинга изображений (Flask + Celery + EDSR)

Специалист по машинному обучению подготовил модель апскейлинга **EDSR x2** (`EDSR_x2.pb`) и пример её использования.
Задача — реализовать сервис апскейлинга на **Flask + Celery** с 3 роутами:

- **POST `/upscale`** — принимает изображение и возвращает `task_id`
- **GET `/tasks/<task_id>`** — возвращает статус задачи и ссылку на результат при `SUCCESS`
- **GET `/processed/<file>`** — возвращает обработанный файл

Дополнительно реализовано:
- ✅ Модель читается **один раз на процесс** (кеширование DNN модели в `upscale.py`)
- ✅ Работа **без сохранения изображений на диск** (байты хранятся в Redis с TTL)
- ✅ Docker/Docker Compose
- ✅ Тесты (быстрые для CI и медленные интеграционные)

---

## Стек

- Flask (API)
- Celery (очередь задач)
- Redis (broker + result backend + хранилище байтов)
- OpenCV `dnn_superres` (апскейл EDSR x2)

---

## Структура проекта

```
C:.
|   docker-compose.yml
|   Dockerfile
|   EDSR_x2.pb
|   Example_AfterUpscalingImage_from_API.png
|   lama_300px.png
|   pytest.ini
|   README.md
|   requirements.txt
|   tasks.py
|   test_requests.http
|   upscale.py
|
+---app
|       celery_app.py
|       celery_worker.py
|       config.py
|       redis_client.py
|       routes.py
|       wsgi.py
|       __init__.py
|
\---tests
        conftest.py
        test_api.py
        test_api_fast.py
```

---

## Быстрый старт (Docker)

### 1) Запуск сервисов
Из корня проекта:

```bash
docker compose up --build
```

Поднимутся контейнеры:
- `redis` — Redis
- `web` — Flask + gunicorn (API)
- `worker` — Celery worker (обработка)

API будет доступен на:
- `http://localhost:5000`

### 2) Проверка API

#### POST `/upscale`
**Windows PowerShell** (важно использовать `curl.exe`, а не алиас PowerShell):
```powershell
curl.exe -F "file=@lama_300px.png" http://localhost:5000/upscale
```

Ответ:
```json
{"task_id":"<uuid>"}
```

#### GET `/tasks/<task_id>` (обычный статус)
```powershell
$taskId="<uuid>"
Invoke-RestMethod "http://localhost:5000/tasks/$taskId"
```

#### GET `/tasks/<task_id>?wait=25` (long polling)
Один запрос ждёт до 25 секунд завершения:
```powershell
Invoke-RestMethod "http://localhost:5000/tasks/$taskId?wait=25"
```

Если задача завершилась успешно:
```json
{
  "task_id":"<uuid>",
  "status":"SUCCESS",
  "file":"<uuid>.png",
  "url":"/processed/<uuid>.png"
}
```

#### GET `/processed/<file>` — открыть результат в браузере
Открой:
```
http://localhost:5000/processed/<uuid>.png
```

---

## Настройки производительности (worker)

### OPENCV_THREADS
Для ускорения **одной** картинки используем один Celery воркерный процесс (`--concurrency=1`),
а OpenCV даём несколько потоков.

В `docker-compose.yml`:
- `OPENCV_THREADS=8` (подбирается под CPU)

### PNG_COMPRESSION
Сжатие PNG (0..9). Меньше — быстрее, но файл больше.
- `PNG_COMPRESSION=1`

### UPSCALER_PROFILE
Профилирование в логах (полезно для диагностики):
- `UPSCALER_PROFILE=1`

> По замерам на тестовом изображении 300×300 основное время занимает именно `upscale` (инференс модели).

---

## Тестирование

В проекте два типа тестов:

### Быстрые (для CI, секунды)
Проверяют контракт API и работу роутов, **мокая** апскейл (без запуска модели).

```bash
docker compose run --rm tests pytest -q -m "not slow"
```

### Медленные интеграционные (реальная модель, десятки секунд)
```bash
docker compose run --rm tests pytest -q -m slow
```

### Все тесты
```bash
docker compose run --rm tests pytest -q
```

> Сервис `tests` использует отдельную Redis DB `15`, т.к. фикстуры делают `flushdb`.

---

## REST Client (VS Code)

Файл `test_requests.http` предназначен для расширения **REST Client** (Humao):
- отправка изображения
- получение статуса
- получение результата

Открой файл в VS Code и нажимай **Send Request** по секциям.

Содержание файла
```bash
### Переменные окружения
@host = http://localhost:5000
@task_id = {{task_create.response.body.task_id}}
@file_name = {{task_id}}.png


### 1) POST /upscale (multipart/form-data)
# В VSCode REST Client файл указывается через < ./path/to/file
# Убедись, что lama_300px.png лежит рядом с этим .http файлом (или поправь путь)
# @name task_create
POST {{host}}/upscale
Content-Type: multipart/form-data; boundary=----WebKitFormBoundary7MA4YWxkTrZu0gW

------WebKitFormBoundary7MA4YWxkTrZu0gW
Content-Disposition: form-data; name="file"; filename="lama_300px.png"
Content-Type: image/png

< ./lama_300px.png
------WebKitFormBoundary7MA4YWxkTrZu0gW--


### 2) GET /tasks/<task_id> (статус)
GET {{host}}/tasks/{{task_id}}?wait=3

### 3) GET /processed/<file> (скачать результат)
# REST Client покажет бинарь в ответе; чтобы сохранить - удобнее curl/PowerShell,
# но для проверки 200 OK этого достаточно.
GET {{host}}/processed/{{file_name}}

```
---

## Краткое описание файлов

### Корень проекта
- **docker-compose.yml** — запуск `redis`, `web`, `worker`, `tests`
- **Dockerfile** — сборка образа приложения (Flask + зависимости)
- **EDSR_x2.pb** — модель EDSR x2 (бинарник)
- **Example_AfterUpscalingImage_from_API.png** — пример результата апскейла
- **lama_300px.png** — тестовое изображение для запросов/тестов
- **pytest.ini** — конфигурация pytest и маркеры (`slow`)
- **requirements.txt** — зависимости Python
- **tasks.py** — Celery-задачи (Redis → апскейл → Redis), настройка потоков OpenCV
- **test_requests.http** — запросы для VS Code REST Client
- **upscale.py** — работа с моделью: кеширование загрузки, апскейл из bytes, профилирование/настройка PNG

### Пакет `app/`
- **app/__init__.py** — фабрика `create_app()`, регистрация роутов и Celery
- **app/config.py** — конфигурация (Redis URL, TTL, путь к модели, eager-настройки для тестов)
- **app/redis_client.py** — создание Redis-клиента из конфигурации
- **app/celery_app.py** — сборка Celery instance и привязка Flask app context к задачам
- **app/celery_worker.py** — точка входа для Celery worker, импорт задач
- **app/routes.py** — роуты `/upscale`, `/tasks/<id>` (включая `?wait=`), `/processed/<file>`
- **app/wsgi.py** — WSGI entrypoint для gunicorn

### Тесты `tests/`
- **tests/conftest.py** — фикстуры Flask test client + Redis, очистка DB
- **tests/test_api_fast.py** — быстрые контрактные тесты (мок апскейла)
- **tests/test_api.py** — интеграционный тест с реальным апскейлом (`@pytest.mark.slow`)

---

## Примечания
- Для долгих вычислений удобнее использовать `GET /tasks/<id>?wait=25`, чтобы не дергать статус вручную много раз.

# Вывод о проделанной работе

Мы собрали **рабочий сервис апскейлинга** на базе **Flask + Celery + Redis + OpenCV (EDSR x2)** и довели его до состояния, которое соответствует ТЗ и удобно проверять/тестировать.

## Что реализовано

- **POST `/upscale`**  
  Принимает изображение (`multipart/form-data`, поле `file`), сохраняет байты в Redis и ставит Celery-задачу. Возвращает `task_id` (HTTP 202).

- **GET `/tasks/<task_id>`**  
  Возвращает статус задачи (`PENDING/STARTED/SUCCESS/FAILURE`).  
  При `SUCCESS` отдаёт `file` и `url` на результат.

- **GET `/processed/<file>`**  
  Возвращает обработанный PNG из Redis (без хранения на диске).  
  Есть валидация имени файла (`<uuid>.png`) и корректные ответы 400/404.

## Дополнительные пункты задания

- **Модель читается один раз на процесс**: реализован кеш загрузки модели в `upscale.py` (singleton + lock).
- **Без сохранения изображений на диск**: вход и выход хранятся в Redis (`upload:<id>`, `processed:<id>`) с TTL.
- **Dockerизация**:
  - `web` (gunicorn + Flask API)
  - `worker` (Celery)
  - `redis`
  - `tests` (запуск pytest внутри контейнера)
- **Тесты**:
  - быстрые контрактные (для CI) — без запуска модели (мок апскейла)
  - медленные интеграционные — реальный апскейл (`@pytest.mark.slow`)

## Улучшения, сделанные по ходу

- Добавлен **long polling**: `GET /tasks/<id>?wait=25`, чтобы клиент не делал много запросов вручную.
- Исправлена проблема с **unregistered task** — воркер импортирует модуль задач и использует корректный Celery app.
- Добавлено профилирование этапов в задаче (`TIMINGS ...`), чтобы понять, где время:
  - по результатам замера **почти всё время уходит в `upscale` (~38s)**, а decode/encode/store — миллисекунды.
- Настроен режим **latency**:
  - `celery --concurrency=1` (одна задача за раз)
  - `OPENCV_THREADS=8` (ускорение одной картинки за счёт потоков OpenCV)
  - `PNG_COMPRESSION=1` (быстрее кодирование PNG)

## Как теперь работать

- Поднять сервис: `docker compose up --build`
- Быстрые тесты (CI): `docker compose run --rm tests pytest -m "not slow"`
- Медленные тесты: `docker compose run --rm tests pytest -m slow`
- Открывать результат в браузере: `http://localhost:5000/processed/<uuid>.png`

## Итог

Получился **полностью рабочий API**, докеризированный, с очередью задач, хранением результатов в Redis, и с тестами (быстрыми и интеграционными).

