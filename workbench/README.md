# Запуск workbench

Все команды выполняются из `pi_content_studio`, в окружении `source .venv/bin/activate`.
При отсутствии `PI_STUDIO_DATA` используется `data/` рядом с `main.py`.

```bash
export PI_STUDIO_DATA="$PWD/data"
export PI_LEGACY_READONLY=1
python -m workbench.migrate
PI_STUDIO_MIGRATIONS=wait uvicorn main:create_app --factory --host 127.0.0.1 --port 8000 --no-proxy-headers
```

В другом терминале с тем же окружением:

```bash
source .venv/bin/activate
python -m workbench.worker
```

`GET /healthz` становится доступен после завершения миграций, без входа в Pi.
Веб и worker используют один **локальный** том SQLite, но разные файловые
блокировки. Worker может стартовать первым: он ждёт актуальную версию схемы,
затем фиксирует прерванные попытки как неудачные с неизвестным исходом
и принимает задания из очереди. Второй worker на том же томе не запускается.

## Миграции в Compose

По умолчанию (`PI_STUDIO_MIGRATIONS=auto`) миграцию выполняет web в lifespan
до обслуживания HTTP; worker сам не меняет схему. Для явного одноразового
шага остановите web и worker, сделайте согласованную резервную копию БД
и объектов, задайте web `PI_STUDIO_MIGRATIONS=wait`, затем выполните:

```bash
docker compose run --rm --no-deps web python -m workbench.migrate
docker compose up -d
```

Можно вынести ту же команду в одноразовый Compose-сервис на образе web
с таким же `PI_STUDIO_DATA` и томом, а web и worker запускать по
`condition: service_completed_successfully`. `PI_LEGACY_READONLY=1` оставляет
старые запросы и их файлы доступными через GET, отключая legacy POST.

## Управляемые проверки

- `create_app(store=path, author=legacy_author, objects=object_port)` также
  допускает старую позиционную форму `create_app(path, legacy_author)`.
- Только явно переданный `executor=` запускает штатный worker в lifespan
  тестового приложения; обычный web не исполняет задания workbench.
- Для отдельного процесса, проверки перезапуска или конечного набора работ:
  `await Worker(path, fake_executor).run_until_idle()` после миграции.
- Объекты: `put(path, key, name)` и `fetch(descriptor, destination)` синхронные;
  исполнитель: `await executor.execute(job)`. В тестах можно остановить
  конкретный вызов до ответа и проверить состояние через HTTP.
- `wb_jobs` сохраняет идентификатор попытки, снимок входа, состояния,
  время создания/начала/завершения и `session_id` подтверждённого ответа.
  Worker не возобновляет принятую попытку автоматически; кнопка повтора
  создаёт новый ID только для выбранного слота.
- Только при **ручном повторе**: если ответ автора уже подтверждён, но локальная проверка
  структуры, ресурсов или геометрии отвергла исходник, тому же автору может быть
  передана диагностика для одного исправляющего хода в этой же сессии. Новая
  сессия или пакет не создаются. При сетевой ошибке, таймауте или ошибке
  публикации это правило не срабатывает. В журнале попытки видны числа
  отправленных и подтверждённых ходов.
