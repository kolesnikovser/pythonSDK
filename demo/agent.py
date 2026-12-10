"""A fresh LangGraph invocation per OS process. Reader never receives the preferred format."""

import argparse
import asyncio
import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from metagraph_sdk import Client, Memory, Scope
from metagraph_sdk.langgraph import MetagraphStore, namespace

KEY = "report-format"
FORMATS = {"table": "таблица", "list": "список"}
PROJECT = "Запуск Q4"


class State(TypedDict, total=False):
    action: str
    preference: str
    style: str
    message: str
    report: str
    revision: int
    source: str
    matches: int
    task_count: int
    history: list[int]


def format_report(rows: list[dict], style: str) -> str:
    lines = [f"# {PROJECT}", ""]
    if style == "table":
        lines += ["| Задача | Статус | Кто |", "|---|---|---|"]
        lines += [f"| {r['title']} | {r['status']} | {r['owner']} |" for r in rows]
    elif style == "list":
        lines += [f"- {r['title']} ({r['owner']}). Статус: {r['status']}." for r in rows]
    else:
        raise ValueError("Unknown report format")
    return "\n".join(lines)


async def invoke(url: str, action: str, user: str, preference: str | None = None) -> dict:
    scope = Scope(agent_id="reporter", user_id=user)
    ns = namespace(scope)
    async with Client(url) as client:
        mem = Memory(client, scope)
        store = MetagraphStore(lambda s: Memory(client, s))

        async def save(state: State, runtime: Runtime):
            style = state["preference"]
            await runtime.store.aput(
                ns, KEY, {"content": f"Формат отчёта Q4: {FORMATS[style]}", "format": style}
            )
            item = await mem.get(KEY)
            if not item:
                raise RuntimeError("Write could not be verified")
            return {
                "style": style,
                "revision": item.revision,
                "source": item.source,
                "message": f"Сохранено правило «{FORMATS[style]}».",
                "history": [e.revision for e in (await mem.history(KEY)).events],
            }

        async def recall(state: State, runtime: Runtime):
            hits = await runtime.store.asearch(ns, query="формат отчёта", limit=5)
            hit = next((i for i in hits if i.key == KEY), None)
            if not hit:
                return {"matches": 0, "message": "Правило не найдено. Уточните формат отчёта."}
            item = await mem.get(KEY)
            if item is None or hit.value["format"] not in FORMATS:
                raise RuntimeError("Invalid preference")
            return {
                "matches": len(hits),
                "style": hit.value["format"],
                "revision": item.revision,
                "source": item.source,
                "message": f"Память вернула формат «{FORMATS[hit.value['format']]}».",
            }

        async def report(state: State):
            response = await client.query(
                'for $t in /Task where $t/project = "Запуск Q4" return $t'
            )
            if not response.rows:
                raise RuntimeError("No demo tasks")
            return {
                "report": format_report(response.rows, state["style"]),
                "task_count": len(response.rows),
            }

        graph = StateGraph(State)
        graph.add_node("save", save)
        graph.add_node("recall", recall)
        graph.add_node("report", report)
        graph.add_conditional_edges(
            START, lambda x: "save" if x["action"] == "save" else "recall", ["save", "recall"]
        )
        graph.add_edge("save", END)
        graph.add_conditional_edges(
            "recall", lambda x: "report" if x.get("style") else END, ["report", END]
        )
        graph.add_edge("report", END)
        inputs: State = {"action": action}
        if action == "save":
            if preference not in FORMATS:
                raise ValueError("A known format is required")
            inputs["preference"] = preference
        result = await graph.compile(store=store).ainvoke(inputs)
        return dict(result, pid=os.getpid(), user=user, scope=ns)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["save", "recall"])
    parser.add_argument("--url", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--format", choices=FORMATS)
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(invoke(args.url, args.action, args.user, args.format)), ensure_ascii=True
        )
    )
