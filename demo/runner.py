"""Orchestrate subprocesses only. No preference, history or task state is passed to a reader."""

import asyncio
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import uvicorn

from metagraph_sdk import Client, TypedLiteral
from metagraph_sdk.models import CreateElement

from .server import create_app

ROOT = Path(__file__).resolve().parents[1]


async def setup(url: str):
    async with Client(url) as client:
        health = await client.health()
        if health.engine != "SQLite test double":
            raise RuntimeError("Demo refuses to seed an unknown storage service")
        if not (
            await client.query('for $t in /Task where $t/project = "Запуск Q4" return $t')
        ).rows:
            tasks = json.loads(Path(__file__).with_name("tasks.json").read_text(encoding="utf8"))
            children = []
            for task in tasks:
                attrs = {
                    k: TypedLiteral(data_type="string", value=v)
                    for k, v in dict(task, project="Запуск Q4").items()
                }
                children.append(
                    (await client.create(CreateElement(type="Task", attributes=attrs))).id
                )
            await client.create(
                CreateElement(
                    type="Project",
                    children=children,
                    attributes={"title": TypedLiteral(data_type="string", value="Запуск Q4")},
                )
            )
        return (await client.health()).engine


class Stand:
    def __init__(self, folder: Path | None = None, url: str | None = None):
        self.folder = folder or ROOT / ".data" / uuid4().hex[:10]
        self.folder.mkdir(parents=True, exist_ok=True)
        self.url = url
        self.server = None
        self.thread = None
        self.sock = None
        self.session = uuid4().hex[:8] if url else ""
        self.user = "anna" + self.session
        self.other = "boris" + self.session

    def __enter__(self):
        try:
            if not self.url:
                self.sock = socket.socket()
                self.sock.bind(("127.0.0.1", 0))
                port = self.sock.getsockname()[1]
                self.url = f"http://127.0.0.1:{port}"
                config = uvicorn.Config(
                    create_app(self.folder / "storage.db"),
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    log_level="error",
                    log_config=None,
                )
                self.server = uvicorn.Server(config)
                self.thread = threading.Thread(
                    target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True
                )
                self.thread.start()
                stop = time.monotonic() + 12
                while not self.server.started:
                    if not self.thread.is_alive() or time.monotonic() > stop:
                        raise RuntimeError("Could not start test storage")
                    time.sleep(0.03)
            self.engine = asyncio.run(setup(self.url))
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=5)
        if self.sock:
            self.sock.close()

    def __exit__(self, *exc):
        self.close()

    def step(self, action: str, style: str | None = None) -> dict:
        if action not in {"save", "recall", "control"}:
            raise ValueError(action)
        user = self.other if action == "control" else self.user
        cmd = [
            sys.executable,
            "-m",
            "demo.agent",
            "save" if action == "save" else "recall",
            "--url",
            self.url,
            "--user",
            user,
        ]
        if action == "save":
            cmd += ["--format", style]
        env = dict(
            os.environ, PYTHONUTF8="1", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false"
        )
        done = subprocess.run(
            cmd, check=False, cwd=ROOT, env=env, capture_output=True, encoding="utf8", timeout=60
        )
        if done.returncode:
            raise RuntimeError(done.stderr[-1800:])
        data = json.loads(done.stdout)
        if action == "control" and (data.get("matches") or "report" in data):
            raise RuntimeError("Scope isolation failed")
        if "report" in data:
            (self.folder / "report.md").write_text(data["report"] + "\n", encoding="utf8")
        with (self.folder / "runs.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(data, ensure_ascii=False) + "\n")
        logging.getLogger(__name__).info(
            "agent=%s pid=%d exit=%d", action, data["pid"], done.returncode
        )
        return data


def show(result):
    print(f"\nPID {result['pid']}  /  {result['user']}  /  процесс завершён")
    print(result["message"])
    if "revision" in result:
        print(f"Ревизия {result['revision']}, источник {result['source']}")
    if "report" in result:
        print(result["report"])
    if "matches" in result:
        print(f"Совпадений: {result['matches']}")


def run_demo(stand: Stand, style: str):
    print(f"Тестовое хранилище {stand.engine}   {stand.url}", flush=True)
    saved = stand.step("save", style)
    show(saved)
    result = stand.step("recall")
    show(result)
    other = stand.step("control")
    show(other)
    if (
        result.get("style") != style
        or not result.get("report")
        or result["revision"] != saved["revision"]
        or other.get("matches") != 0
    ):
        raise RuntimeError("Failed to verify memory")
    print(f"\nПроверка пройдена. Отчёт и протокол: {stand.folder}")
