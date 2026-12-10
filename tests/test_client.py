import asyncio

import httpx
import pytest
from pydantic import ValidationError

from metagraph_sdk import (
    CircuitOpen,
    Client,
    ContractError,
    NotFound,
    Scope,
    TypedLiteral,
    Unavailable,
)
from metagraph_sdk.models import CreateElement, MemoryPut
from metagraph_sdk.query import parse_query

HEALTH = {"status": "Healthy", "headRevision": 0, "engine": "mock"}


def test_text_to_structured():
    q = parse_query('for $t in /Task where $t/status = "В работе" return $t/title')
    assert q.filters[0].value == "В работе" and q.select_fields == ["title"]
    assert q.wire()["elementType"] == "Task"
    assert parse_query("for $x in /Task return $x").filters == []


@pytest.mark.parametrize(
    "text", ["drop table", "for $t in /Task return $j", "for $x in /Task return $x; delete"]
)
def test_unsupported_syntax(text):
    with pytest.raises(ValueError):
        parse_query(text)


def test_validate_dto():
    with pytest.raises(ValidationError):
        Scope(agent_id=" ", user_id="u")
    with pytest.raises(ValidationError):
        TypedLiteral(data_type="int64", value=2**63)
    with pytest.raises(ValidationError):
        TypedLiteral(data_type="bool", value=1)
    with pytest.raises(ValidationError):
        MemoryPut(
            scope={"agentId": "a", "userId": "u"}, author="a", source="test", key="k", content=" "
        )


async def test_escaped_gep_and_404():
    def handler(request):
        assert b"/api/v1/elements/Atom%23101?" in request.url.raw_path
        return httpx.Response(404)

    async with Client(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(NotFound):
            await c.get("Atom#101")
        with pytest.raises(ValueError):
            await c.get("../../abc")
        with pytest.raises(ValueError):
            await c.subgraph(1, max_depth=11)


async def test_transient_read_retries(respx_mock):
    route = respx_mock.get("http://unit/health").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=HEALTH)]
    )
    async with Client("http://unit") as c:
        assert (await c.health()).status == "Healthy"
        assert route.call_count == 2


async def test_no_retry_write(respx_mock):
    route = respx_mock.post("http://unit/api/v1/elements").mock(
        side_effect=httpx.ReadTimeout("late")
    )
    async with Client("http://unit") as c:
        with pytest.raises(Unavailable):
            await c.create(CreateElement(type="Task"))
        assert route.call_count == 1


async def test_circuit_recovery(respx_mock):
    route = respx_mock.get("http://unit/health").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=HEALTH)]
    )
    async with Client("http://unit", attempts=1, threshold=1, cooldown=0.06) as c:
        with pytest.raises(Unavailable):
            await c.health()
        with pytest.raises(CircuitOpen):
            await c.health()
        assert route.call_count == 1
        await asyncio.sleep(0.08)
        assert (await c.health()).head_revision == 0


async def test_bad_response(respx_mock):
    respx_mock.get("http://unit/health").respond(200, json={"status": 42})
    async with Client("http://unit") as c:
        with pytest.raises(ContractError):
            await c.health()


async def test_post_query_safe(respx_mock):
    route = respx_mock.post("http://unit/api/v1/query/structured").mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json={"rows": []})]
    )
    async with Client("http://unit") as c:
        assert not (await c.query("for $x in /Task return $x")).rows
        assert route.call_count == 2
