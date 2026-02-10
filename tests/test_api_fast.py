# tests/test_api_fast.py

#import io     # (в текущем коде не используется; можно удалить, но мы только комментируем)
import uuid   # нужен для генерации случайного UUID в тесте на "файл отсутствует"

import tasks  # импортируем модуль задач, чтобы можно было monkeypatch-ить upscale_image


def test_post_upscale_without_file_returns_400(client):
    """
    Контрактный тест валидации:
    - если клиент не прислал поле "file" в multipart/form-data,
      сервер должен вернуть 400 и JSON с ключом "error".
    """
    resp = client.post("/upscale", data={}, content_type="multipart/form-data")
    assert resp.status_code == 400
    assert "error" in resp.json


def test_get_processed_with_bad_name_returns_400(client):
    """
    Контрактный тест безопасности/валидации имени файла:
    - /processed/<file> должен принимать только "<uuid>.png"
    - если имя не подходит под регулярку, ожидаем 400 + сообщение об ошибке
    """
    resp = client.get("/processed/not-a-uuid.png")
    assert resp.status_code == 400
    assert resp.json["error"] == "invalid file name"


def test_get_processed_valid_uuid_but_missing_returns_404(client):
    """
    Контрактный тест поведения при отсутствии результата:
    - даже если имя файла корректное (<uuid>.png),
      но в Redis нет ключа processed:<uuid> (или TTL истёк),
      сервер должен вернуть 404.
    """
    fake_id = str(uuid.uuid4())
    resp = client.get(f"/processed/{fake_id}.png")
    assert resp.status_code == 404
    assert resp.json["error"] == "file not found or expired"


def test_upscale_flow_fast_mocked(client, monkeypatch):
    """
    Быстрый контрактный тест полного сценария, но БЕЗ тяжёлой модели.

    Идея:
    - "самое дорогое" в системе — инференс EDSR (upscale_image).
    - для CI нам важнее проверить API-поток и интеграцию Flask↔Celery↔Redis,
      а не скорость/качество апскейла.
    - поэтому подменяем upscale_image на функцию, которая просто возвращает входное изображение.

    Что проверяем:
    1) POST /upscale принимает файл и возвращает task_id
    2) GET /tasks/<id> возвращает SUCCESS и корректный url результата
    3) GET /processed/<id>.png отдаёт PNG-байты
    """

    # monkeypatch.setattr(...) подменяет атрибут в импортированном модуле tasks.
    # Важно: в tasks.py upscale_image импортирован как:
    #   from upscale import upscale_image
    # поэтому мокать нужно именно tasks.upscale_image (а не upscale.upscale_image).
    monkeypatch.setattr(tasks, "upscale_image", lambda img, model_path: img)

    # Берём тестовую картинку из репозитория и отправляем в /upscale.
    with open("lama_300px.png", "rb") as f:
        resp = client.post(
            "/upscale",
            data={"file": (f, "lama.png")},
            content_type="multipart/form-data",
        )

    assert resp.status_code == 202
    task_id = resp.json["task_id"]

    # В тестовой конфигурации TestConfig Celery eager=True,
    # поэтому задача выполняется синхронно и статус должен быть SUCCESS сразу.
    resp2 = client.get(f"/tasks/{task_id}")
    assert resp2.status_code == 200
    assert resp2.json["status"] == "SUCCESS"

    # Проверяем, что API возвращает ожидаемое имя и ссылку.
    assert resp2.json["file"] == f"{task_id}.png"
    assert resp2.json["url"] == f"/processed/{task_id}.png"

    # Запрашиваем результат и проверяем, что это PNG и что тело не пустое.
    img = client.get(resp2.json["url"])
    assert img.status_code == 200
    assert img.headers["Content-Type"].startswith("image/png")
    assert len(img.data) > 100  # минимальная проверка, что пришли байты
