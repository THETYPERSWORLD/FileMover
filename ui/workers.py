# -*- coding: utf-8 -*-
"""后台线程：搜索、移动/删除/撤销。

搜索和文件操作都不在主线程跑，界面才不会卡住；
冲突询问走信号回到主线程弹窗，worker 原地等答复。
"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QThread, Signal

from core import search as search_mod
from core.journal import Journal
from core.ops import Operator


class SearchWorker(QThread):
    progress = Signal(dict)          # {"scanned_files":..,"matched":..,"elapsed_ms":..}
    batch = Signal(list)             # 一批命中
    done = Signal(dict)

    def __init__(self, roots, terms, exts, recursive=True, include_hidden=False,
                 limit=20000, count_only=False, parent=None):
        super().__init__(parent)
        self.roots = list(roots)
        self.terms = list(terms)
        self.exts = set(exts)
        self.recursive = recursive
        self.include_hidden = include_hidden
        self.limit = limit
        self.count_only = count_only
        self._stop = False
        self._buffer: list = []

    def cancel(self) -> None:
        self._stop = True

    def _should_stop(self) -> bool:
        return self._stop

    def _on_hit(self, row: dict) -> None:
        self._buffer.append(row)
        if len(self._buffer) >= 200:
            self._flush()

    def _flush(self) -> None:
        if self._buffer:
            batch, self._buffer = self._buffer, []
            self.batch.emit(batch)

    def run(self) -> None:
        try:
            stats = search_mod.search(
                self.roots, self.terms, self.exts,
                recursive=self.recursive,
                include_hidden=self.include_hidden,
                limit=self.limit,
                on_hit=self._on_hit,
                should_stop=self._should_stop,
                on_progress=lambda s: (self._flush(), self.progress.emit(s)),
                count_only=self.count_only,
            )
            self._flush()
            self.done.emit(stats)
        except Exception as exc:                     # noqa: BLE001
            self._flush()
            self.done.emit({"error": str(exc), "scanned_files": 0, "matched": 0,
                            "elapsed_ms": 0, "stopped": False, "truncated": False})


class OpWorker(QThread):
    progress = Signal(int)           # 已处理文件数
    conflict = Signal(dict)          # {"src":..,"dst":..}
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, kind: str, journal: Journal, paths=None, dest="",
                 conflict: str = "ask", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.journal = journal
        self.paths = list(paths or [])
        self.dest = dest
        self.conflict_policy = conflict
        self._event = threading.Event()
        self._choice = None
        self._apply_all = None
        self._stop = False
        self._done_count = 0

    # ---------- 主线程回话 ----------
    def answer(self, choice: str, apply_all: bool = False) -> None:
        if apply_all:
            self._apply_all = choice
        self._choice = choice
        self._event.set()

    def cancel(self) -> None:
        self._stop = True

    def _ask_conflict(self, src: str, dst: str) -> str:
        if self._stop:
            return "cancel"
        if self._apply_all:
            return self._apply_all
        self._choice = None
        self._event.clear()
        self.conflict.emit({"src": src, "dst": dst})
        while not self._event.wait(0.2):
            if self._stop:
                return "cancel"
        return self._choice or "skip"

    def _on_file(self, path: str) -> None:
        self._done_count += 1
        self.progress.emit(self._done_count)

    def run(self) -> None:
        try:
            operator = Operator(self.journal,
                                on_file=self._on_file,
                                ask_conflict=self._ask_conflict,
                                should_stop=lambda: self._stop)
            if self.kind == "move":
                result = operator.move(self.paths, self.dest, self.conflict_policy)
            elif self.kind == "delete":
                result = operator.delete(self.paths)
            elif self.kind == "undo":
                result = operator.undo_last()
            else:
                raise ValueError("未知操作：%s" % self.kind)
            self.done.emit(result)
        except Exception as exc:                     # noqa: BLE001
            self.failed.emit(str(exc))
