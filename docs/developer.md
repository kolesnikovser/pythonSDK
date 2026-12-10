# Руководство разработчика

Библиотека использует httpx, Pydantic и tenacity. Контекстный менеджер закрывает HTTP-соединения. Создавайте один Client на жизненный цикл приложения и передавайте его в репозитории. Пример рассчитан на запущенный тестовый сервер из README.

```python
import asyncio
from metagraph_sdk import Client, Memory, Scope
from metagraph_sdk.models import CreateElement, TypedLiteral

async def main():
    async with Client("http://127.0.0.1:5080", timeout=5) as client:
        print(await client.health())
        scope = Scope(agent_id="reporter", user_id="anna")
        memory = Memory(client, scope)
        saved = await memory.put("report-format", "Формат отчёта Q4: список",
                                 author="anna", source="dialogue", tags=["Q4"],
                                 metadata={"messageId": "msg-42"})
        print(saved.revision, saved.metadata)
        print(await memory.search("формат отчёта", limit=3))
        current = await memory.update("report-format", "Формат отчёта Q4: таблица",
                                      expected_revision=saved.revision)
        print(current.revision, await memory.get("report-format"))
        await memory.delete("report-format")
        assert await memory.get("report-format") is None
        print((await memory.history("report-format")).events)

        task = await client.create(CreateElement(type="Task", attributes={
            "title": TypedLiteral(data_type="string", value="Проверить демо")
        }))
        print(await client.get(task.id, revision=task.revision))
        print(await client.query('for $t in /Task return $t/title'))

asyncio.run(main())
```

## Публичные операции

| Компонент | Методы | Поведение |
|---|---|---|
| Client | health, head | Здоровье сервера и текущая ревизия |
| Client | create, get, update, delete, link, subgraph | DTO элементов, детей и связей. Глубина от 1 до 10 |
| Client | query, batch_get, intern, slice | Текст или Query, согласованный снимок пакета чтения, составные ключи |
| Client | history, events, subscribe | Снимки и события, подписка через асинхронный опрос |
| Client | propose, decide | Согласование пакета правок, явное решение ответственного |
| Memory | put, get, search, update, delete, history | Upsert по паре scope и key, чтение и поиск в точной области |
| MetagraphStore | aput, aget, asearch, adelete, abatch | Асинхронный LangGraph BaseStore для четырёх координат |

`MemoryPort` описывает требуемые методы клиента. `Repository` описывает область и чтение, запись, поиск, удаление и историю для адаптера. Конкретный Memory дополнительно поддерживает update. Заменяйте реализацию через фабрику адаптера. Демо в `demo/agent.py` подключает её к настоящему StateGraph через `graph.compile(store=store)`.

```python
from metagraph_sdk.langgraph import MetagraphStore, namespace
store = MetagraphStore(lambda scope: Memory(client, scope))
ns = namespace(Scope(agent_id="reporter", user_id="anna"))
await store.aput(ns, "format", {"content": "отчёт списком", "format": "list"})
hits = await store.asearch(ns, query="отчёт")
```

Этот фрагмент запускается внутри async-функции с открытым client. Область имеет вид (агент, пользователь, сессия, задача). Пропущенной сессии и задаче соответствует символ `_`. Указывайте стабильные agent_id и user_id, чтобы пользоваться общими предпочтениями при новом запуске. Для данных отдельной задачи заполните task_id. Соседние и дочерние области не просматриваются. Для совместимости с LangGraph точки и отдельное значение `_` в идентификаторах адаптера запрещены. Поддерживаются только точные пространства имён, без TTL, индексов по полям, поиска по префиксу, произвольных фильтров значений и синхронного API. Операции abatch идут по порядку и не составляют общую транзакцию.

## Поиск и версии

В профиле доступны Working, Episodic и Semantic. Тип записи не определяет способ поиска. Для запроса стенд делит на слова текст, ключ и теги, приводит их к одному регистру и считает долю различных слов запроса, найденных в записи. Нулевое совпадение исключается. При равенстве выше идёт свежая ревизия. Пустой запрос выбирает последние записи. Теги применяются как фильтр «все перечисленные». Морфология и векторный поиск не заявлены.

Для элемента передайте `revision` в get или subgraph. Метод batch_get фиксирует ревизию и ограничивает число одновременных запросов. Подписка `async for event in client.subscribe(since_revision=rev)` выдаёт все события пакета, включая несколько на одной ревизии. При повторном подключении храните подтверждённый курсор после обработки полного пакета. Не рассчитывайте на доставку ровно один раз.

## Ошибки

Для безопасного чтения клиент делает до трёх попыток при сбоях транспорта и HTTP 408, 429, 500, 502, 503, 504. Задержка случайная с экспоненциальным ростом. Стандартный тайм-аут httpx равен 5 секундам на сетевую операцию. После четырёх неудачных вызовов CircuitOpen на 10 секунд блокирует обращения, затем пропускает пробный запрос. При неясном результате записи сначала перечитайте состояние. Ошибки 404 и 409 отображаются в NotFound и Conflict. Неожиданный формат успешного ответа приводит к ContractError. Пустой поиск возвращает список, get для отсутствующего факта возвращает None. Обновление отсутствующего факта вызывает KeyError.

SDK журналирует путь, HTTP-код и номер попытки. Для реальных данных настройте фильтрацию идентификаторов и запретите публичный доступ к истории и журналам. Клиент принимает token для Bearer. Тестовый сервер не проверяет токен. Он предназначен только для синтетических данных и локальной сети процесса.

## Сборка и проверка

```sh
uv build --wheel
python -m tools.export_openapi
python -m ruff check src demo tools tests
python -m pytest -q
python -m pytest tests/test_restart.py -q
```

Проверки выполняются в окружении с дополнениями demo и test. На машине сборки проверены Python 3.12.15, локальный FastAPI/SQLite, настоящий HTTP и отдельные процессы. Успех тестов не является метрикой производительности центрального сервиса.
