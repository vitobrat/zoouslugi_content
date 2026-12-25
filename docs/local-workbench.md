# Разработка в Linux/WSL: одни исходники, два процесса

Для сервера используйте [инструкцию Docker Compose](server-deployment.md). Этот вариант нужен для разработки: FastAPI отдаёт браузерный интерфейс и ставит задания, а отдельный исполнитель забирает их из общей SQLite. Закрытие браузера не останавливает исполнителя.

1. Установите зависимости из lock-файлов: `uv sync --locked --group references`, `npm ci`, `npm --prefix frontend ci`, `npm --prefix frontend run build`. Для рендера выполните `npm run setup-renderer`. Понадобятся Pi, Codex CLI, бренд-кит, `../zoouslugi_ai_rules/` и контентные навыки в `~/.agents/skills/`.
2. Используйте отдельный экземпляр MinIO. Храните его каталог данных на постоянном диске, а файлы с ключами доступа — вне Git с правами `0600`. Генерации не используют файловое хранилище как скрытую замену недоступному MinIO.
3. В обоих процессах укажите один и тот же абсолютный путь к базе и одно хранилище:

   ```bash
   source .venv/bin/activate
   export PI_STUDIO_DATA="$PWD/data"
   export PI_MINIO_ENDPOINT="127.0.0.1:9000"
   export PI_MINIO_BUCKET="pi-studio"
   export PI_MINIO_ACCESS_KEY_FILE="/path/to/access-key"
   export PI_MINIO_SECRET_KEY_FILE="/path/to/secret-key"
   export PI_MINIO_SECURE=false
   export PI_LEGACY_READONLY=1
   ```

4. В первом терминале запустите `python -m uvicorn main:create_app --factory --host 127.0.0.1 --port 8000 --no-proxy-headers`. Ответ `200` от `http://127.0.0.1:8000/healthz` означает готовность API. Во втором терминале, с теми же переменными, запустите `python -m workbench.worker`. Не запускайте несколько исполнителей на одну базу.
5. Откройте [студию](http://127.0.0.1:8000/). Для полной проверки недостаточно открыть главную: проверьте готовность идей, файлы и правки. Если закончилась подписка или истёк вход, устраните причину и повторите только неудавшуюся позицию в интерфейсе.

Для чистой приёмочной среды `scripts/acceptance_stack.py` запускает отдельные API, исполнитель и MinIO на временных loopback-портах. Нужен настоящий бинарник MinIO (`--minio`); скрипт выдаёт адрес тестов через `PI_TEST_URL`, а при выходе останавливает только свои процессы. Управляемый прогон `scripts/live_workbench.py --execute` отправляет **настоящие** запросы модели. Не используйте его как проверку доступности сервера.
