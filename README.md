# Metagraph Python SDK

Асинхронный клиент для метаграфового хранилища и долговременной памяти агентов. SDK позволяет читать элементы графа на заданной ревизии, выполнять запросы и сохранять пользовательские настройки между запусками приложения. Для LangGraph есть адаптер `BaseStore`.

**Python 3.12+** · [API и примеры](docs/developer.md) · [Совместимость с хранилищем](docs/contract.md) · [OpenAPI локального сервера](docs/openapi.json)

## Установка

Из корня исходников в активированном виртуальном окружении выполните одну из команд.

```bash
python -m pip install .                # клиент и память
python -m pip install ".[langgraph]"   # с адаптером LangGraph
python -m pip install -e ".[demo,test]" # окружение разработчика со стендом
```

Имя пакета для установки — `metagraph-agent-sdk`, для импорта — `metagraph_sdk`. В wheel входит только библиотека. Для работы нужен HTTP-сервер Metagraph или локальный стенд.

## Первая запись

С дополнением `demo` запустите сервер из корня исходников. Он хранит данные в SQLite и слушает только локальный интерфейс.

```bash
python -m demo.server --port 5080 --db .data/storage.db
```

В другом терминале с тем же окружением запустите пример дважды. Первый вызов сохранит настройку, второй прочитает её без повторной записи. Между вызовами можно перезапустить сервер с тем же файлом базы.

```python
import asyncio

from metagraph_sdk import Client, Memory, Scope


async def main():
    scope = Scope(agent_id="reporter", user_id="anna")
    async with Client("http://127.0.0.1:5080") as client:
        memory = Memory(client, scope)
        rule = await memory.get("report-format")
        if rule is None:
            rule = await memory.put(
                "report-format", "Формат отчёта Q4: список", source="dialogue"
            )
            print("Сохранено", rule.revision)
        else:
            print("Прочитано", rule.revision)
        print(rule.content)


asyncio.run(main())
```

Запись определяется ключом и точной областью `Scope`. Для общих предпочтений пользователя достаточно `agent_id` и `user_id`. Добавьте `session_id` или `task_id`, чтобы ограничить поиск. Пропущенные поля не работают как подстановочные знаки. Для обновления с проверкой версии передайте `expected_revision` в `memory.update()`. При конфликте сервер вернёт HTTP 409, а SDK вызовет исключение `Conflict`.

## Интеграция с LangGraph

Передайте адаптер при компиляции графа. В этом фрагменте `client` — открытый экземпляр `Client`, а `graph` — ваш `StateGraph`.

```python
from metagraph_sdk.langgraph import MetagraphStore, namespace

store = MetagraphStore(lambda scope: Memory(client, scope))
app = graph.compile(store=store)
ns = namespace(Scope(agent_id="reporter", user_id="anna"))
```

В асинхронных узлах используйте `await runtime.store.aput(ns, key, value)` и `await runtime.store.asearch(ns, query="формат отчёта")`. Адаптер поддерживает только точные пространства имён и асинхронные операции. Полный граф с записью, поиском и построением отчёта находится в [demo/agent.py](demo/agent.py).

| Интерфейс | Назначение |
| --- | --- |
| `Client` | Элементы, связи, подграфы, снимки, запросы, события и согласование изменений |
| `Memory` | Запись, поиск, чтение, обновление, логическое удаление и история в пределах одной области |
| `MetagraphStore` | Доступ к памяти через асинхронный интерфейс LangGraph `BaseStore` |

Клиент проверяет ответы с помощью Pydantic. При временных сбоях чтения он делает до трёх попыток. Записи автоматически не повторяются. Если соединение оборвалось во время записи, сначала перечитайте состояние.

## Локальный запуск

### Готовый архив Linux x86_64

Распакуйте архив в доступный для записи каталог на Linux с glibc. Внутри уже есть CPython 3.12, SDK и зависимости. Для консольного запуска не нужны интернет, Docker, ключи API или графическая среда.

```bash
tar -xzf metagraph-linux-x86_64.tar.gz
cd metagraph-linux-x86_64
./demo.sh --steps
```

Введите `1` для таблицы или `2` для списка и нажмите Enter. Ещё четыре нажатия Enter по очереди запустят построение отчёта Анны, запрос Бориса, смену формата и повторный отчёт. Каждый шаг выполняется в отдельном процессе Python. Сравните PID и ревизии записи. Для Бориса ожидается ноль совпадений.

### Из исходников

На Linux запустите `./demo.sh --steps`. Скрипт использует [uv](https://docs.astral.sh/uv/) и `uv.lock` или готовое окружение `.venv` с дополнением `demo`, если uv отсутствует. При первой установке зависимостей нужен интернет. На Windows доступен `DEMO.cmd`. В подготовленном окружении на любой платформе можно вызвать модуль напрямую.

```bash
python -m demo --steps         # пять запусков с паузами
python -m demo --format list   # автоматическая проверка записи, чтения и изоляции
python -m demo --gui           # окно Tk, требуется графическая среда
```

Каждый локальный сеанс создаёт каталог `.data/<id>/` с базой `storage.db`, журналом `operations.log`, протоколом `runs.jsonl` и последним отчётом `report.md`. Для повторного подключения к отдельно запущенному стенду используйте `python -m demo --url http://127.0.0.1:5080`. В этом режиме имена пользователей получают уникальный суффикс, база остаётся на сервере.

### Docker Compose

```bash
docker compose up --build --exit-code-from agent-demo
docker compose down
```

Compose запускает сервис `storage-test` и однократный сценарий `agent-demo`. База сохраняется в томе `memory-data`. У отдельно запущенного сервера доступны [проверка состояния](http://127.0.0.1:5080/health) и [Swagger UI](http://127.0.0.1:5080/docs).

## Сборка и проверки

Из корня исходников с Bash и uv на Linux с glibc выполните `./build-linux.sh`. Скрипт скачает CPython 3.12, проверит хеши зависимостей из `uv.lock` и создаст в `dist/` wheel библиотеки и архив `metagraph-linux-<архитектура>.tar.gz` для текущей машины. Для сборки одной библиотеки достаточно `uv build --wheel`.

```bash
uv sync --locked --python 3.12 --extra demo --extra test
uv run --no-sync python -m ruff check src demo tools tests
uv run --no-sync python -m pytest -q
uv run --no-sync python -m pytest -q tests/test_restart.py
```

## Подключение к платформе

Локальный FastAPI-сервер реализует [тестовый профиль API](docs/contract.md). Он ищет записи по словам, формирует выборки из синтетических данных и не проверяет токены. Отчёт собирает код агента без вызова LLM. Используйте стенд только локально. Разделение областей памяти не заменяет серверную авторизацию.

До подключения к центральному хранилищу сверьте модели и маршруты с его OpenAPI. Для проверки доступности без записи выполните из исходников `python -m tools.probe https://storage.example.org`, заменив адрес на свой. При необходимости передайте токен через переменную окружения `METAGRAPH_TOKEN`. Проверку записи и поиска проводите отдельно в выделенной тестовой области.
