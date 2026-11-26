# -*- coding: utf-8 -*-
r"""撤销日志：append-only JSONL，一次操作一条记录。

v3 的日志是全局单文件（%LOCALAPPDATA%\FileMover\undo.jsonl），
因为一次操作可能跨盘。撤销不删记录，而是追加一条 op=undo 指回原 op_id。
"""
from __future__ import annotations

import json
import os
import time


class Journal:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    # ---------- 读写 ----------
    def records(self) -> list:
        if not os.path.exists(self.path):
            return []
        out = []
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            return out
        return out

    def append(self, record: dict) -> dict:
        record = dict(record)
        record.setdefault("ts", int(time.time()))
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    # ---------- 查询 ----------
    def undone_ids(self) -> set:
        return {r.get("ref") for r in self.records() if r.get("op") == "undo"}

    def forgotten_ids(self) -> set:
        out = set()
        for rec in self.records():
            if rec.get("op") == "forget":
                out.update(rec.get("op_ids") or [])
        return out

    def steps(self) -> list:
        """按时间顺序的可撤销步骤（只有 move；删除交给系统回收站，不进撤销链）。"""
        undone = self.undone_ids()
        forgotten = self.forgotten_ids()
        return [r for r in self.records()
                if r.get("op") == "move"
                and r.get("op_id") not in undone
                and r.get("op_id") not in forgotten]

    def last_step(self):
        steps = self.steps()
        return steps[-1] if steps else None

    def forget(self, op_ids) -> list:
        op_ids = [i for i in op_ids if i]
        if op_ids:
            self.append({"op": "forget", "op_ids": op_ids})
        return op_ids

    def mark_undone(self, op_id: str, ok: int, failed: int) -> dict:
        return self.append({"op": "undo", "ref": op_id, "ok": ok, "failed": failed})

    def truncate(self) -> None:
        with open(self.path, "w", encoding="utf-8"):
            pass
