# -*- coding: utf-8 -*-
r"""移动 / 删除 / 撤销。

- 同卷移动走 os.replace（瞬时，不复制字节）
- 跨卷才 1MB 分块复制 + 两侧 sha256 校验，校验通过才删源
- 删除交给系统回收站（Shell），撤销只覆盖移动
"""
from __future__ import annotations

import hashlib
import os
import shutil
import time

from core import recycle
from core import volume

CHUNK = 1024 * 1024
UNDO_KEEP = 50                      # 撤销窗口：最近 50 步（只算移动）

CONFLICT_OVERWRITE = "overwrite"
CONFLICT_SKIP = "skip"
CONFLICT_RENAME = "rename"
CONFLICT_CANCEL = "cancel"


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-%03d" % (int(time.time() * 1000) % 1000)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(volume.long_path(path), "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _copy_verified(src: str, dst: str, on_byte=None, should_stop=None) -> None:
    digest = hashlib.sha256()
    total = 0
    done = 0
    moved = 0
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    with open(volume.long_path(src), "rb") as fsrc, \
            open(volume.long_path(dst), "wb") as fdst:
        while True:
            if should_stop and should_stop():
                raise InterruptedError("已取消")
            block = fsrc.read(CHUNK)
            if not block:
                break
            digest.update(block)
            fdst.write(block)
            total += len(block)
            if on_byte is not None:
                moved += len(block)
                if moved >= 4 * 1024 * 1024:
                    done += moved
                    moved = 0
                    on_byte(done)
    fdst.close()
    want = digest.hexdigest()
    got = _sha256(dst)
    if want != got:
        try:
            os.remove(volume.long_path(dst))
        except OSError:
            pass
        raise IOError("复制校验失败（目标内容不一致）")
    try:
        shutil.copystat(volume.long_path(src), volume.long_path(dst))
    except OSError:
        pass


def _unique_path(dst: str) -> str:
    """Windows 风格的重命名：report.txt -> report (1).txt。"""
    base, ext = os.path.splitext(dst)
    n = 1
    while True:
        cand = "%s (%d)%s" % (base, n, ext)
        if not os.path.exists(volume.long_path(cand)):
            return cand
        n += 1


class Operator:
    def __init__(self, journal, on_byte=None, on_file=None, ask_conflict=None,
                 should_stop=None):
        self.journal = journal
        self.on_byte = on_byte
        self.on_file = on_file
        self.ask_conflict = ask_conflict
        self.should_stop = should_stop
        self._cancelled = False

    # ---------- 冲突 ----------
    def _decide(self, src: str, dst: str, policy: str) -> str:
        if policy == CONFLICT_CANCEL:
            self._cancelled = True
            return policy
        if policy in (CONFLICT_OVERWRITE, CONFLICT_SKIP, CONFLICT_RENAME):
            return policy
        if self.ask_conflict is None:
            return CONFLICT_SKIP
        choice = self.ask_conflict(src, dst) or CONFLICT_SKIP
        if choice == CONFLICT_CANCEL:
            self._cancelled = True
        return choice

    def _resolve_dst(self, src: str, dst: str, policy: str):
        """返回最终目标路径；跳过时返回 None。"""
        if not os.path.exists(volume.long_path(dst)):
            return dst
        choice = self._decide(src, dst, policy)
        if choice in (CONFLICT_SKIP, CONFLICT_CANCEL):
            return None     # 跳过 / 取消都不动这个文件
        if choice == CONFLICT_RENAME:
            return _unique_path(dst)
        return dst          # overwrite

    # ---------- 移动 ----------
    def move(self, paths, dest_dir: str, conflict: str = "ask") -> dict:
        op_id = _stamp()
        self._cancelled = False
        dest_dir = os.path.abspath(dest_dir)
        os.makedirs(dest_dir, exist_ok=True)
        items = []
        cancelled = False
        for src in paths:
            if self._cancelled or cancelled:
                cancelled = True
                break
            src = os.path.abspath(src)
            name = os.path.basename(src)
            if not os.path.exists(volume.long_path(src)):
                items.append({"src": src, "dst": "", "status": "fail",
                              "err": "源文件已不存在"})
                continue
            dst = os.path.join(dest_dir, name)
            final = self._resolve_dst(src, dst, conflict)
            if final is None:
                if self._cancelled:
                    items.append({"src": src, "dst": dst, "status": "fail", "err": "已取消"})
                    cancelled = True
                    break
                items.append({"src": src, "dst": dst, "status": "skip", "err": ""})
                continue
            try:
                if volume.same_volume(src, final):
                    os.makedirs(os.path.dirname(final) or ".", exist_ok=True)
                    os.replace(volume.long_path(src), volume.long_path(final))
                else:
                    _copy_verified(src, final, self.on_byte, self.should_stop)
                    os.remove(volume.long_path(src))
            except InterruptedError:
                cancelled = True
                items.append({"src": src, "dst": final, "status": "fail", "err": "已取消"})
                break
            except OSError as exc:
                items.append({"src": src, "dst": final, "status": "fail", "err": str(exc)})
                continue
            items.append({"src": src, "dst": final, "status": "ok", "err": ""})
            if self.on_file is not None:
                self.on_file(final)
        done = [i for i in items if i["status"] == "ok"]
        if done:
            self.journal.append({"op": "move", "op_id": op_id, "items": done})
        self._enforce_limits()
        return self._summary(op_id, items, cancelled)

    # ---------- 删除 ----------
    def delete(self, paths, ask_permanent=None) -> dict:
        """把文件送进系统回收站；没有回收站的盘会永久删除，先问 ask_permanent。

        ask_permanent(risky_paths) -> bool：返回 False 表示取消整批。
        """
        op_id = _stamp()
        self._cancelled = False
        items = []
        todo = []
        for src in paths:
            src = os.path.abspath(src)
            if not os.path.exists(volume.long_path(src)):
                items.append({"src": src, "dst": "", "status": "fail",
                              "err": "文件已不存在"})
                continue
            todo.append(src)
        if not todo:
            return self._summary(op_id, items, False)

        risky = {p for p in todo
                 if recycle.bin_state(volume.volume_root(p)) == recycle.STATE_NONE}
        if risky and ask_permanent is not None and not ask_permanent(sorted(risky)):
            for src in todo:
                items.append({"src": src, "dst": "", "status": "skip", "err": "用户取消"})
            return self._summary(op_id, items, True, len(risky))

        rc, aborted = recycle.recycle(todo)
        for src in todo:
            if not os.path.exists(volume.long_path(src)):
                items.append({"src": src, "dst": "", "status": "ok", "err": "",
                              "to_bin": src not in risky})
                if self.on_file is not None:
                    self.on_file(src)
                continue
            if rc != 0:
                items.append({"src": src, "dst": "", "status": "fail",
                              "err": "送回收站失败（Shell 返回 %d）" % rc})
            elif aborted:
                items.append({"src": src, "dst": "", "status": "skip", "err": "操作被中止"})
            else:
                items.append({"src": src, "dst": "", "status": "fail",
                              "err": "文件还在原位（可能被占用或没有权限）"})
        done = [i for i in items if i["status"] == "ok"]
        if done:        # 只做操作留痕，不参与撤销
            self.journal.append({"op": "delete", "op_id": op_id, "items": done})
        self._enforce_limits()
        return self._summary(op_id, items, bool(aborted), len(risky))

    # ---------- 撤销 ----------
    def undo_last(self) -> dict:
        step = self.journal.last_step()
        if step is None:
            return {"ok": 0, "failed": 0, "message": "没有可撤销的移动"}
        op_id = step.get("op_id")
        ok = failed = 0
        for item in reversed(step.get("items") or []):
            src = item.get("src")
            dst = item.get("dst")
            if not src or not dst:
                failed += 1
                continue
            try:
                if not os.path.exists(volume.long_path(dst)):
                    failed += 1
                    continue
                os.makedirs(os.path.dirname(src) or ".", exist_ok=True)
                if os.path.exists(volume.long_path(src)):
                    try:
                        os.remove(volume.long_path(src))
                    except OSError:
                        failed += 1
                        continue
                if volume.same_volume(dst, src):
                    os.replace(volume.long_path(dst), volume.long_path(src))
                else:
                    _copy_verified(dst, src)
                    os.remove(volume.long_path(dst))
                ok += 1
            except OSError:
                failed += 1
        self.journal.mark_undone(op_id, ok, failed)
        msg = "已撤销移动 %d 个文件" % ok
        if failed:
            msg += "，%d 个失败" % failed
        return {"ok": ok, "failed": failed, "op_id": op_id, "message": msg}

    # ---------- 窗口 ----------
    def _enforce_limits(self) -> dict:
        """撤销窗口只保留最近 50 步移动，更早的记遗忘。"""
        steps = self.journal.steps()
        if len(steps) <= UNDO_KEEP:
            return {"forgotten": []}
        old = steps[:-UNDO_KEEP]
        return {"forgotten": self.journal.forget([r.get("op_id") for r in old])}

    # ---------- 杂项 ----------
    def _summary(self, op_id: str, items, cancelled: bool, bin_missing: int = 0) -> dict:
        return {
            "op_id": op_id,
            "total": len(items),
            "ok": sum(1 for i in items if i["status"] == "ok"),
            "skipped": sum(1 for i in items if i["status"] == "skip"),
            "failed": sum(1 for i in items if i["status"] == "fail"),
            "cancelled": bool(cancelled),
            "bin_missing": bin_missing,
            "items": items,
        }
