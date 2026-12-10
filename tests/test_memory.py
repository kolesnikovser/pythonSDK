import pytest

from metagraph_sdk import Conflict, ContractError, Memory, Scope, TypedLiteral
from metagraph_sdk.langgraph import MetagraphStore, as_scope, namespace
from metagraph_sdk.models import MemoryItem


async def test_crud_history(memory):
    item = await memory.put(
        "k",
        "формат таблица",
        tags=["q4"],
        source="chat",
        metadata={"messageId": "msg-42", "confidence": 0.9},
        author="anna",
        facts={"n": TypedLiteral(data_type="int64", value=1)},
    )
    assert item.created_at_utc.tzinfo and item.author == "anna"
    new = await memory.update("k", "формат список")
    assert new.metadata == {"messageId": "msg-42", "confidence": 0.9}
    assert (
        item.id == new.id
        and new.revision > item.revision
        and new.structured_fact == item.structured_fact
    )
    assert (await memory.get("k")).content == "формат список"
    assert await memory.delete("k")
    assert await memory.get("k") is None and not await memory.search("формат")
    assert not await memory.delete("k")
    history = await memory.history("k")
    assert len(history.events) == 3
    assert history.events[0].payload["item"]["content"] == "формат таблица"
    assert history.events[-1].payload["item"]["deleted"]
    assert (await memory.put("k", "снова")).id == item.id


@pytest.mark.parametrize("field", ["agent_id", "user_id", "session_id", "task_id"])
async def test_exact_namespace(client, memory, field):
    await memory.put("pref", "таблица")
    other = Memory(client, memory.scope.model_copy(update={field: "different"}))
    assert not await other.search("") and await other.get("pref") is None
    assert not (await other.history("pref")).events
    assert not await other.delete("pref")


async def test_missing_dimensions_are_not_wildcards(client, memory):
    await memory.put("k", "закрытая сессия")
    general = Memory(client, Scope(agent_id="alpha", user_id="anna"))
    assert not await general.search()
    with pytest.raises(KeyError):
        await general.update("k", "x")


async def test_stale_update(memory):
    first = await memory.put("k", "первый")
    await memory.update("k", "второй")
    with pytest.raises(Conflict):
        await memory.update("k", "третий", expected_revision=first.revision)
    assert (await memory.get("k")).content == "второй"


async def test_rank_and_filter(memory):
    await memory.put("a", "Отчёт формат", tags=["q4", "finance"])
    await memory.put("b", "Формат", tags=["q4"])
    await memory.put("c", "Срок")
    assert [x.key for x in await memory.search("ФОРМАТ отчёт")] == ["a", "b"]
    assert [x.key for x in await memory.search(tags=["finance"])] == ["a"]
    assert (await memory.search("формат отчёт", limit=1))[0].score == 1


async def test_mismatched_server_response(memory, monkeypatch):
    other = await memory.put("k", "secret")

    async def faulty(data) -> list[MemoryItem]:
        return [other.model_copy(update={"scope": Scope(agent_id="x", user_id="y")})]

    monkeypatch.setattr(memory.client, "memory_search", faulty)
    with pytest.raises(ContractError):
        await memory.search()


async def test_langgraph_store(client, memory):
    store = MetagraphStore(lambda scope: Memory(client, scope))
    ns = namespace(memory.scope)
    value = {"content": "Отчёт Анны", "nested": {"a": [1, False, None]}}
    await store.aput(ns, "x", value)
    assert (await store.aget(ns, "x")).value == value
    assert (await store.asearch(ns, query="анны"))[0].value == value
    await store.adelete(ns, "x")
    assert await store.aget(ns, "x") is None
    with pytest.raises(ValueError):
        await store.asearch(("alpha",))
    with pytest.raises(NotImplementedError):
        await store.alist_namespaces()


def test_reserved_dimensions():
    assert as_scope(("reporter", "anna", "_", "_")) == Scope(agent_id="reporter", user_id="anna")
    with pytest.raises(ValueError):
        namespace(Scope(agent_id="a", user_id="u", task_id="_"))
