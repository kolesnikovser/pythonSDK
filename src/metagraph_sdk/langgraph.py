"""Native, asynchronous LangGraph BaseStore for exact four-part namespaces."""

import json
from collections.abc import Callable, Iterable

from langgraph.store.base import BaseStore, GetOp, Item, Op, PutOp, Result, SearchItem, SearchOp

from .memory import Repository
from .models import MemoryItem, Scope, TypedLiteral


def namespace(scope: Scope) -> tuple[str, ...]:
    def part(value: str | None) -> str:
        if value == "_" or (value and "." in value):
            raise ValueError("Use identifiers without periods and reserve '_' for an absent field")
        return value or "_"

    return (part(scope.agent_id), part(scope.user_id), part(scope.session_id), part(scope.task_id))


def as_scope(ns: tuple[str, ...]) -> Scope:
    if len(ns) != 4 or "_" in ns[:2] or any("." in x or not x or x != x.strip() for x in ns):
        raise ValueError("Require (agent, user, session or '_', task or '_') exactly")
    return Scope(
        agent_id=ns[0],
        user_id=ns[1],
        session_id=None if ns[2] == "_" else ns[2],
        task_id=None if ns[3] == "_" else ns[3],
    )


def unpack(item: MemoryItem) -> dict:
    raw = item.structured_fact.get("langgraph_json")
    if raw and isinstance(raw.value, str):
        value = json.loads(raw.value)
        if isinstance(value, dict):
            return value
    return {"content": item.content}


def fields(item: MemoryItem) -> dict:
    return {
        "key": item.key,
        "namespace": namespace(item.scope),
        "value": unpack(item),
        "created_at": item.created_at_utc,
        "updated_at": item.updated_at_utc,
    }


class MetagraphStore(BaseStore):
    """Use compile(store=...) and await graph.ainvoke(...)."""

    def __init__(self, repository: Callable[[Scope], Repository]):
        self.repository = repository

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        raise NotImplementedError("Use async methods and graph.ainvoke")

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        result: list[Result] = []
        for op in ops:
            if isinstance(op, SearchOp):
                repo = self.repository(as_scope(op.namespace_prefix))
                if op.filter:
                    raise NotImplementedError("Value filters are not in the storage profile")
                if op.limit < 0 or op.offset < 0 or op.limit + op.offset > 1000:
                    raise ValueError("Search window must be within 0..1000")
                hits = await repo.search(op.query or "", limit=max(1, op.limit + op.offset))
                result.append(
                    [
                        SearchItem(**fields(i), score=i.score)
                        for i in hits[op.offset : op.offset + op.limit]
                    ]
                )
            elif isinstance(op, GetOp):
                hit = await self.repository(as_scope(op.namespace)).get(op.key)
                result.append(Item(**fields(hit)) if hit else None)
            elif isinstance(op, PutOp):
                if op.ttl is not None or op.index is not None:
                    raise NotImplementedError("TTL and custom indexing are unavailable")
                repo = self.repository(as_scope(op.namespace))
                if op.value is None:
                    await repo.delete(op.key)
                else:
                    value = dict(op.value)
                    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
                    await repo.put(
                        op.key,
                        str(value.get("content") or raw),
                        source="langgraph",
                        facts={"langgraph_json": TypedLiteral(data_type="string", value=raw)},
                    )
                result.append(None)
            else:
                raise NotImplementedError("Listing all namespaces is intentionally disabled")
        return result
