# tasks.py

from __future__ import annotations

import os         # чтение переменных окружения (OPENCV_THREADS, PNG_COMPRESSION)
import time       # высокоточное измерение времени выполнения этапов
import logging    # логирование таймингов в stdout (видно в docker logs)

import cv2        # OpenCV: decode/encode и работа с потоками
import numpy as np  # NumPy: преобразование bytes -> массив для cv2.imdecode
from celery import shared_task  # декоратор для регистрации задачи Celery
from flask import current_app   # доступ к конфигу Flask внутри задачи (MODEL_PATH, TTL)

from app.redis_client import get_redis  # Redis-клиент (берёт URL из current_app.config)
from upscale import upscale_image       # функция, которая делает апскейл (самый тяжёлый этап)

# Создаём логгер модуля. В контейнере логи попадают в stdout -> docker logs.
logger = logging.getLogger(__name__)

# -----------------------------
# Настройки производительности
# -----------------------------
# OPENCV_THREADS — сколько потоков OpenCV использовать внутри одного процесса.
# В latency-режиме мы держим Celery concurrency=1, а ускорение даём за счёт потоков OpenCV.
OPENCV_THREADS = int(os.getenv("OPENCV_THREADS", "8"))

# Выставляем число потоков один раз на процесс при импорте модуля tasks.py.
# Это важно: не тратим время на установку каждый раз внутри task.
cv2.setNumThreads(OPENCV_THREADS)

# PNG_COMPRESSION — уровень сжатия PNG (0..9):
# 0 = быстрее всего, но больше размер; 9 = сильнее сжатие, но медленнее.
PNG_COMPRESSION = int(os.getenv("PNG_COMPRESSION", "1"))  # 0..9


@shared_task(name="tasks.upscale_task")
def upscale_task(task_id: str) -> dict:
    """
    Celery-задача апскейла по task_id.

    Вход:
    - task_id: UUID задачи (и ключа в Redis)

    Что делает:
    1) читает из Redis исходные байты upload:<task_id>
    2) декодирует в изображение (cv2.imdecode)
    3) апскейлит через модель (upscale_image)
    4) кодирует результат в PNG (cv2.imencode)
    5) сохраняет результат в Redis processed:<task_id> с TTL
    6) удаляет upload:<task_id> чтобы не держать лишнюю память
    7) логирует детальные тайминги по этапам
    """

    # t0 — стартовая точка профилирования всей задачи.
    t0 = time.perf_counter()

    # -----------------------------
    # 1) Забираем байты исходного файла из Redis
    # -----------------------------
    r = get_redis()
    upload_key = f"upload:{task_id}".encode()

    raw = r.get(upload_key)
    if raw is None:
        # Если ключа нет — вероятно истёк TTL UPLOAD_TTL или task_id неверный.
        raise FileNotFoundError("uploaded bytes not found (expired?)")

    t_get = time.perf_counter()

    # -----------------------------
    # 2) Decode bytes -> numpy image (BGR)
    # -----------------------------
    # np.frombuffer не копирует данные, а делает "view" поверх bytes (быстро).
    arr = np.frombuffer(raw, dtype=np.uint8)

    # imdecode преобразует массив байт в изображение BGR (как cv2.imread).
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        # Если декодирование не удалось — формат не поддержан или файл повреждён.
        raise ValueError("Unsupported or corrupted image")

    t_decode = time.perf_counter()

    # -----------------------------
    # 3) Upscale (основное время)
    # -----------------------------
    # upscale_image использует кешируемую DNN модель EDSR и делает апскейл x2.
    # model_path берём из Flask-конфига, доступного через current_app (благодаря ContextTask).
    up = upscale_image(img, model_path=current_app.config["MODEL_PATH"])

    t_up = time.perf_counter()

    # -----------------------------
    # 4) Encode результата в PNG bytes
    # -----------------------------
    # Качество/скорость регулируем PNG_COMPRESSION (0..9).
    ok, buf = cv2.imencode(
        ".png",
        up,
        [cv2.IMWRITE_PNG_COMPRESSION, max(0, min(PNG_COMPRESSION, 9))],
    )
    if not ok:
        raise RuntimeError("Failed to encode output image")

    # Преобразуем buffer OpenCV в "сырые" bytes для хранения в Redis.
    out_bytes = buf.tobytes()

    t_enc = time.perf_counter()

    # -----------------------------
    # 5) Сохраняем результат в Redis и чистим upload
    # -----------------------------
    processed_key = f"processed:{task_id}".encode()

    # PROCESSED_TTL ограничивает время хранения результата (защита от роста Redis).
    r.set(processed_key, out_bytes, ex=current_app.config["PROCESSED_TTL"])

    # Удаляем исходные байты сразу после обработки — экономим память/место в Redis.
    r.delete(upload_key)

    t_store = time.perf_counter()

    # -----------------------------
    # 6) Логируем тайминги
    # -----------------------------
    # Это ключ к пониманию "почему долго":
    # - get/decode/encode/store обычно миллисекунды,
    # - upscale чаще всего десятки секунд (особенно на CPU).
    logger.info(
        "TIMINGS task_id=%s threads=%s get=%.3fs decode=%.3fs upscale=%.3fs encode=%.3fs store=%.3fs total=%.3fs",
        task_id,
        OPENCV_THREADS,
        (t_get - t0),
        (t_decode - t_get),
        (t_up - t_decode),
        (t_enc - t_up),
        (t_store - t_enc),
        (t_store - t0),
    )

    # Возвращаем метаданные о файле.
    # Сам файл лежит в Redis под processed:<task_id>, а API отдаёт его как /processed/<task_id>.png
    return {"file": f"{task_id}.png", "opencv_threads": OPENCV_THREADS}
