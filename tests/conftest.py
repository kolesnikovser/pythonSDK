import httpx
import pytest

from demo.server import create_app
from metagraph_sdk import Client, Memory, Scope


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "test.db")


@pytest.fixture
async def client(app):
    async with Client("http://test", transport=httpx.ASGITransport(app=app)) as c:
        yield c


@pytest.fixture
def memory(client):
    return Memory(client, Scope(agent_id="alpha", user_id="anna", session_id="s1", task_id="t1"))
