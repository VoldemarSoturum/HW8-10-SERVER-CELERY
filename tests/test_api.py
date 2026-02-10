# tests/test_api.py

import pytest  # pytest нужен для маркеров (slow) и вообще для запуска теста


@pytest.mark.slow
def test_upscale_flow(client):
    """
    Интеграционный (медленный) тест полного сценария API.

    Почему slow:
    - здесь выполняется реальный апскейл через модель EDSR,
      что может занимать десятки секунд даже на небольших изображениях.

    Что проверяем:
    1) POST /upscale принимает файл и возвращает task_id
    2) GET /tasks/<id> возвращает SUCCESS и ссылку на результат
    3) GET /processed/<file> отдаёт PNG-байты результата
    """

    # 1) Отправляем тестовую картинку из репозитория в роут /upscale.
    # Flask test client работает без реального HTTP-сервера, но полностью проходит код роутов.
    with open("lama_300px.png", "rb") as f:
        resp = client.post(
            "/upscale",
            data={"file": (f, "lama.png")},
            content_type="multipart/form-data",
        )

    # Ожидаем 202 Accepted — задача поставлена в очередь/выполнена асинхронно.
    assert resp.status_code == 202

    # Из ответа достаём task_id (UUID).
    task_id = resp.json["task_id"]

    # 2) Запрашиваем статус задачи.
    # В тестовой конфигурации TestConfig Celery работает в eager mode,
    # поэтому задача выполняется синхронно и должна быть SUCCESS сразу.
    resp2 = client.get(f"/tasks/{task_id}")
    assert resp2.status_code == 200
    assert resp2.json["status"] == "SUCCESS"

    # Проверяем, что сервер вернул имя файла результата и оно PNG.
    assert resp2.json["file"].endswith(".png")

    # URL, по которому можно скачать/посмотреть результат.
    url = resp2.json["url"]

    # 3) Скачиваем результат по /processed/<uuid>.png
    img = client.get(url)
    assert img.status_code == 200

    # Content-Type должен быть image/png (или начинаться с него).
    assert img.headers["Content-Type"].startswith("image/png")

    # Минимальная проверка, что пришли какие-то байты, а не пустой ответ.
    # (порог 1000 — просто защита от "совсем пустого" результата)
    assert len(img.data) > 1000
