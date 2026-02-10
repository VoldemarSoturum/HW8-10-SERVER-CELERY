# upscale.py

from __future__ import annotations

import os          # чтение переменных окружения (UPSCALER_PROFILE, PNG_COMPRESSION)
import threading   # блокировка для потокобезопасной инициализации модели (singleton)
import time        # профилирование этапов decode/upscale/encode
from typing import Optional  # типизация для глобальных переменных

import cv2         # OpenCV: decode/encode + dnn_superres использует OpenCV runtime
import numpy as np # NumPy: bytes -> массив для cv2.imdecode
from cv2 import dnn_superres # модуль OpenCV для super-resolution (EDSR, ESPCN, FSRCNN и т.п.)

# -------------------------------------------------------------------
# Кеширование модели (singleton per process)
# -------------------------------------------------------------------
# Задача: не читать/не парсить файл модели EDSR_x2.pb при каждом вызове upscale,
# а загрузить его один раз на процесс и переиспользовать.
#
# Это особенно важно для Celery:
# - каждый воркерный процесс держит модель у себя в памяти
# - повторные задачи используют уже загруженную модель
_SCALER: Optional[dnn_superres.DnnSuperResImpl] = None

# Лок защищает от ситуации, когда несколько потоков одновременно попытаются загрузить модель.
# (Например, если код будет использоваться в многопоточном режиме.)
_LOCK = threading.Lock()

# Запоминаем путь к модели, чтобы понимать: текущий кеш соответствует model_path или нет.
_LOADED_MODEL_PATH: Optional[str] = None

# -------------------------------------------------------------------
# Параметры профилирования и кодирования (настраиваются через env)
# -------------------------------------------------------------------
# UPSCALER_PROFILE=1 -> печать таймингов в stdout (может быть полезно в отладке)
UPSCALER_PROFILE = os.getenv("UPSCALER_PROFILE", "0") == "1"

# PNG_COMPRESSION: 0..9
# - ниже = быстрее кодирование, но больше размер
# - выше = сильнее сжатие, но медленнее
# Важно: этот параметр используется при encoding PNG в _encode_image().
PNG_COMPRESSION = int(os.getenv("PNG_COMPRESSION", "3"))  # 0..9 (lower=faster, bigger file)


def _get_scaler(model_path: str) -> dnn_superres.DnnSuperResImpl:
    """
    Возвращает готовый scaler (DnnSuperResImpl), загруженный моделью EDSR x2.

    Реализовано как "ленивый singleton":
    - если модель уже загружена и model_path совпадает, возвращаем кеш
    - иначе загружаем и кешируем

    Потокобезопасность:
    - используется lock + "double-check" чтобы не загрузить модель дважды
    """
    global _SCALER, _LOADED_MODEL_PATH

    # Быстрая ветка: модель уже загружена и соответствует нужному пути
    if _SCALER is not None and _LOADED_MODEL_PATH == model_path:
        return _SCALER

    # Медленная ветка: надо загрузить модель (или заменить кеш, если путь поменялся)
    with _LOCK:
        # Double-check под lock на случай гонки между потоками
        if _SCALER is not None and _LOADED_MODEL_PATH == model_path:
            return _SCALER

        # Создаём scaler-объект OpenCV super-resolution
        scaler = dnn_superres.DnnSuperResImpl_create()

        # Загружаем weights/graph из файла модели
        scaler.readModel(model_path)

        # Указываем тип модели и scale factor:
        # "edsr", 2 -> EDSR x2
        scaler.setModel("edsr", 2)

        # Сохраняем в глобальный кеш
        _SCALER = scaler
        _LOADED_MODEL_PATH = model_path
        return _SCALER


def upscale_image(image_bgr: np.ndarray, model_path: str) -> np.ndarray:
    """
    Апскейл изображения в формате BGR (как в OpenCV) в 2 раза.

    Вход:
    - image_bgr: numpy array (H x W x 3), BGR
    - model_path: путь к .pb модели (EDSR_x2.pb)

    Выход:
    - numpy array увеличенного изображения (BGR)
    """
    scaler = _get_scaler(model_path)
    return scaler.upsample(image_bgr)


def _encode_image(image_bgr: np.ndarray, out_format: str) -> bytes:
    """
    Кодирует изображение (numpy BGR) в bytes.

    out_format:
    - ".png" (по умолчанию) — использует PNG_COMPRESSION
    - ".jpg"/".jpeg" и другие — кодирование по умолчанию OpenCV

    Возвращает:
    - bytes результата (готовые для отдачи по сети / сохранения в Redis)
    """
    # Нормализуем формат: добавляем точку, приводим к lower
    fmt = out_format.lower().strip()
    if not fmt.startswith("."):
        fmt = "." + fmt

    # Для PNG мы явно задаём уровень сжатия, чтобы управлять скоростью/размером.
    if fmt == ".png":
        comp = max(0, min(PNG_COMPRESSION, 9))
        ok, buf = cv2.imencode(".png", image_bgr, [cv2.IMWRITE_PNG_COMPRESSION, comp])
    else:
        ok, buf = cv2.imencode(fmt, image_bgr)

    if not ok:
        # Если кодирование не удалось — это обычно означает проблемы с форматом/данными.
        raise RuntimeError("Failed to encode output image")

    return buf.tobytes()


def upscale_bytes(input_bytes: bytes, model_path: str, out_format: str = ".png") -> bytes:
    """
    Полный пайплайн "без диска":
    bytes -> decode -> upscale -> encode -> bytes

    Используется сервисом (Celery задачей), чтобы:
    - не писать входные/выходные изображения на диск
    - хранить всё в Redis (upload/processed) и отдавать по API

    Профилирование (если UPSCALER_PROFILE=1):
    - печатает decode/upscale/encode/total в stdout
    """
    # Включаем профилирование только если env-флаг установлен
    t0 = time.perf_counter() if UPSCALER_PROFILE else 0.0

    # bytes -> массив uint8 -> cv2.imdecode
    arr = np.frombuffer(input_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Unsupported or corrupted image")

    t_decode = time.perf_counter() if UPSCALER_PROFILE else 0.0

    # Апскейл (самый дорогой шаг)
    up = upscale_image(img, model_path=model_path)

    t_up = time.perf_counter() if UPSCALER_PROFILE else 0.0

    # Кодирование в bytes (PNG/JPG и т.п.)
    out = _encode_image(up, out_format=out_format)

    # Печатаем тайминги (может быть полезно при ручной отладке)
    if UPSCALER_PROFILE:
        t_enc = time.perf_counter()
        print(
            f"[upscale_bytes] decode={(t_decode - t0):.3f}s "
            f"upscale={(t_up - t_decode):.3f}s "
            f"encode={(t_enc - t_up):.3f}s "
            f"total={(t_enc - t0):.3f}s "
            f"out={out_format} png_comp={PNG_COMPRESSION}"
        )

    return out


def upscale(input_path: str, output_path: str, model_path: str = "EDSR_x2.pb") -> None:
    """
    "Старый" дисковый API (оставлен для совместимости и локального примера).

    Отличие от upscale_bytes:
    - читает изображение с диска (cv2.imread)
    - пишет результат на диск (cv2.imwrite)

    При этом модель всё равно кешируется (loaded once per process).
    """
    image = cv2.imread(input_path)
    if image is None:
        raise ValueError(f"Cannot read image from {input_path}")

    result = upscale_image(image, model_path=model_path)
    if not cv2.imwrite(output_path, result):
        raise RuntimeError(f"Cannot write image to {output_path}")


def example():
    """
    Пример использования дисковой функции upscale():
    lama_300px.png -> lama_600px.png
    """
    upscale("lama_300px.png", "lama_600px.png")


if __name__ == "__main__":
    # Позволяет запускать файл напрямую и получить результат апскейла локально.
    example()
