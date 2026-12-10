"""Async facade. Only idempotent reads are retried."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from time import monotonic
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import TypeAdapter, ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from . import models as m
from .errors import APIError, CircuitOpen, Conflict, ContractError, NotFound, Unavailable
from .query import parse_query

log = logging.getLogger(__name__)
API = "/api/v1"
TRANSIENT = {408, 429, 500, 502, 503, 504}


def _id(value: m.GepId) -> str:
    return quote(str(TypeAdapter(m.GepId).validate_python(value)), safe="")


class Client:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:5080",
        *,
        token: str | None = None,
        timeout: float = 5,
        attempts: int = 3,
        threshold: int = 4,
        cooldown: float = 10,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if min(timeout, attempts, threshold, cooldown) <= 0:
            raise ValueError("Reliability parameters must be positive")
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            timeout=timeout,
            headers={"Authorization": f"Bearer {token}"} if token else {},
            transport=transport,
            trust_env=False,
        )
        self.attempts, self.threshold, self.cooldown = attempts, threshold, cooldown
        self._failures, self._until, self._probe = 0, 0.0, False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _call[T](
        self,
        model: type[T],
        method: str,
        path: str,
        *,
        body: m.DTO | None = None,
        read: bool = False,
        **params: Any,
    ) -> T:
        if self._until > monotonic() or self._probe:
            raise CircuitOpen("Storage circuit is open")
        probing = bool(self._until)
        if probing:
            self._probe = True
        try:
            count = self.attempts if (method == "GET" or read) and not probing else 1
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(count),
                wait=wait_random_exponential(multiplier=0.08, max=1),
                retry=retry_if_exception_type(Unavailable),
                reraise=True,
            ):
                with attempt:
                    try:
                        response = await self.http.request(
                            method,
                            path.lstrip("/"),
                            params={k: v for k, v in params.items() if v is not None},
                            json=body.wire() if body is not None else None,
                        )
                    except httpx.TransportError as exc:
                        log.warning("transport error %s %s", method, path)
                        raise Unavailable(f"{method} {path}: {type(exc).__name__}") from exc
                    code = response.status_code
                    log.info(
                        "%s %s status=%d attempt=%d",
                        method,
                        path,
                        code,
                        attempt.retry_state.attempt_number,
                    )
                    if code in TRANSIENT:
                        raise Unavailable(f"{method} {path}: HTTP {code}")
                    self._failures, self._until = 0, 0.0
                    if not response.is_success:
                        raise {404: NotFound, 409: Conflict}.get(code, APIError)(code, method, path)
                    try:
                        return TypeAdapter(model).validate_json(response.content)
                    except ValidationError as exc:
                        raise ContractError(f"Invalid response for {method} {path}") from exc
        except Unavailable:
            self._failures += 1
            if self._failures >= self.threshold:
                self._until = monotonic() + self.cooldown
            raise
        finally:
            if probing:
                self._probe = False
        raise RuntimeError("Retry loop terminated unexpectedly")

    async def health(self) -> m.Health:
        return await self._call(m.Health, "GET", "/health")

    async def head(self) -> m.RevisionInfo:
        return await self._call(m.RevisionInfo, "GET", API + "/revisions/head")

    async def create(self, data: m.CreateElement) -> m.Mutation:
        return await self._call(m.Mutation, "POST", API + "/elements", body=data)

    async def get(
        self,
        element_id: m.GepId,
        *,
        revision: int | None = None,
        include_children: bool = True,
        include_links: bool = False,
    ) -> m.Element:
        return await self._call(
            m.Element,
            "GET",
            f"{API}/elements/{_id(element_id)}",
            revision=revision,
            includeChildren=include_children,
            includeLinks=include_links,
        )

    async def update(self, element_id: m.GepId, patch: m.UpdateElement) -> m.Mutation:
        return await self._call(
            m.Mutation, "PATCH", f"{API}/elements/{_id(element_id)}", body=patch
        )

    async def delete(self, element_id: m.GepId, *, author: str = "python-sdk") -> m.Mutation:
        """Logical deletion convention. Old snapshots are preserved."""
        return await self.update(
            element_id,
            m.UpdateElement(
                set_attributes={"_deleted": m.TypedLiteral(data_type="bool", value=True)},
                author=author,
            ),
        )

    async def subgraph(
        self,
        element_id: m.GepId,
        *,
        max_depth: int = 2,
        revision: int | None = None,
        follow_containment: bool = True,
        follow_edges: bool = True,
    ) -> m.Subgraph:
        if not 1 <= max_depth <= 10:
            raise ValueError("max_depth must be in 1..10")
        return await self._call(
            m.Subgraph,
            "GET",
            f"{API}/elements/{_id(element_id)}/subgraph",
            maxDepth=max_depth,
            revision=revision,
            followContainment=follow_containment,
            followEdges=follow_edges,
        )

    async def link(self, data: m.LinkInput) -> m.Mutation:
        return await self._call(m.Mutation, "POST", API + "/links", body=data)

    async def query(self, request: str | m.Query) -> m.QueryResult:
        body = parse_query(request) if isinstance(request, str) else request
        return await self._call(
            m.QueryResult, "POST", API + "/query/structured", body=body, read=True
        )

    async def intern(self, data: m.KeyInput) -> m.Key:
        return await self._call(m.Key, "POST", API + "/multidimensional/keys/intern", body=data)

    async def slice(self, pairs: list[m.Pair]) -> m.SliceResult:
        return await self._call(
            m.SliceResult,
            "POST",
            API + "/multidimensional/slice",
            body=m.Slice(must_contain_pairs=pairs),
            read=True,
        )

    async def history(
        self, element_id: m.GepId, *, start: int | None = None, end: int | None = None
    ) -> m.History:
        return await self._call(
            m.History,
            "GET",
            f"{API}/history/elements/{_id(element_id)}",
            fromRevision=start,
            toRevision=end,
        )

    async def memory_put(self, data: m.MemoryPut) -> m.MemoryItem:
        return await self._call(m.MemoryItem, "POST", API + "/memory/items", body=data)

    async def memory_search(self, data: m.MemorySearch) -> list[m.MemoryItem]:
        return await self._call(
            list[m.MemoryItem], "POST", API + "/memory/search", body=data, read=True
        )

    async def propose(self, data: m.ProposalInput) -> m.Proposal:
        return await self._call(m.Proposal, "POST", API + "/proposals", body=data)

    async def decide(
        self, proposal_id: str, approve: bool, *, author: str = "reviewer"
    ) -> m.Proposal:
        if proposal_id in ("", ".", ".."):
            raise ValueError("Invalid proposal ID")
        return await self._call(
            m.Proposal,
            "POST",
            f"{API}/proposals/{quote(proposal_id, safe='')}/decision",
            body=m.Decision(approve=approve, author=author),
        )

    async def batch_get(
        self, ids: Sequence[m.GepId], *, concurrency: int = 8, revision: int | None = None
    ) -> list[m.Element]:
        """Pin the entire batch to one revision. Results keep input order."""
        if concurrency < 1:
            raise ValueError("concurrency must be positive")
        if not ids:
            return []
        if revision is None:
            revision = (await self.head()).revision
        guard = asyncio.Semaphore(concurrency)

        async def fetch(i: m.GepId):
            async with guard:
                return await self.get(i, revision=revision)

        return list(await asyncio.gather(*(fetch(i) for i in ids)))

    async def events(self, since_revision: int, event_types: Sequence[str] = ()) -> list[m.Event]:
        return await self._call(
            list[m.Event],
            "GET",
            API + "/events/stream",
            sinceRevision=since_revision,
            eventTypes=list(event_types) or None,
        )

    async def subscribe(
        self, since_revision: int, *, event_types: Sequence[str] = (), interval: float = 1
    ) -> AsyncIterator[m.Event]:
        """Poll complete event batches with an exclusive revision cursor."""
        if interval <= 0:
            raise ValueError("interval must be positive")
        while True:
            batch = await self.events(since_revision, event_types)
            cursor = since_revision
            for event in sorted(batch, key=lambda e: e.revision):
                if event.revision > since_revision:
                    cursor = max(cursor, event.revision)
                    yield event
            since_revision = cursor
            await asyncio.sleep(interval)
