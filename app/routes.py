# app/routes.py

from __future__ import annotations

import io          # понадобится, чтобы отдавать bytes как файл через send_file (BytesIO)
import os          # используется для отделения task_id от имени файла
import re          # регулярка для валидации имени файла в /processed/<file>
import time        # используется для long polling (ожидание статуса задачи)
import uuid        # генерация уникального task_id

from celery.result import AsyncResult          # объект для чтения статуса/результата Celery-задачи
from flask import Blueprint, current_app, jsonify, request, send_file  # Flask API утилиты

from .redis_client import get_redis            # единая точка создания Redis-клиента

# Blueprint: позволяет держать роуты отдельно от фабрики create_app()
bp = Blueprint("routes", __name__)

# Разрешаем отдавать только файлы вида "<uuid>.png"
# Это защита от странных путей и попыток "path traversal" (../../etc/passwd) и т.п.
FILENAME_RE = re.compile(r"^[a-f0-9\-]{36}\.png$")


@bp.post("/upscale")
def upscale_route():
    """
    POST /upscale
    Принимает: multipart/form-data, поле "file" (изображение)
    Возвращает: {"task_id": "<uuid>"} (HTTP 202)

    Логика:
    1) принять файл из запроса
    2) прочитать байты
    3) сохранить байты в Redis под ключом upload:<task_id> с TTL
    4) поставить задачу Celery на обработку этого task_id
    """
    # Проверяем, что клиент действительно прислал файл в multipart/form-data.
    if "file" not in request.files:
        return jsonify({"error": "file is required (multipart/form-data, field name 'file')"}), 400

    # Получаем объект файла (werkzeug FileStorage).
    f = request.files["file"]

    # Читаем все байты файла в память.
    raw = f.read()
    if not raw:
        return jsonify({"error": "empty file"}), 400

    # Генерируем task_id. Он используется и как идентификатор задачи, и как часть ключей Redis.
    task_id = str(uuid.uuid4())

    # Сохраняем входные байты в Redis.
    # Ключи делаем стабильными и простыми: upload:<task_id>.
    r = get_redis()
    upload_key = f"upload:{task_id}".encode()

    # TTL берём из Flask-config (UPLOAD_TTL).
    # Это защищает Redis от бесконечного накопления данных при незавершённых/забытых задачах.
    r.set(upload_key, raw, ex=current_app.config["UPLOAD_TTL"])

    # ВАЖНО:
    # Мы запускаем задачу через импортированную функцию upscale_task, а не через send_task().
    # Это снижает риск ситуаций, когда воркер "не видит" задачу или статус остаётся PENDING.
    # Импорт внутри функции помогает избежать циклических импортов при старте приложения.
    from tasks import upscale_task  # local import to avoid circular imports at startup

    # Ставим задачу в очередь (или выполняем сразу, если в тестах включён eager mode).
    # task_id задаём явно — он совпадает с ключами Redis и упрощает работу API.
    upscale_task.apply_async(args=[task_id], task_id=task_id)

    # 202 Accepted: задача принята, обработка идёт асинхронно.
    return jsonify({"task_id": task_id}), 202


@bp.get("/tasks/<task_id>")
def task_status(task_id: str):
    """
    GET /tasks/<task_id>
    Возвращает статус Celery задачи.
    Дополнительно поддерживает long polling: ?wait=25
      - сервер будет "ждать" до 25 секунд, пока задача не перейдёт в SUCCESS/FAILURE,
        и только потом вернёт ответ (или вернёт текущий статус по таймауту).

    Это удобно клиенту: меньше ручного "дёргания" эндпоинта в цикле.
    """
    # Берём Celery-инстанс, который был создан в create_app() и сохранён в app.extensions.
    celery = current_app.extensions["celery"]

    # Парсим query параметр wait.
    # Если клиент передал не число — отдаём 400.
    try:
        wait = float(request.args.get("wait", "0") or "0")
    except ValueError:
        return jsonify({"error": "wait must be a number"}), 400

    # Ограничиваем wait, чтобы не держать соединение слишком долго (и не упереться в таймауты gunicorn/proxy).
    wait = max(0.0, min(wait, 25.0))

    # Интервал опроса статуса (баланс между "быстро узнать" и "не нагружать бекенд").
    poll_interval = 0.25  # seconds

    # Дедлайн ожидания.
    deadline = time.monotonic() + wait

    # AsyncResult читает состояние задачи из result backend (у нас Redis).
    res = AsyncResult(task_id, app=celery)

    # Если wait > 0 — делаем long polling:
    # пока задача в промежуточных состояниях и мы не вышли за дедлайн — спим и проверяем снова.
    while (
        wait > 0
        and res.state in ("PENDING", "RECEIVED", "STARTED", "RETRY")
        and time.monotonic() < deadline
    ):
        time.sleep(poll_interval)
        res = AsyncResult(task_id, app=celery)

    # Базовый ответ: task_id + текущее состояние
    payload = {"task_id": task_id, "status": res.state}

    # Если задача завершена успешно — формируем ссылку на файл.
    # Имя файла детерминированное: <task_id>.png
    if res.state == "SUCCESS":
        file_name = f"{task_id}.png"
        payload["file"] = file_name
        payload["url"] = f"/processed/{file_name}"

    # Если задача упала — возвращаем минимальное сообщение (без traceback), чтобы не светить внутренности.
    elif res.state == "FAILURE":
        payload["error"] = "processing failed"

    return jsonify(payload), 200


@bp.get("/processed/<path:file>")
def processed_file(file: str):
    """
    GET /processed/<file>
    Возвращает обработанное изображение.

    Источник данных:
    - байты результата лежат в Redis по ключу processed:<task_id>
    - task_id извлекается из имени файла "<uuid>.png"
    """
    # Валидация имени файла защищает от некорректных запросов и потенциальных атак на путь.
    if not FILENAME_RE.match(file):
        return jsonify({"error": "invalid file name"}), 400

    # Выделяем task_id (убираем расширение .png)
    task_id = os.path.splitext(file)[0]

    # Достаём результат из Redis.
    r = get_redis()
    processed_key = f"processed:{task_id}".encode()
    data = r.get(processed_key)

    # Если нет данных — либо задача ещё не завершилась, либо TTL истёк, либо task_id неверный.
    if data is None:
        return jsonify({"error": "file not found or expired"}), 404

    # Возвращаем bytes как файл без сохранения на диск.
    # BytesIO позволяет send_file работать как с "файлом в памяти".
    return send_file(
        io.BytesIO(data),
        mimetype="image/png",
        as_attachment=False,   # True -> браузер скачивает, False -> пытается показать
        download_name=file,    # имя файла, которое увидит клиент
        max_age=60,            # кеширование на стороне клиента (сек)
    )
