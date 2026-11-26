# -*- coding: utf-8 -*-
r"""系统回收站：删除交给 Shell，还原交给资源管理器。

只做两件事：把一批路径送进回收站、判断某块盘有没有可用回收站。
撤销不再覆盖删除，所以这里不需要记录回收站条目。
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

FO_DELETE = 0x0003
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMMKDIR = 0x0200
FOF_NOERRORUI = 0x0400

S_OK = 0
E_ACCESSDENIED = -2147024891     # 0x80070005：拿不到回收站信息（≠ 没有回收站）
E_FAIL = -2147467259             # 0x80004005：这块盘没启用回收站

STATE_OK = "ok"
STATE_NONE = "none"
STATE_UNKNOWN = "unknown"


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", wintypes.WORD),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD),
                ("i64Size", ctypes.c_longlong),
                ("i64NumItems", ctypes.c_longlong)]


def available() -> bool:
    return os.name == "nt"


def recycle(paths) -> tuple:
    """把一批路径交给 Shell 送回收站，返回 (返回码, 是否被中止)。"""
    paths = [p for p in paths if p]
    if not paths or not available():
        return S_OK, False
    api = ctypes.windll.shell32.SHFileOperationW
    api.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    api.restype = ctypes.c_int
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = "\0".join(paths) + "\0\0"
    op.pTo = None
    op.fFlags = (FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
                 | FOF_NOERRORUI | FOF_NOCONFIRMMKDIR)
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None
    rc = api(ctypes.byref(op))
    return int(rc), bool(op.fAnyOperationsAborted)


_bin_cache = {}


def bin_state(drive_root: str) -> str:
    """ok / none / unknown。unknown 表示查不到（权限或沙箱），按「有回收站」对待。"""
    if not available():
        return STATE_UNKNOWN
    key = (drive_root or "").lower()
    if key in _bin_cache:
        return _bin_cache[key]
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    try:
        rc = int(ctypes.windll.shell32.SHQueryRecycleBinW(drive_root, ctypes.byref(info)))
    except OSError:
        rc = E_FAIL
    if rc == S_OK:
        state = STATE_OK
    elif rc == E_ACCESSDENIED:
        state = STATE_UNKNOWN
    else:
        state = STATE_NONE
    _bin_cache[key] = state
    return state


def open_recycle_bin() -> None:
    """在资源管理器里打开回收站。"""
    os.startfile("shell:RecycleBinFolder")      # type: ignore[attr-defined]
