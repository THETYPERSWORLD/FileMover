# -*- coding: utf-8 -*-
"""结果表格模型：一行一个文件，数据来自遍历回调。"""
from __future__ import annotations

import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

HEADERS = ["名称", "所在目录", "类型", "大小", "修改时间"]
SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


def file_type(name: str) -> str:
    """扩展名（小写，不含点）；没有扩展名或只有点名（.gitignore）时返回长横线。"""
    base, dot, ext = name.rpartition(".")
    if not dot or not base or not ext:
        return "—"
    return ext.lower()


def human_size(size: int) -> str:
    value = float(size or 0)
    for unit in SIZE_UNITS:
        if value < 1024 or unit == SIZE_UNITS[-1]:
            if unit == "B":
                return "%d B" % int(value)
            return "%.1f %s" % (value, unit)
        value /= 1024
    return "%d B" % int(size or 0)


def human_time(ts: int) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


class RowDelegate(QStyledItemDelegate):
    """选中行左侧画一条主色竖条。

    QSS 的 QTableView::item:selected{border-left} 会给每个单元格都画一条，
    所以竖条只能在这里按整行画一次。
    """

    BAR = QColor("#2563EB")
    BAR_BLUR = QColor("#B9C6DC")     # 失焦时色条退成灰蓝
    SELECT_BLUR = QColor("#E7EEFB")

    def paint(self, painter, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        view = option.widget
        inactive = view is not None and not view.isActiveWindow()
        if selected and inactive:
            # 失焦态的选中底色在这里画：写成 QSS 的 :!active::item:selected 会连
            # 整张表一起染上颜色（Qt 对子控件的父级伪状态处理不可靠）
            painter.fillRect(option.rect, self.SELECT_BLUR)
            plain = QStyleOptionViewItem(option)
            plain.state &= ~QStyle.StateFlag.State_Selected
            super().paint(painter, plain, index)
        else:
            super().paint(painter, option, index)
        if index.column() == 0 and selected:
            rect = option.rect
            painter.fillRect(rect.left(), rect.top(), 3, rect.height(),
                             self.BAR_BLUR if inactive else self.BAR)


class FileTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list = []
        self._sort_col = -1          # -1 = 保持扫描顺序
        self._sort_desc = False

    # ---------- Qt 接口 ----------
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.TextAlignmentRole and orientation == Qt.Orientation.Horizontal:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return HEADERS[section]
        return section + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return row["name"]
            if col == 1:
                return row["dir"]
            if col == 2:
                return file_type(row["name"])
            if col == 3:
                return human_size(row["size"])
            return human_time(row["mtime"])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return row["path"]
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder) -> None:
        if column < 0 or column >= len(HEADERS):
            return
        self._sort_col = column
        self._sort_desc = order == Qt.SortOrder.DescendingOrder
        self.beginResetModel()
        self._rows.sort(key=self._sort_key(), reverse=self._sort_desc)
        self.endResetModel()

    def sort_column(self) -> int:
        return self._sort_col

    def sort_desc(self) -> bool:
        return self._sort_desc

    def _sort_key(self):
        if self._sort_col == 0:
            return lambda r: (r["name"].casefold(), r["path"].casefold())
        if self._sort_col == 1:
            return lambda r: (r["dir"].casefold(), r["name"].casefold())
        if self._sort_col == 2:
            return lambda r: (file_type(r["name"]), r["name"].casefold())
        if self._sort_col == 3:
            return lambda r: (r["size"], r["name"].casefold())
        return lambda r: (r["mtime"], r["name"].casefold())

    # ---------- 自己的接口 ----------
    def set_rows(self, rows) -> None:
        self.beginResetModel()
        self._rows = [self._wrap(r) for r in rows]
        self.endResetModel()

    def append_rows(self, rows) -> None:
        if not rows:
            return
        if self._sort_col >= 0:                 # 排序生效时逐批并入并保持有序
            self.beginResetModel()
            self._rows.extend(self._wrap(r) for r in rows)
            self._rows.sort(key=self._sort_key(), reverse=self._sort_desc)
            self.endResetModel()
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(rows) - 1)
        self._rows.extend(self._wrap(r) for r in rows)
        self.endInsertRows()

    def remove_paths(self, paths) -> None:
        wanted = set(paths)
        kept = [r for r in self._rows if r["path"] not in wanted]
        if len(kept) != len(self._rows):
            self.beginResetModel()
            self._rows = kept
            self.endResetModel()

    def clear(self) -> None:
        self.set_rows([])

    def row_at(self, row: int) -> dict:
        return self._rows[row]

    def full_path(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]["path"]
        return ""

    def all_rows(self) -> list:
        return list(self._rows)

    @staticmethod
    def _wrap(item: dict) -> dict:
        path = item.get("path") or ""
        return {
            "path": path,
            "name": item.get("name") or path.rsplit("\\", 1)[-1],
            "dir": item.get("dir") or (path.rsplit("\\", 1)[0] if "\\" in path else ""),
            "size": int(item.get("size") or 0),
            "mtime": int(item.get("mtime") or 0),
        }
