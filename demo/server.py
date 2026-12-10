"""HTTP stand-in for the 16 operations on 15 paths in the PDF specification."""

import argparse
import json
import logging
import re
from collections import deque
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query

from metagraph_sdk import models as m

from .database import dump, now, prepare, transaction

V = "/api/v1"
log = logging.getLogger("metagraph.demo")
Rev = Annotated[int, Query(ge=0, le=2**64 - 1)]


def create_app(path: Path) -> FastAPI:
    prepare(path)
    app = FastAPI(
        title="Metagraph · локальный профиль для тестирования SDK",
        version="0.1.0",
        description="Тестовый контракт по PDF API v1.0.0. Допущения перечислены в docs/contract.md. "
        "Не является официальной спецификацией центрального хранилища.",
    )

    @app.middleware("http")
    async def audit(request, call_next):
        result = await call_next(request)
        log.info("%s %s %s", request.method, request.url.path, result.status_code)
        return result

    @app.get("/health", tags=["System"])
    def health() -> m.Health:
        with transaction(path) as s:
            return m.Health(status="Healthy", head_revision=s.head, engine="SQLite test double")

    @app.get(V + "/revisions/head", tags=["System"])
    def head() -> m.RevisionInfo:
        with transaction(path) as s:
            row = s.db.execute(
                "SELECT stamp,author,comment FROM revisions WHERE rev=?", (s.head,)
            ).fetchone()
            stamp, author, comment = row or ("1970-01-01T00:00:00Z", "system", "empty")
            return m.RevisionInfo(
                revision=s.head, committed_at_utc=stamp, author=author, comment=comment
            )

    @app.post(V + "/elements", status_code=201, tags=["Elements"])
    def create(body: m.CreateElement) -> m.Mutation:
        with transaction(path, True) as s:
            for child in body.children:
                s.element(child)
            key = s.identity(str(uuid4()))
            rev = s.revision(body.author, body.comment)
            item = m.Element(id=key, kind="Atom", revision=rev, **body.wire())
            s.save("element", key, item.wire())
            s.emit(key, "ElementCreated", {"type": body.type})
            return m.Mutation(id=key, revision=rev)

    @app.get(V + "/elements/{id}", tags=["Elements"])
    def read(
        id: str,
        revision: Rev | None = None,
        includeChildren: bool = True,
        includeLinks: bool = False,
    ) -> m.Element:
        with transaction(path) as s:
            return m.Element.model_validate(s.element(id, revision, includeChildren, includeLinks))

    @app.patch(V + "/elements/{id}", tags=["Elements"])
    def patch(id: str, body: m.UpdateElement) -> m.Mutation:
        with transaction(path, True) as s:
            s.revision(body.author, body.comment)
            return s.patch(id, body)

    @app.post(V + "/links", tags=["Links"])
    def link(body: m.LinkInput) -> m.Mutation:
        with transaction(path, True) as s:
            s.element(body.from_id)
            s.element(body.to_id)
            identity = dump(body.model_dump(exclude={"active"}))
            rev = s.revision("sdk", "link")
            s.save("link", identity, m.Link(**body.wire(), revision=rev).wire())
            s.emit(body.from_id, "LinkChanged", body.wire())
            return m.Mutation(id=body.from_id, revision=rev)

    @app.get(V + "/elements/{id}/subgraph", tags=["Elements"])
    def subgraph(
        id: str,
        revision: Rev | None = None,
        maxDepth: int = Query(2, ge=1, le=10),
        followContainment: bool = True,
        followEdges: bool = True,
    ) -> m.Subgraph:
        with transaction(path) as s:
            rev = s.head if revision is None else revision
            queue = deque([(id, 0)])
            nodes = {}
            links = [x for x in s.latest("link", rev) if x["active"]] if followEdges else []
            while queue:
                key, depth = queue.popleft()
                if key in nodes:
                    continue
                obj = nodes[key] = s.element(key, rev)
                if depth >= maxDepth:
                    continue
                if followContainment:
                    queue.extend((x, depth + 1) for x in obj["children"])
                for edge in links:
                    a, b = edge["fromId"], edge["toId"]
                    if key in (a, b):
                        queue.append((b if key == a else a, depth + 1))
            return m.Subgraph(
                root_id=id,
                revision=rev,
                elements=list(nodes.values()),
                links=[x for x in links if x["fromId"] in nodes and x["toId"] in nodes],
            )

    @app.post(V + "/query/structured", tags=["Queries"])
    def structured(body: m.Query) -> m.QueryResult:
        if (
            body.traversals
            or body.group_by_fields
            or body.aggregates
            or body.order_by
            or any(f.operator != "eq" for f in body.filters)
        ):
            raise HTTPException(422, "Test server supports equality and projection only")
        with transaction(path) as s:
            rows = []
            for item in s.latest("element", body.revision):
                if body.element_type and item["type"] != body.element_type:
                    continue
                row = {k: v["value"] for k, v in item["attributes"].items()}
                row.update(id=item["id"], type=item["type"], revision=item["revision"])
                if row.get("_deleted") or any(
                    f.field not in row or row[f.field] != f.value for f in body.filters
                ):
                    continue
                rows.append(
                    {k: row.get(k) for k in body.select_fields} if body.select_fields else row
                )
            return m.QueryResult(
                rows=rows[body.skip : body.skip + body.take],
                revision=s.head if body.revision is None else body.revision,
            )

    @app.post(V + "/multidimensional/keys/intern", tags=["Keys"])
    def intern(body: m.KeyInput) -> m.Key:
        pairs = sorted({dump(p.wire()) for p in body.pairs})
        if len({p.axis for p in body.pairs}) != len(pairs):
            raise HTTPException(422, "Conflicting coordinates")
        with transaction(path, True) as s:
            if body.element_id is not None:
                s.element(body.element_id)
            key = s.identity("key:" + dump(pairs), "Key")
            old = s.snapshot("key", key, required=False)
            values = old["elementIds"] if old else []
            add = body.element_id is not None and body.element_id not in values
            if add:
                values.append(body.element_id)
            result = m.Key(key_id=key, element_ids=values)
            if not old or add:
                s.revision("sdk", "intern")
                s.save("key", key, dict(result.wire(), pairs=pairs))
                s.emit(key, "ElementUpdated" if old else "ElementCreated", {"kind": "Key"})
            return result

    @app.post(V + "/multidimensional/slice", tags=["Keys"])
    def slice_keys(body: m.Slice) -> m.SliceResult:
        wanted = {dump(p.wire()) for p in body.must_contain_pairs}
        with transaction(path) as s:
            return m.SliceResult(keys=[k for k in s.latest("key") if wanted.issubset(k["pairs"])])

    @app.get(V + "/history/elements/{id}", tags=["History"])
    def history(id: str, fromRevision: Rev = 0, toRevision: Rev | None = None) -> m.History:
        with transaction(path) as s:
            return m.History(events=s.events(fromRevision, toRevision, id))

    @app.post(
        V + "/memory/items", tags=["Memory"], responses={409: {"description": "Stale revision"}}
    )
    def put(body: m.MemoryPut) -> m.MemoryItem:
        with transaction(path, True) as s:
            key = s.identity("memory:" + dump([body.scope.wire(), body.key]))
            old = s.snapshot("memory", key, required=False)
            if (
                body.expected_revision is not None
                and (old or {}).get("revision", 0) != body.expected_revision
            ):
                raise HTTPException(409, "Memory changed")
            stamp = now()
            rev = s.revision(body.author, body.source)
            item = m.MemoryItem(
                **body.model_dump(exclude={"expected_revision", "deleted"}),
                id=key,
                revision=rev,
                created_at_utc=old["createdAtUtc"] if old else stamp,
                updated_at_utc=stamp,
                deleted=bool(body.deleted),
            )
            s.save("memory", key, item.wire())
            s.emit(key, "ElementUpdated" if old else "ElementCreated", {"item": item.wire()})
            return item

    @app.post(V + "/memory/search", tags=["Memory"])
    def search(body: m.MemorySearch) -> list[m.MemoryItem]:
        terms = set(re.findall(r"\w+", (body.query or "").casefold()))
        hits = []
        with transaction(path) as s:
            for obj in s.latest("memory"):
                if obj["scope"] != body.scope.wire() or (
                    obj["deleted"] and not body.include_deleted
                ):
                    continue
                if body.key and body.key != obj["key"] or not set(body.tags).issubset(obj["tags"]):
                    continue
                fields = " ".join([obj["key"], obj["content"], *obj["tags"]]).casefold()
                words = set(re.findall(r"\w+", fields))
                score = len(terms & words) / len(terms) if terms else 1.0
                if score:
                    hits.append(m.MemoryItem(**obj, score=score))
        return sorted(hits, key=lambda x: (x.score, x.revision), reverse=True)[: body.limit]

    @app.post(V + "/proposals", status_code=201, tags=["Proposals"])
    def propose(body: m.ProposalInput) -> m.Proposal:
        with transaction(path, True) as s:
            proposal = m.Proposal(**body.wire(), proposal_id=str(uuid4()), status="Pending")
            s.db.execute(
                "INSERT INTO proposals VALUES(?,?)", (proposal.proposal_id, dump(proposal.wire()))
            )
            s.emit(proposal.proposal_id, "ProposalCreated", {"agentId": body.agent_id})
            return proposal

    @app.post(
        V + "/proposals/{proposalId}/decision",
        tags=["Proposals"],
        responses={409: {"description": "Stale revision or decision already taken"}},
    )
    def decision(proposalId: str, body: m.Decision) -> m.Proposal:
        with transaction(path, True) as s:
            row = s.db.execute("SELECT body FROM proposals WHERE id=?", (proposalId,)).fetchone()
            if not row:
                raise HTTPException(404, "Unknown proposal")
            proposal = m.Proposal.model_validate(json.loads(row[0]))
            if proposal.status != "Pending" or body.approve and proposal.base_revision != s.head:
                raise HTTPException(409, "Stale revision or decision already taken")
            if body.approve:
                proposal.revision = s.revision(body.author, proposal.reason)
                for op in proposal.operations:
                    s.patch(op.id, op.patch)
                proposal.status = "Approved"
                s.emit(proposalId, "ProposalCommitted", {"author": body.author})
            else:
                proposal.status = "Rejected"
            s.db.execute(
                "UPDATE proposals SET body=? WHERE id=?", (dump(proposal.wire()), proposalId)
            )
            return proposal

    @app.get(V + "/events/stream", tags=["Events"])
    def events(
        sinceRevision: Rev, eventTypes: Annotated[list[str] | None, Query()] = None
    ) -> list[m.Event]:
        with transaction(path) as s:
            return [
                m.Event.model_validate(e)
                for e in s.events(sinceRevision + 1)
                if not eventTypes or e["eventType"] in eventTypes
            ]

    return app


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=Path(".data/storage.db"))
    parser.add_argument("--port", type=int, default=5080)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(create_app(args.db), host=args.host, port=args.port, access_log=False)
