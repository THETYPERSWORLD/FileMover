# -*- coding: utf-8 -*-
"""目录遍历式搜索：没有索引，每次按条件现扫。

匹配对象只有两个：文件名（含通配符）、扩展名（文件类型）。
"""
from __future__ import annotations

import fnmatch
import os
import time

FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

# 五个类型预设；点一下就是把扩展名填进类型框，之后还能手改
PRESETS = {
    "图片": "jpg jpeg png gif bmp webp tif tiff heic",
    "视频": "mp4 mov avi mkv wmv flv rmvb m4v mpg",
    "音频": "mp3 wav flac aac m4a ogg wma",
    "文档": "doc docx xls xlsx ppt pptx pdf txt md csv rtf wps et dps",
    "压缩包": "zip rar 7z tar gz bz2 xz iso",
}

SPLIT_CHARS = ",;，； \t\r\n"


def parse_terms(text: str) -> list:
    """文件名条件：空格分隔，多词 AND，保留 * ? 给通配用。"""
    out = []
    for raw in (text or "").split():
        term = raw.strip('"\'').lower()
        if term:
            out.append(term)
    return out


def parse_types(text: str) -> set:
    """类型条件：jpg,png / *.jpg / .jpg 都行，统一成带点的小写扩展名。"""
    out = set()
    raw = (text or "").replace("|", " ").replace(",", " ")
    for item in raw.replace(";", " ").replace("，", " ").replace("；", " ").split():
        ext = item.strip().strip('"\'').lower()
        if not ext:
            continue
        if ext.startswith("*"):
            ext = ext[1:]
        if not ext.startswith("."):
            ext = "." + ext
        if ext != ".":
            out.add(ext)
    return out


def has_condition(terms: list, exts: set) -> bool:
    """文件名和类型至少要给一个：两个都空时不允许列整个目录。"""
    return bool(terms) or bool(exts)


def match_name(name_low: str, terms: list) -> bool:
    for term in terms:
        if "*" in term or "?" in term:
            if not fnmatch.fnmatchcase(name_low, term):
                return False
        elif term not in name_low:
            return False
    return True


def match_type(name: str, exts: set) -> bool:
    if not exts:
        return True
    return os.path.splitext(name)[1].lower() in exts


def search(roots, terms, exts, recursive=True, include_hidden=False,
           limit=20000, on_hit=None, should_stop=None, on_progress=None,
           progress_every=0.15, count_only=False) -> dict:
    """深度遍历每个根，命中就 on_hit(row)，返回统计。

    row = {"path": 完整路径, "name": 文件名, "size": 字节, "mtime": 秒}
    """
    if isinstance(roots, str):
        roots = [roots]
    terms = list(terms or [])
    exts = set(exts or set())
    if not count_only and not has_condition(terms, exts):
        raise ValueError("文件名和类型至少要填一个，否则会把整个目录都列出来")

    stats = {"scanned_files": 0, "scanned_dirs": 0, "matched": 0,
             "errors": 0, "roots": 0, "stopped": False, "truncated": False,
             "count_only": bool(count_only), "elapsed_ms": 0}
    started = time.time()
    last_progress = started
    stack = [os.path.abspath(r) for r in roots if r]

    while stack:
        if should_stop and should_stop():
            stats["stopped"] = True
            break
        current = stack.pop()
        stats["roots"] += 1 if current in (os.path.abspath(r) for r in roots if r) else 0
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if should_stop and should_stop():
                        stats["stopped"] = True
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        stats["errors"] += 1
                        continue
                    attrs = getattr(st, "st_file_attributes", 0)
                    if not include_hidden and attrs & FILE_ATTRIBUTE_HIDDEN:
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        stats["errors"] += 1
                        continue
                    if is_dir:
                        stats["scanned_dirs"] += 1
                        # 符号链接/联接点不跟，防目录环
                        if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if recursive:
                            stack.append(entry.path)
                        continue

                    stats["scanned_files"] += 1
                    if not count_only:
                        name = entry.name
                        if match_name(name.lower(), terms) and match_type(name, exts):
                            stats["matched"] += 1
                            if on_hit is not None:
                                on_hit({"path": entry.path, "name": name,
                                        "size": int(getattr(st, "st_size", 0)),
                                        "mtime": int(getattr(st, "st_mtime", 0))})
                            if stats["matched"] >= limit:
                                stats["truncated"] = True
                    if on_progress is not None and time.time() - last_progress > progress_every:
                        last_progress = time.time()
                        stats["elapsed_ms"] = int((last_progress - started) * 1000)
                        on_progress(dict(stats))
                    if stats["truncated"]:
                        break
                if stats["truncated"]:
                    break
        except OSError:
            stats["errors"] += 1
            continue
        if stats["truncated"]:
            break

    stats["elapsed_ms"] = int((time.time() - started) * 1000)
    stats["roots"] = min(len(roots), stats["roots"] or len(roots))
    return stats
