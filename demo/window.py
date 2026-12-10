"""Projection-friendly desktop controls. All agent actions run in separate processes."""

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk

from .runner import Stand

PAPER = "#F5F1E8"
INK = "#1A1917"
RED = "#B9211D"
GRAY = "#58534D"
WHITE = "#FFFFFF"


def launch(stand: Stand, *, smoke=False):
    root = tk.Tk()
    root.title("Metagraph    /    Долговременная память")
    root.configure(bg=PAPER)
    root.geometry(
        f"{min(1160, root.winfo_screenwidth() - 60)}x{min(735, root.winfo_screenheight() - 90)}"
    )
    root.minsize(880, 570)
    root.option_add("*Font", "Arial 12")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(2, weight=1)

    def section(parent, **opts):
        return tk.Frame(parent, bg=opts.pop("bg", PAPER), **opts)

    def text(parent, caption, size=12, color=INK, bold=False, **opts):
        return tk.Label(
            parent,
            text=caption,
            bg=parent["bg"],
            fg=color,
            font=("Arial", -size, "bold" if bold else "normal"),
            anchor="w",
            justify="left",
            **opts,
        )

    head = section(root)
    head.grid(row=0, column=0, sticky="ew", padx=32, pady=(22, 8))
    text(head, "Metagraph", 24, RED, True).pack(side="left")
    text(head, "Тестовое хранилище  /  SQLite     " + stand.url, 15, GRAY).pack(side="right")
    text(root, "Какой отчёт получит Анна?", 37, INK, True).grid(
        row=1, column=0, padx=30, pady=(0, 20), sticky="w"
    )
    main = section(root)
    main.grid(row=2, column=0, sticky="nsew", padx=32)
    main.columnconfigure(1, weight=1)
    main.rowconfigure(0, weight=1)
    left = section(main)
    left.grid(row=0, column=0, sticky="nsw", padx=(0, 28))
    right = section(main, bg=WHITE)
    right.grid(row=0, column=1, sticky="nsew")
    text(left, "Формат отчёта", 18, GRAY, True).pack(anchor="w")
    selected = tk.StringVar(value="table")
    options = section(left)
    options.pack(anchor="w", pady=(5, 16))
    controls = []
    for label, value in [("Таблица", "table"), ("Список", "list")]:
        rb = tk.Radiobutton(
            options,
            text=label,
            variable=selected,
            value=value,
            bg=PAPER,
            fg=INK,
            activebackground=PAPER,
            selectcolor=WHITE,
            font=("Arial", -18),
            highlightthickness=0,
        )
        rb.pack(side="left", padx=(0, 10))
        controls.append(rb)
    status = text(root, "Готово к показу. Выберите формат и сохраните правило.", 17, GRAY)
    status.grid(row=3, column=0, sticky="ew", padx=32, pady=18)
    panel_title = text(right, "Запуск Q4", 28, INK, True)
    panel_title.pack(anchor="w", padx=22, pady=(18, 4))
    message = text(right, "Пока у Анны нет сохранённого правила.", 19, GRAY, wraplength=535)
    message.pack(anchor="w", padx=22)
    result = section(right, bg=WHITE)
    result.pack(fill="both", expand=True, padx=22, pady=12)
    journal = text(left, "", 15, GRAY)
    q = queue.Queue()
    logs = []
    busy = False
    runs = iter(
        [("save", "table"), ("recall", None), ("control", None), ("save", "list"), ("recall", None)]
    )
    checks = []

    def present(action, data):
        for w in result.winfo_children():
            w.destroy()
        who = "Борис" if action == "control" else "Анна"
        panel_title.config(
            text={"save": "Правило Анны", "control": "Запрос Бориса", "recall": "Запуск Q4"}[action]
        )
        message.config(text=data["message"])
        revision = f"ревизия {data['revision']}" if "revision" in data else "0 совпадений"
        logs.append(f"{who}   /   PID {data['pid']}   /   {revision}")
        journal.config(text="\n".join(logs[-4:]))
        status.config(
            text=f"Процесс {data['pid']} завершён.     {who}     /     {revision}     /     LangGraph",
            fg=INK,
        )
        if action == "save":
            text(result, "report-format", 29, RED, True).pack(anchor="w", pady=(5, 4))
            text(
                result,
                "Агент     reporter\nПользователь     "
                + data["user"]
                + "\nИсточник     "
                + data["source"],
                18,
                INK,
            ).pack(anchor="w")
            text(
                result, "История ревизий     " + ", ".join(map(str, data["history"][-6:])), 16, GRAY
            ).pack(anchor="w", pady=12)
        elif "report" in data:
            lines = data["report"].splitlines()[2:]
            if data["style"] == "table":
                table = section(result, bg=WHITE)
                table.pack(fill="x")
                for i, line in enumerate([lines[0], *lines[2:]]):
                    for j, value in enumerate(line.strip("|").split("|")):
                        table.columnconfigure(j, weight=1)
                        text(
                            table,
                            value.strip(),
                            17 if i else 15,
                            INK if i else RED,
                            i == 0,
                            wraplength=[190, 135, 75][j],
                        ).grid(row=i, column=j, sticky="w", pady=7, padx=(0, 8))
            else:
                for line in lines:
                    text(result, line, 18, INK, wraplength=505).pack(anchor="w", pady=6)
            text(result, "Файл отчёта    report.md", 15, GRAY).pack(anchor="w", pady=8)
        else:
            text(result, "0 совпадений", 32, RED, True).pack(anchor="w", pady=16)
            text(result, "Агент ждёт выбора пользователя.", 18, INK).pack(anchor="w")

    def worker(action, style):
        try:
            q.put((action, stand.step(action, style), None))
        except Exception as exc:  # noqa: BLE001 - forward worker errors to the Tk event loop
            q.put((action, None, exc))

    def run(action):
        nonlocal busy
        if busy:
            return
        busy = True
        for w in controls:
            w.configure(state="disabled")
        status.config(text="Запускаем отдельный процесс Python…", fg=RED)
        style = selected.get() if action == "save" else None
        threading.Thread(target=worker, args=(action, style), daemon=True).start()
        root.after(80, poll)

    def poll():
        nonlocal busy
        if q.empty():
            root.after(80, poll)
            return
        action, data, error = q.get()
        busy = False
        for w in controls:
            w.configure(state="normal")
        if error:
            status.config(text="Ошибка запуска. " + str(error)[-115:], fg=RED)
            if smoke:
                checks.append(str(error))
                root.destroy()
        else:
            present(action, data)
            if smoke:
                checks.append((action, data.get("style")))
                root.after(90, advance)

    def advance():
        item = next(runs, None)
        if item is None:
            root.destroy()
            return
        action, style = item
        if style:
            selected.set(style)
        run(action)

    for action, label in [
        ("save", "1    Сохранить правило"),
        ("recall", "2    Запустить заново"),
        ("control", "3    Проверить Бориса"),
    ]:
        b = tk.Button(
            left,
            text=label,
            command=lambda a=action: run(a),
            anchor="w",
            relief="flat",
            bg=INK if action != "save" else RED,
            fg=WHITE,
            padx=14,
            pady=9,
            activebackground=GRAY,
            activeforeground=WHITE,
            width=25,
            font=("Arial", -17, "bold"),
        )
        b.pack(fill="x", pady=(0, 7))
        controls.append(b)
    text(left, "Завершённые процессы", 15, GRAY, True).pack(anchor="w", pady=(13, 3))
    journal.pack(anchor="w")
    if os.name == "nt":
        ttk.Button(head, text="Открыть файлы", command=lambda: os.startfile(stand.folder)).pack(
            side="right", padx=20
        )
    if smoke:
        root.withdraw()
        root.after(20, advance)
    root.mainloop()
    if smoke and checks != [
        ("save", "table"),
        ("recall", "table"),
        ("control", None),
        ("save", "list"),
        ("recall", "list"),
    ]:
        raise RuntimeError(f"GUI smoke failed: {checks}")
    return checks
