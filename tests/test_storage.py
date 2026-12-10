import pytest

from metagraph_sdk import Conflict, NotFound, TypedLiteral
from metagraph_sdk.models import (
    CreateElement,
    KeyInput,
    LinkInput,
    Operation,
    Pair,
    ProposalInput,
    UpdateElement,
)


def string(value):
    return TypedLiteral(data_type="string", value=value)


async def task(c, title="Тест"):
    return await c.create(
        CreateElement(type="Task", attributes={"title": string(title), "status": string("Active")})
    )


def update(value="Done"):
    return UpdateElement(set_attributes={"status": string(value)})


async def test_snapshot_and_batch(client):
    a = await task(client, "A")
    b = await task(client, "B")
    await client.update(a.id, update())
    assert (await client.get(a.id, revision=a.revision)).attributes["status"].value == "Active"
    assert (await client.get(a.id)).attributes["status"].value == "Done"
    assert [x.id for x in await client.batch_get([b.id, a.id])] == [b.id, a.id]
    assert len((await client.history(a.id, start=b.revision)).events) == 1
    assert (
        await client.query('for $t in /Task where $t/status = "Active" return $t/title')
    ).rows == [{"title": "B"}]
    await client.delete(b.id)
    assert len((await client.query("for $t in /Task return $t")).rows) == 1
    assert (await client.get(b.id)).attributes["_deleted"].value


async def test_link_and_subgraph(client):
    a = await task(client)
    b = await task(client)
    parent = await client.create(CreateElement(type="Project", children=[a.id]))
    link = LinkInput(from_id=a.id, to_id=b.id, kind="Related")
    created = await client.link(link)
    assert len((await client.get(a.id, include_links=True)).links) == 1
    assert len((await client.subgraph(parent.id, max_depth=1)).elements) == 2
    assert len((await client.subgraph(parent.id)).elements) == 3
    await client.link(link.model_copy(update={"active": False}))
    assert len((await client.subgraph(parent.id)).elements) == 2
    assert len((await client.subgraph(parent.id, revision=created.revision)).elements) == 3


async def test_canonical_key(client):
    a = await task(client)
    pairs = [Pair(axis="Project", value=string("Q4")), Pair(axis="Status", value=string("Active"))]
    key = await client.intern(KeyInput(pairs=pairs, element_id=a.id))
    same = await client.intern(KeyInput(pairs=pairs[::-1]))
    assert same == key and (await client.slice(pairs)).keys == [key]


async def propose(client, ids):
    return await client.propose(
        ProposalInput(
            agent_id="a",
            base_revision=(await client.head()).revision,
            reason="review",
            operations=[Operation(id=i, patch=update()) for i in ids],
        )
    )


async def test_approval_and_events(client):
    a, b = await task(client), await task(client)
    p = await propose(client, [a.id, b.id])
    assert p.status == "Pending" and (await client.get(a.id)).attributes["status"].value == "Active"
    assert (await client.decide(p.proposal_id, True)).status == "Approved"
    assert (await client.get(a.id)).revision == (await client.get(b.id)).revision
    events = await client.events(b.revision, ["ElementUpdated"])
    assert len(events) == 2 and events[0].revision == events[1].revision
    stream = client.subscribe(b.revision, event_types=["ElementUpdated"])
    assert (await anext(stream)).subject_id == a.id
    assert (await anext(stream)).subject_id == b.id
    await stream.aclose()


async def test_stale_proposal(client):
    a = await task(client)
    p = await propose(client, [a.id])
    await client.update(a.id, update("Hold"))
    with pytest.raises(Conflict):
        await client.decide(p.proposal_id, True)
    assert (await client.get(a.id)).attributes["status"].value == "Hold"
    assert (await client.decide(p.proposal_id, False)).status == "Rejected"


async def test_atomic_rollback(client):
    a = await task(client)
    p = await propose(client, [a.id, "Atom#99999"])
    with pytest.raises(NotFound):
        await client.decide(p.proposal_id, True)
    assert (await client.head()).revision == a.revision
    assert (await client.get(a.id)).attributes["status"].value == "Active"
    assert len((await client.history(a.id)).events) == 1


def test_openapi(app):
    from openapi_spec_validator import validate

    doc = app.openapi()
    validate(doc)
    expected = {
        "GET /health",
        "GET /api/v1/revisions/head",
        "POST /api/v1/elements",
        "GET /api/v1/elements/{id}",
        "PATCH /api/v1/elements/{id}",
        "GET /api/v1/elements/{id}/subgraph",
        "POST /api/v1/links",
        "POST /api/v1/multidimensional/keys/intern",
        "POST /api/v1/multidimensional/slice",
        "POST /api/v1/query/structured",
        "GET /api/v1/history/elements/{id}",
        "POST /api/v1/memory/items",
        "POST /api/v1/memory/search",
        "POST /api/v1/proposals",
        "POST /api/v1/proposals/{proposalId}/decision",
        "GET /api/v1/events/stream",
    }
    assert {
        f"{method.upper()} {path}" for path, methods in doc["paths"].items() for method in methods
    } == expected
