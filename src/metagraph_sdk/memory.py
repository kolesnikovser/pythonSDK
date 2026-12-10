"""A scoped repository. No implicit fallback to adjacent sessions or tasks."""

import json
from typing import Any, Protocol

from pydantic import JsonValue

from .errors import ContractError
from .models import (
    GepId,
    History,
    MemoryItem,
    MemoryKind,
    MemoryPut,
    MemorySearch,
    Scope,
    TypedLiteral,
)


class MemoryPort(Protocol):
    async def memory_put(self, data: MemoryPut) -> MemoryItem: ...
    async def memory_search(self, data: MemorySearch) -> list[MemoryItem]: ...
    async def history(self, element_id: GepId) -> History: ...


class Repository(Protocol):
    scope: Scope

    async def get(self, key: str) -> MemoryItem | None: ...
    async def put(self, key: str, content: str, **kwargs: Any) -> MemoryItem: ...
    async def search(
        self, query: str = "", *, limit: int = 10, tags: list[str] | None = None
    ) -> list[MemoryItem]: ...
    async def delete(self, key: str) -> bool: ...
    async def history(self, key: str) -> History: ...


class Memory:
    def __init__(self, client: MemoryPort, scope: Scope):
        self.client = client
        self.scope = scope

    def _check(self, item: MemoryItem, key: str | None = None) -> MemoryItem:
        if item.scope != self.scope or (key is not None and item.key != key):
            raise ContractError("Unexpected memory scope or key")
        return item

    async def put(
        self,
        key: str,
        content: str,
        *,
        kind: MemoryKind = "Semantic",
        source: str = "python",
        author: str | None = None,
        tags: list[str] | None = None,
        facts: dict[str, TypedLiteral] | None = None,
        metadata: dict[str, JsonValue] | None = None,
        expected_revision: int | None = None,
    ) -> MemoryItem:
        fields = dict(facts or {})
        if metadata is not None:
            fields["_sdk_metadata"] = TypedLiteral(
                data_type="string", value=json.dumps(metadata, ensure_ascii=False, allow_nan=False)
            )
        data = MemoryPut(
            scope=self.scope,
            key=key,
            content=content,
            source=source,
            author=author or self.scope.agent_id,
            memory_kind=kind,
            tags=tags or [],
            structured_fact=fields,
            expected_revision=expected_revision,
        )
        return self._check(await self.client.memory_put(data), data.key)

    async def _find(self, request: MemorySearch) -> list[MemoryItem]:
        result = await self.client.memory_search(request)
        return [
            self._check(i, request.key) for i in result if request.include_deleted or not i.deleted
        ][: request.limit]

    async def _by_key(self, key: str, include_deleted: bool = False) -> MemoryItem | None:
        hits = await self._find(
            MemorySearch(
                scope=self.scope, key=key, limit=1, include_deleted=include_deleted or None
            )
        )
        return hits[0] if hits else None

    async def get(self, key: str) -> MemoryItem | None:
        return await self._by_key(key)

    async def search(
        self, query: str = "", *, limit: int = 10, tags: list[str] | None = None
    ) -> list[MemoryItem]:
        return await self._find(
            MemorySearch(scope=self.scope, query=query, tags=tags or [], limit=limit)
        )

    async def update(
        self,
        key: str,
        content: str,
        *,
        source: str | None = None,
        author: str | None = None,
        tags: list[str] | None = None,
        facts: dict[str, TypedLiteral] | None = None,
        metadata: dict[str, JsonValue] | None = None,
        expected_revision: int | None = None,
    ) -> MemoryItem:
        old = await self.get(key)
        if not old:
            raise KeyError(key)
        return await self.put(
            key,
            content,
            kind=old.memory_kind,
            source=source or old.source,
            author=author or self.scope.agent_id,
            tags=old.tags if tags is None else tags,
            facts=old.structured_fact if facts is None else facts,
            metadata=old.metadata
            if metadata is None and "_sdk_metadata" in old.structured_fact
            else metadata,
            expected_revision=old.revision if expected_revision is None else expected_revision,
        )

    async def delete(self, key: str) -> bool:
        old = await self.get(key)
        if not old:
            return False
        item = await self.client.memory_put(
            MemoryPut(
                scope=self.scope,
                memory_kind=old.memory_kind,
                key=key,
                content="[deleted]",
                deleted=True,
                source="sdk.delete",
                author=self.scope.agent_id,
                expected_revision=old.revision,
            )
        )
        if not self._check(item, old.key).deleted:
            raise ContractError("Server did not acknowledge tombstone")
        return True

    async def history(self, key: str) -> History:
        item = await self._by_key(key, True)
        if not item:
            return History(events=[])
        result = await self.client.history(item.id)
        if any(e.subject_id != item.id for e in result.events):
            raise ContractError("History returned a different subject")
        return result
