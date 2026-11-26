# -*- coding: utf-8 -*-
"""卷与路径工具：长路径、卷根、同盘判断、日志位置。

没有索引了，所以这里不再有卷序列号、index.db 定位、盘符变化处理。
删除也不再自建回收区，所以没有 trash 路径。
"""
from __future__ import annotations

import os
import subprocess


def explorer_select_cmd(path: str) -> str:
    """explorer /select 的命令行串。

    必须整串交给 CreateProcess（explorer 自己解析），按参数列表传会被 Python
    加上一层引号，带空格的路径就整个失效——表现为打开「文档」文件夹。
    """
    return 'explorer.exe /select,"%s"' % os.path.normpath(path)


def reveal(path: str) -> bool:
    """在资源管理器里打开所在文件夹并选中该文件；成功返回 True。"""
    target = os.path.abspath(path)
    if not os.path.exists(target):
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            shell32.ILCreateFromPathW.restype = ctypes.c_void_p
            shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
            shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
            shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, wintypes.UINT,
                                                           ctypes.c_void_p, wintypes.DWORD]
            shell32.ILFree.argtypes = [ctypes.c_void_p]
            pidl = shell32.ILCreateFromPathW(target)
            if pidl:
                try:
                    hr = shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
                finally:
                    shell32.ILFree(pidl)
                if hr == 0:
                    return True
        except (AttributeError, OSError):
            pass
    try:
        subprocess.Popen(explorer_select_cmd(target))
        return True
    except OSError:
        return False


def long_path(path: str) -> str:
    """给 Windows API 用的长路径形式；超过 260 字符时 Python 也能正常读写。"""
    p = os.path.abspath(path)
    if os.name != "nt" or p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def app_dir() -> str:
    """撤销日志等全局数据放这里（不跟盘走）。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "FileMover")
    os.makedirs(path, exist_ok=True)
    return path


def journal_path() -> str:
    return os.path.join(app_dir(), "undo.jsonl")


def volume_root(path: str) -> str:
    """path 所在卷的根，形如 "E:\\"；UNC 路径返回共享根本身。"""
    p = os.path.abspath(path)
    drive, _ = os.path.splitdrive(p)
    if drive:
        return drive + os.sep
    if p.startswith("\\\\"):
        parts = p.lstrip("\\").split("\\")
        if len(parts) >= 2:
            return "\\\\" + parts[0] + "\\" + parts[1] + "\\"
        return p
    return os.sep


def same_volume(a: str, b: str) -> bool:
    return volume_root(a).lower() == volume_root(b).lower()


def dir_size(path: str) -> int:
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total
