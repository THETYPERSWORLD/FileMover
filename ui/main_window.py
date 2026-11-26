# -*- coding: utf-8 -*-
"""主窗口：指定目录 → 按文件名/类型搜索 → 勾选后批量移动或删除。"""
from __future__ import annotations

import os
import subprocess
import time

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog,
                               QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPushButton,
                               QTableView, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from core import recycle
from core import search as search_mod
from core import volume
from core.journal import Journal
from ui.model import (HEADERS, FileTableModel, RowDelegate, file_type, human_size,
                      human_time)
from ui.workers import OpWorker, SearchWorker

RESULT_LIMIT = 20000
RECENT_MAX = 5
OPEN_LIMIT = 10
PRESET_NAMES = ("图片", "视频", "音频", "文档", "压缩包")
LABEL_W = 48          # 条件区标签列宽度（目录/文件名/类型共用，三个标签左对齐，两字的用全角空格补到三字宽）
TYPES_W = 176         # 类型输入框固定宽度：与第一行按钮组配合，让两行的竖分隔线上下对齐

HELP_HTML = r"""
<style>
 h2 { margin: 0 0 6px 0; }
 h3 { margin: 12px 0 4px 0; }
 p, li { line-height: 145%; }
 code { background: #efefef; }
</style>
<h2>FileMover 使用说明</h2>
<p>按目录搜索文件名和文件类型，勾选后批量移动或删除。<b>不建索引</b>，每次都在你指定的目录里现扫，所以结果总是最新的。</p>

<h3>三步用起来</h3>
<ol>
<li>「目录」里把文件夹拖进来，或点「选择目录…」。可以一次加多个目录，用 ; 隔开。</li>
<li>填「文件名」（包含匹配，空格分词＝同时满足，支持 * ?），或点「类型」右边的「预设」下拉（图片/视频/音频/文档/压缩包），选一组就把那组扩展名并进来。</li>
<li>点「搜索」或直接回车。状态行显示扫了多少文件、命中多少条、用了多久。</li>
</ol>
<p>结果可以点底部「导出清单」导成 txt（制表符分隔，Excel 能直接打开）。</p>

<h3>范围与开关</h3>
<ul>
<li>默认包含所有子目录；勾「仅当前层」只扫这一层。</li>
<li>隐藏文件默认跳过，勾「包含隐藏文件」才扫（系统文件始终不扫）。</li>
<li>文件名和类型至少填一个；两个都空时不列结果，只报告这个范围有多少文件。</li>
<li>结果最多 20000 条，超出会提示缩小范围。</li>
<li>清空「目录」会把下面结果一起清掉，免得拿旧列表误删；只想清表、保留条件就点底部左边的「清空结果」。</li>
</ul>

<h3>移动与删除</h3>
<ul>
<li>同一块盘内移动是改位置，瞬时完成；跨盘才复制并校验，大文件会慢。</li>
<li>删除是送系统回收站，可在资源管理器还原。某个盘没有回收站（被禁用、网络盘、部分移动盘）时会先警告，确认后才是永久删除。</li>
<li>目标文件夹已有同名文件时会问：替换 / 跳过 / 保留两份 / 取消。</li>
</ul>

<h3>撤销</h3>
<p>「撤销」只回退<b>移动</b>，最多 50 步，一次回退一整批。删除不进撤销链，去回收站还原。</p>

<h3>勾选与右键</h3>
<ul>
<li>全选 / 反选 / 只选同类型（按第一个选中文件的扩展名挑出同类）。</li>
<li>右键选中项：打开文件、在资源管理器中定位、复制完整路径、复制文件名、移动到…、删除。</li>
<li>双击某行＝打开所在文件夹并选中该文件。</li>
<li>点表头可排序（名称 / 所在目录 / 大小 / 修改时间），再点一次反向；不点就保持扫描顺序。排序会保留当前的勾选。</li>
</ul>

<h3>数据放在哪</h3>
<p>只把撤销日志记在 <code>%LOCALAPPDATA%\FileMover\undo.jsonl</code>，<b>不往硬盘根目录写任何东西</b>。</p>
"""


class PathEdit(QLineEdit):
    """支持把文件夹（可多个）直接拖进来的输入框。"""

    pathsDropped = Signal(list)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            found = []
            for url in event.mimeData().urls():
                path = url.toLocalFile()
                if not path:
                    continue
                if os.path.isdir(path):
                    found.append(os.path.abspath(path))
                elif os.path.isfile(path):
                    found.append(os.path.dirname(os.path.abspath(path)))
            if found:
                self.pathsDropped.emit(found)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class MainWindow(QWidget):
    def __init__(self, settings: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("FileMover")
        self.resize(1180, 720)
        self.setAcceptDrops(True)

        self.settings = settings or QSettings("FileMover", "FileMover")
        self._searched = False     # 是否已经跑过搜索（空表提示文字不同）
        self.journal = Journal(volume.journal_path())
        self.search_worker = None
        self.op_worker = None
        self.last_dest = self.settings.value("last_dest", "", str)
        self._help_dialog = None
        self._flash_token = 0

        self._build_ui()
        self._restore_state()
        self._update_buttons()

    # ---------- 界面 ----------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.setSpacing(10)

        # 条件区整体放进一张浅底卡片
        panel = QFrame()
        panel.setObjectName("condPanel")
        cond = QVBoxLayout(panel)
        cond.setContentsMargins(10, 10, 10, 10)
        cond.setSpacing(8)

        # 第一行：搜索目录
        row1 = QHBoxLayout()
        self.dirs_label = QLabel("目录\u3000")    # 补一个全角空格，和「文件名」等宽
        self.dirs_label.setFixedWidth(LABEL_W)   # 标签定宽左对齐：两行输入框左边缘对齐，标签也贴着输入框
        self.dirs_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row1.addWidget(self.dirs_label)
        self.dirs_edit = PathEdit()
        self.dirs_edit.setPlaceholderText("把文件夹拖进来，或用「选择目录…」添加；多个目录用 ; 分隔")
        self.dirs_edit.pathsDropped.connect(self._on_dirs_dropped)
        self.dirs_edit.textChanged.connect(self._update_buttons)
        self.dirs_edit.textChanged.connect(self._on_dirs_changed)
        row1.addWidget(self.dirs_edit, 1)

        self.pick_btn = QPushButton("选择目录…")
        self.pick_btn.setFixedWidth(90)
        self.pick_btn.clicked.connect(self._pick_dir)
        row1.addWidget(self.pick_btn)

        self.recent_btn = QToolButton()
        self.recent_btn.setText("最近")
        self.recent_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.recent_btn.setFixedWidth(56)
        self.recent_menu = QMenu(self.recent_btn)
        self.recent_menu.installEventFilter(self)   # 右键某一条可单独移除
        self.recent_btn.setMenu(self.recent_menu)
        row1.addWidget(self.recent_btn)

        self.clear_dirs_btn = QPushButton("清除")
        self.clear_dirs_btn.setFixedWidth(56)
        self.clear_dirs_btn.clicked.connect(self.dirs_edit.clear)
        row1.addWidget(self.clear_dirs_btn)

        self.row1_sep = QFrame()          # 分隔「目录操作」与「搜索选项」，与第二行同一种竖线
        self.row1_sep.setObjectName("vsep")
        self.row1_sep.setFixedSize(1, 20)
        row1.addWidget(self.row1_sep)

        self.layer_box = QCheckBox("仅当前层")
        self.layer_box.toggled.connect(self._update_buttons)
        row1.addWidget(self.layer_box)

        self.hidden_box = QCheckBox("包含隐藏文件")
        row1.addWidget(self.hidden_box)

        cond.addLayout(row1)

        # 第二行：条件
        row2 = QHBoxLayout()
        self.terms_label = QLabel("文件名")
        self.terms_label.setFixedWidth(LABEL_W)
        self.terms_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row2.addWidget(self.terms_label)
        self.terms_edit = QLineEdit()
        self.terms_edit.setClearButtonEnabled(True)
        self.terms_edit.setPlaceholderText("包含匹配，空格分隔多个词（AND），支持 * ?")
        self.terms_edit.textChanged.connect(self._update_buttons)
        self.terms_edit.returnPressed.connect(self._start_search)
        row2.addWidget(self.terms_edit, 1)

        row2.addSpacing(8)
        self.types_label = QLabel("类型\u3000")
        self.types_label.setFixedWidth(LABEL_W)
        self.types_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row2.addWidget(self.types_label)
        self.types_edit = QLineEdit()
        self.types_edit.setClearButtonEnabled(True)
        self.types_edit.setPlaceholderText("jpg png 或 点右边预设")
        self.types_edit.setFixedWidth(TYPES_W)   # 定宽：与第一行按钮组的宽度一起决定竖线位置
        self.types_edit.textChanged.connect(self._update_buttons)
        self.types_edit.returnPressed.connect(self._start_search)
        self.dirs_edit.returnPressed.connect(self._start_search)
        row2.addWidget(self.types_edit, 1)

        # 五个类型预设收进一个下拉，点了仍是「并入」，菜单底部可清空
        self.preset_btn = QToolButton()
        self.preset_btn.setText("预设 ▾")   # 主题把 QToolButton 的箭头藏了，用字形补一个
        self.preset_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.preset_btn.setFixedWidth(76)
        self.preset_btn.setToolTip("按类型并入扩展名")
        self.preset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # 点完不留焦点框
        preset_menu = QMenu(self.preset_btn)
        for name in PRESET_NAMES:
            action = preset_menu.addAction(name)
            action.triggered.connect(lambda _=False, n=name: self._apply_preset(n))
        preset_menu.addSeparator()
        preset_menu.addAction("清空类型").triggered.connect(self.types_edit.clear)
        self.preset_btn.setMenu(preset_menu)
        row2.addWidget(self.preset_btn)

        self.row2_sep = QFrame()          # 把「条件」和「动作」隔开，与底部工具条同一种竖线
        self.row2_sep.setObjectName("vsep")
        self.row2_sep.setFixedSize(1, 20)
        row2.addWidget(self.row2_sep)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setFixedWidth(60)
        self.cancel_btn.clicked.connect(self._cancel_search)
        self.cancel_btn.setVisible(False)
        row2.addWidget(self.cancel_btn)

        self.search_btn = QPushButton("搜索")
        self.search_btn.setObjectName("primary")
        self.search_btn.setFixedWidth(self.hidden_box.sizeHint().width())   # 与「包含隐藏文件」同宽，两行右端一组等宽
        self.search_btn.clicked.connect(lambda: self._start_search(False))
        row2.addWidget(self.search_btn)

        self.help_btn = QPushButton("帮助")   # 紧跟「搜索」，在卡片右端收口
        self.help_btn.setFixedWidth(self.layer_box.sizeHint().width())   # 与「仅当前层」同宽
        self.help_btn.setToolTip("使用说明")
        self.help_btn.clicked.connect(self._show_help)
        row2.addWidget(self.help_btn)

        cond.addLayout(row2)
        layout.addWidget(panel)

        # 结果表
        self.model = FileTableModel(self)
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setItemDelegate(RowDelegate(self.view))
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setAlternatingRowColors(True)
        self.view.setSortingEnabled(False)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(30)
        self.view.setShowGrid(False)
        header = self.view.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.view.setColumnWidth(0, 340)
        self.view.setColumnWidth(2, 68)
        self.view.setColumnWidth(3, 100)
        self.view.setColumnWidth(4, 140)
        head_font = header.font()
        head_font.setWeight(head_font.Weight.DemiBold)
        header.setFont(head_font)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._on_header_clicked)
        self.view.doubleClicked.connect(self._reveal_from_index)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self.view, 1)

        # 空表时盖在表格中间的一句提示
        self.empty_hint = QLabel(self.view.viewport())
        self.empty_hint.setObjectName("emptyHint")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view.viewport().installEventFilter(self)
        # 结果行增删（搜索追加、撤销/删除后移除）都要让空表提示跟着变
        self.model.modelReset.connect(self._update_empty_hint)
        self.model.rowsInserted.connect(self._update_empty_hint)
        self.model.rowsRemoved.connect(self._update_empty_hint)

        # 第四行：勾选与文件操作（同样包成一条工具条）
        bar = QFrame()
        bar.setObjectName("actionBar")
        row4 = QHBoxLayout(bar)
        row4.setContentsMargins(8, 6, 8, 6)
        row4.setSpacing(6)
        self.clear_results_btn = QPushButton("清空结果")
        self.clear_results_btn.setFixedWidth(84)
        self.clear_results_btn.setToolTip("只清空下面的列表，搜索条件保留")
        self.clear_results_btn.clicked.connect(self._clear_results)
        row4.addWidget(self.clear_results_btn)
        row4.addSpacing(8)

        self.sel_all_btn = QPushButton("全选")
        self.sel_all_btn.setFixedWidth(60)
        self.sel_all_btn.clicked.connect(self.view.selectAll)
        row4.addWidget(self.sel_all_btn)

        self.sel_inv_btn = QPushButton("反选")
        self.sel_inv_btn.setFixedWidth(60)
        self.sel_inv_btn.clicked.connect(self._invert_selection)
        row4.addWidget(self.sel_inv_btn)

        self.sel_same_btn = QPushButton("只选同类型")
        self.sel_same_btn.setFixedWidth(84)
        self.sel_same_btn.clicked.connect(self._select_same_type)
        row4.addWidget(self.sel_same_btn)

        row4.addSpacing(8)
        sep = QFrame()
        sep.setObjectName("vsep")
        sep.setFixedSize(1, 20)
        row4.addWidget(sep)
        row4.addSpacing(8)
        self.move_btn = QPushButton("移动")
        self.move_btn.setObjectName("secondary")
        self.move_btn.setFixedWidth(70)
        self.move_btn.clicked.connect(self._do_move)
        row4.addWidget(self.move_btn)

        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.setFixedWidth(70)
        self.delete_btn.clicked.connect(self._do_delete)
        row4.addWidget(self.delete_btn)

        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setFixedWidth(70)
        self.undo_btn.clicked.connect(self._do_undo)
        row4.addWidget(self.undo_btn)

        row4.addStretch(1)
        self.export_btn = QPushButton("导出清单")
        self.export_btn.setObjectName("secondary")
        self.export_btn.setFixedWidth(84)
        self.export_btn.setToolTip("把当前结果导出成 txt（制表符分隔，Excel 可打开）")
        self.export_btn.clicked.connect(self._export_results)
        row4.addWidget(self.export_btn)

        self.recycle_btn = QPushButton("打开回收站")
        self.recycle_btn.setFixedWidth(96)
        self.recycle_btn.clicked.connect(self._open_recycle_bin)
        row4.addWidget(self.recycle_btn)
        layout.addWidget(bar)

        for btn in self.findChildren(QPushButton) + self.findChildren(QToolButton):
            if isinstance(btn.parentWidget(), QLineEdit):
                continue          # 输入框里的清除按钮，定死高度会把 ✕ 挤到格子外
            btn.setFixedHeight(30)              # 各行控件高度对齐，避免高矮不齐

        self.status_label = QLabel("把文件夹拖进来，填一个关键词或点类型预设，然后搜索")
        self.status_label.setObjectName("statusLine")
        layout.addWidget(self.status_label)

    # ---------- 状态 ----------
    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def flash_status(self, text: str, msec: int = 4000) -> None:
        """临时提示，过后恢复原来的文字，不把扫描摘要顶掉。"""
        self._flash_token += 1
        token = self._flash_token
        previous = self.status_label.text()
        self.set_status(text)
        QTimer.singleShot(msec, lambda: self._finish_flash(token, text, previous))

    def _finish_flash(self, token: int, text: str, previous: str) -> None:
        if token != self._flash_token or self.status_label.text() != text:
            return
        self.set_status(previous)

    def _restore_state(self) -> None:
        self.dirs_edit.setText(self.settings.value("dirs", "", str))
        self.terms_edit.setText(self.settings.value("terms", "", str))
        self.types_edit.setText(self.settings.value("types", "", str))
        self.layer_box.setChecked(self.settings.value("only_current", False, bool))
        self.hidden_box.setChecked(self.settings.value("include_hidden", False, bool))
        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        head = self.settings.value("header_state")
        saved_cols = self.settings.value("header_cols", 0, int) or 0
        if head and saved_cols == self.model.columnCount():
            self.view.horizontalHeader().restoreState(head)
        column = -1
        key = self.settings.value("sort_key", "", str)
        if key in HEADERS:                    # 按列名恢复：列顺序变了也不会错位
            column = HEADERS.index(key)
        else:                                 # 旧版本只存了列序号
            column = self.settings.value("sort_col", -1, int) or -1
        if column >= 0:
            desc = self.settings.value("sort_desc", False, bool)
            order = (Qt.SortOrder.DescendingOrder if desc
                     else Qt.SortOrder.AscendingOrder)
            self.model.sort(column, order)
            header = self.view.horizontalHeader()
            header.setSortIndicatorShown(True)
            header.setSortIndicator(column, order)
        self._refresh_recent()
        self._update_empty_hint()

    def _save_state(self) -> None:
        self.settings.setValue("dirs", self.dirs_edit.text())
        self.settings.setValue("terms", self.terms_edit.text())
        self.settings.setValue("types", self.types_edit.text())
        self.settings.setValue("only_current", self.layer_box.isChecked())
        self.settings.setValue("include_hidden", self.hidden_box.isChecked())
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("header_state", self.view.horizontalHeader().saveState())
        self.settings.setValue("header_cols", self.model.columnCount())
        col = self.model.sort_column()
        self.settings.setValue("sort_key", HEADERS[col] if col >= 0 else "")
        self.settings.setValue("sort_desc", self.model.sort_desc())

    # ---------- 目录 ----------
    def roots(self) -> list:
        text = self.dirs_edit.text().replace("\n", ";").replace('"', "")
        out = []
        for part in text.split(";"):
            part = part.strip()
            if part and part not in out:
                out.append(os.path.abspath(part))
        return out

    def _on_dirs_dropped(self, paths) -> None:
        existing = self.roots()
        for path in paths:
            if path not in existing:
                existing.append(path)
        self.dirs_edit.setText("; ".join(existing))
        self._remember_recent(existing)
        self._save_state()
        if search_mod.has_condition(search_mod.parse_terms(self.terms_edit.text()),
                                    search_mod.parse_types(self.types_edit.text())):
            self._start_search(False)
        else:
            self._start_search(True)      # 只报规模，不出结果

    def _pick_dir(self) -> None:
        start = (self.roots() or [os.path.expanduser("~")])[0]
        path = QFileDialog.getExistingDirectory(self, "选择要搜索的目录", start)
        if path:
            self._on_dirs_dropped([os.path.abspath(path)])

    def _remember_recent(self, paths) -> None:
        recent = self.settings.value("recent_dirs", [], list) or []
        for path in paths:
            if path in recent:
                recent.remove(path)
            recent.insert(0, path)
        recent = recent[:RECENT_MAX]
        self.settings.setValue("recent_dirs", recent)
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        self.recent_menu.clear()
        recent = self.settings.value("recent_dirs", [], list) or []
        if not recent:
            self.recent_menu.addAction("（还没有记录）").setEnabled(False)
            return
        for path in recent:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _=False, p=path: self._use_recent(p))

    def _use_recent(self, path: str) -> None:
        self.dirs_edit.setText(path)
        self._on_dirs_dropped([path])

    def _apply_preset(self, name: str) -> None:
        want = search_mod.parse_types(search_mod.PRESETS.get(name, ""))
        have = search_mod.parse_types(self.types_edit.text())
        merged = sorted(have | want)
        self.types_edit.setText(" ".join(ext.lstrip(".") for ext in merged))
        self.types_edit.setCursorPosition(0)   # 不然长清单总停在末尾，开头被裁掉
        self._update_buttons()

    # ---------- 搜索 ----------
    def _update_buttons(self) -> None:
        busy = self.search_worker is not None
        ready = (bool(self.roots())
                 and search_mod.has_condition(search_mod.parse_terms(self.terms_edit.text()),
                                              search_mod.parse_types(self.types_edit.text())))
        self.search_btn.setEnabled(ready and not busy)
        self.cancel_btn.setVisible(busy)
        has_rows = self.model.rowCount() > 0
        idle = self.op_worker is None
        for btn in (self.sel_all_btn, self.sel_inv_btn, self.sel_same_btn):
            btn.setEnabled(has_rows and idle)
        for btn in (self.move_btn, self.delete_btn):
            btn.setEnabled(has_rows and idle)
        self.undo_btn.setEnabled(idle)
        self.recycle_btn.setEnabled(True)

    def _start_search(self, count_only: bool = False) -> None:
        if self.search_worker is not None:
            return
        roots = self.roots()
        if not roots:
            self.set_status("先选一个目录（或把文件夹拖进来）")
            return
        terms = search_mod.parse_terms(self.terms_edit.text())
        exts = search_mod.parse_types(self.types_edit.text())
        if not count_only and not search_mod.has_condition(terms, exts):
            self.set_status("文件名和类型至少要填一个")
            return
        for root in roots:
            if not os.path.isdir(root):
                self.set_status("目录不存在：%s" % root)
                return

        self._save_state()
        self.model.clear()
        self._searched = True
        self._update_empty_hint()
        worker = SearchWorker(roots, terms, exts,
                              recursive=not self.layer_box.isChecked(),
                              include_hidden=self.hidden_box.isChecked(),
                              limit=RESULT_LIMIT,
                              count_only=count_only,
                              parent=self)
        worker.batch.connect(self._on_search_batch)
        worker.progress.connect(self._on_search_progress)
        worker.done.connect(self._on_search_done)
        self.search_worker = worker
        self.set_status("正在扫描 %d 个目录…" % len(roots))
        worker.start()
        self._update_buttons()

    def _cancel_search(self) -> None:
        if self.search_worker is not None:
            self.search_worker.cancel()
            self.set_status("正在停止…")

    def _on_search_batch(self, rows) -> None:
        self.model.append_rows(rows)
        self.set_status("已扫描 %s 个文件，命中 %d 条…"
                        % (self._scanned_hint, self.model.rowCount()))

    _scanned_hint = "0"

    def _on_search_progress(self, stats: dict) -> None:
        self._scanned_hint = "{:,}".format(stats.get("scanned_files", 0))
        self.set_status("已扫描 %s 个文件 / %s 个目录，命中 %d 条…"
                        % (self._scanned_hint,
                           "{:,}".format(stats.get("scanned_dirs", 0)),
                           self.model.rowCount()))

    def _on_search_done(self, stats: dict) -> None:
        self.search_worker = None
        if stats.get("error"):
            self.set_status("搜索失败：%s" % stats["error"])
            self._update_buttons()
            self.empty_hint.hide()
            return
        scanned = "{:,}".format(stats.get("scanned_files", 0))
        dirs = "{:,}".format(stats.get("scanned_dirs", 0))
        seconds = stats.get("elapsed_ms", 0) / 1000.0
        if stats.get("count_only"):
            self.set_status("这个范围有 %s 个文件 / %s 个目录（%.1f 秒）："
                            "填文件名或类型，点「搜索」" % (scanned, dirs, seconds))
        elif self.model.rowCount() == 0:
            self.set_status("扫了 %s 个文件 / %s 个目录，没找到匹配（%.1f 秒）"
                            % (scanned, dirs, seconds))
        else:
            self.set_status("扫描 %s 个文件 / %s 个目录，命中 %d 条（%.1f 秒）"
                            % (scanned, dirs, self.model.rowCount(), seconds))
        if stats.get("truncated"):
            self.set_status("结果超过 %d 条，已截断：缩小目录或补一个关键词/类型"
                            % RESULT_LIMIT)
        if stats.get("stopped"):
            self.set_status("已取消，共命中 %d 条" % self.model.rowCount())
        self._update_buttons()
        self._update_empty_hint()

    # ---------- 清空结果 ----------
    def _drop_results(self, status: str) -> None:
        if self.search_worker is not None:
            self.search_worker.cancel()
        self.model.clear()
        self._searched = False
        self.set_status(status)
        self._update_buttons()
        self._update_empty_hint()

    def _clear_results(self) -> None:
        if self.model.rowCount() == 0 and self.search_worker is None:
            return
        self._drop_results("已清空结果，改条件后重新搜索")

    def _on_dirs_changed(self) -> None:
        # 目录被清空 = 搜索范围没了：旧结果留着会被当成当前结果误删/误移，一起清掉
        if self.dirs_edit.text().strip():
            return
        if self.model.rowCount() == 0 and not self._searched and self.search_worker is None:
            return
        self._drop_results("已清空结果：先选择目录再搜索")

    # ---------- 空表提示 ----------
    def eventFilter(self, obj, event):
        # 事件过滤器装得比部分控件早，销毁期也可能再进来，所以都做存在性检查
        view = getattr(self, "view", None)
        if view is not None and obj is view.viewport() \
                and event.type() == QEvent.Type.Resize:
            self.empty_hint.setGeometry(view.viewport().rect())
        elif obj is getattr(self, "recent_menu", None) \
                and event.type() == QEvent.Type.ContextMenu:
            self._recent_menu_context(event.pos())
            return True
        return super().eventFilter(obj, event)

    def _update_empty_hint(self) -> None:
        if self.search_worker is not None or self.model.rowCount() > 0:
            self.empty_hint.hide()
            return
        self.empty_hint.setText("没有匹配的文件" if self._searched
                                else "把文件夹拖进来，填一个关键词或点类型预设")
        self.empty_hint.setGeometry(self.view.viewport().rect())
        self.empty_hint.show()

    # ---------- 最近目录 ----------
    def _recent_paths(self) -> list:
        return [str(p) for p in (self.settings.value("recent_dirs", [], list) or [])]

    def _recent_menu_context(self, pos) -> None:
        action = self.recent_menu.actionAt(pos)
        menu = QMenu(self.recent_menu)
        if action is not None and action.isEnabled():
            target = action.text()
            menu.addAction("从最近中移除这个目录").triggered.connect(
                lambda _=False, p=target: self._forget_recent(p))
            menu.addSeparator()
        menu.addAction("清空最近记录").triggered.connect(self._clear_recent)
        menu.exec(self.recent_menu.mapToGlobal(pos))

    def _forget_recent(self, path: str) -> None:
        recent = [p for p in self._recent_paths() if p != path]
        self.settings.setValue("recent_dirs", recent)
        self._refresh_recent()
        self.flash_status("已从最近中移除：%s" % path)

    def _clear_recent(self) -> None:
        self.settings.setValue("recent_dirs", [])
        self._refresh_recent()
        self.flash_status("已清空最近记录")

    # ---------- 导出清单 ----------
    def _export_results(self) -> None:
        rows = self.model.all_rows()
        if not rows:
            self.flash_status("没有可导出的结果")
            return
        base = (self.roots() or [os.path.expanduser("~")])[0]
        default = os.path.join(base, "FileMover_结果_%s.txt"
                               % time.strftime("%Y%m%d_%H%M"))
        path, _ = QFileDialog.getSaveFileName(self, "导出结果清单", default,
                                              "文本文件 (*.txt)")
        if not path:
            return
        try:
            self._write_export(path, rows)
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.flash_status("已导出 %d 条到 %s" % (len(rows), os.path.basename(path)))

    @staticmethod
    def _write_export(path: str, rows) -> None:
        lines = ["名称\t所在目录\t类型\t大小\t修改时间\t完整路径"]
        for row in rows:
            lines.append("\t".join([row["name"], row["dir"], file_type(row["name"]),
                                    human_size(row["size"]), human_time(row["mtime"]),
                                    row["path"]]))
        # 带 BOM，Excel 双击打开不乱码
        with open(path, "w", encoding="utf-8-sig", newline="\r\n") as fh:
            fh.write("\n".join(lines) + "\n")

    # ---------- 勾选 ----------
    def selected_paths(self) -> list:
        rows = sorted({index.row() for index in self.view.selectionModel().selectedRows()})
        return [self.model.full_path(row) for row in rows]

    def _invert_selection(self) -> None:
        selection = self.view.selectionModel()
        current = {index.row() for index in selection.selectedRows()}
        from PySide6.QtCore import QItemSelection, QItemSelectionModel
        selection.clearSelection()
        for row in range(self.model.rowCount()):
            if row not in current:
                index = self.model.index(row, 0)
                selection.select(index, QItemSelectionModel.SelectionFlag.Select
                                 | QItemSelectionModel.SelectionFlag.Rows)

    def _select_same_type(self) -> None:
        paths = self.selected_paths()
        if not paths:
            self.set_status("先选中一个文件，再点「只选同类型」")
            return
        ext = os.path.splitext(paths[0])[1].lower()
        from PySide6.QtCore import QItemSelectionModel
        selection = self.view.selectionModel()
        selection.clearSelection()
        for row, item in enumerate(self.model.all_rows()):
            if os.path.splitext(item["name"])[1].lower() == ext:
                selection.select(self.model.index(row, 0),
                                 QItemSelectionModel.SelectionFlag.Select
                                 | QItemSelectionModel.SelectionFlag.Rows)
        self.flash_status("已选中 %s 文件" % (ext or "无扩展名的"))

    # ---------- 排序 ----------
    def _on_header_clicked(self, column: int) -> None:
        if self.model.rowCount() == 0:
            return
        desc = self.model.sort_column() == column and not self.model.sort_desc()
        order = Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder
        selected = self.selected_paths()
        self.model.sort(column, order)
        header = self.view.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(column, order)
        self._restore_selection(selected)
        self.flash_status("按「%s」排序：%s（再点一次反向）"
                        % (HEADERS[column], "降序" if desc else "升序"))

    def _restore_selection(self, paths) -> None:
        if not paths:
            return
        from PySide6.QtCore import QItemSelectionModel
        wanted = set(paths)
        selection = self.view.selectionModel()
        selection.clearSelection()
        for row, item in enumerate(self.model.all_rows()):
            if item["path"] in wanted:
                selection.select(self.model.index(row, 0),
                                 QItemSelectionModel.SelectionFlag.Select
                                 | QItemSelectionModel.SelectionFlag.Rows)

    # ---------- 右键菜单 ----------
    def _show_context_menu(self, pos) -> None:
        index = self.view.indexAt(pos)
        if not index.isValid():
            return
        if index.row() not in self._selected_rows():
            self.view.selectRow(index.row())      # 右键点在未选中的行上：先选中它
        paths = [self.model.full_path(row) for row in self._selected_rows()]
        paths = [p for p in paths if p]
        if not paths:
            return
        idle = self.op_worker is None
        menu = QMenu(self)
        act_open = menu.addAction("打开文件")
        act_reveal = menu.addAction("在资源管理器中定位")
        menu.addSeparator()
        act_copy_path = menu.addAction("复制完整路径")
        act_copy_name = menu.addAction("复制文件名")
        menu.addSeparator()
        act_move = menu.addAction("移动到…")
        act_delete = menu.addAction("删除")
        act_move.setEnabled(idle)
        act_delete.setEnabled(idle)
        chosen = menu.exec(self.view.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_open:
            self._open_files(paths)
        elif chosen is act_reveal:
            self._reveal_in_explorer(paths[0])
        elif chosen is act_copy_path:
            self._copy_text("\n".join(paths))
        elif chosen is act_copy_name:
            self._copy_text("\n".join(os.path.basename(path) for path in paths))
        elif chosen is act_move:
            self._do_move()
        elif chosen is act_delete:
            self._do_delete()

    def _selected_rows(self) -> list:
        return sorted({index.row() for index in self.view.selectionModel().selectedRows()})

    def _open_files(self, paths) -> None:
        if len(paths) > OPEN_LIMIT:
            self.set_status("一次最多打开 %d 个文件，已打开前 %d 个"
                            % (OPEN_LIMIT, OPEN_LIMIT))
        opened = 0
        for path in paths[:OPEN_LIMIT]:
            try:
                os.startfile(path)  # type: ignore[attr-defined]
                opened += 1
            except OSError as exc:
                self.set_status("打开失败：%s（%s）" % (os.path.basename(path), exc))
                return
        if opened == 1 and len(paths) <= OPEN_LIMIT:
            self.set_status("已打开 %s" % os.path.basename(paths[0]))
        elif opened:
            self.flash_status("已打开 %d 个文件" % opened)

    def _reveal_in_explorer(self, path: str) -> None:
        if not os.path.exists(path):
            self.set_status("文件已不在了：%s" % path)
            return
        if not volume.reveal(path):
            self.set_status("定位失败：资源管理器没有响应")

    def _copy_text(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        lines = text.count("\n") + 1
        self.flash_status("已复制 %d 行" % lines, 2500)

    # ---------- 文件操作 ----------
    def _start_op(self, kind: str, paths=None, dest="") -> None:
        if self.op_worker is not None:
            return
        worker = OpWorker(kind, self.journal, paths, dest, parent=self)
        worker.progress.connect(self._on_op_progress)
        worker.conflict.connect(self._on_conflict)
        worker.done.connect(self._on_op_done)
        worker.failed.connect(self._on_op_failed)
        self.op_worker = worker
        self._op_kind = kind
        worker.start()
        self._update_buttons()

    def _do_move(self) -> None:
        paths = self.selected_paths()
        if not paths:
            self.set_status("先勾选要移动的文件")
            return
        start = self.last_dest or (self.roots()[0] if self.roots() else os.path.expanduser("~"))
        dest = QFileDialog.getExistingDirectory(self, "移动到哪个文件夹（%d 个文件）" % len(paths), start)
        if not dest:
            return
        self.last_dest = dest
        self.settings.setValue("last_dest", dest)
        self._start_op("move", paths, os.path.abspath(dest))

    def _do_delete(self) -> None:
        paths = self.selected_paths()
        if not paths:
            self.set_status("先勾选要删除的文件")
            return
        missing = sorted({volume.volume_root(p) for p in paths
                          if recycle.bin_state(volume.volume_root(p)) == recycle.STATE_NONE})
        box = QMessageBox(self)
        box.setWindowTitle("确认删除")
        box.setText("把选中的 %d 个文件移到回收站？" % len(paths))
        if missing:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setInformativeText(
                "这些盘没有可用回收站，文件会被永久删除、无法还原：\n%s\n\n"
                "其余文件会进回收站，可在资源管理器里还原。" % "\n".join(missing))
        else:
            box.setInformativeText("文件进系统回收站，可在资源管理器里还原；"
                                   "程序内的「撤销」只回退移动。")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        self._start_op("delete", paths)

    def _do_undo(self) -> None:
        if self.op_worker is not None:
            return
        self._start_op("undo")

    def _open_recycle_bin(self) -> None:
        try:
            subprocess.Popen(["explorer.exe", "shell:RecycleBinFolder"])
        except OSError as exc:
            self.set_status("打开回收站失败：%s" % exc)

    def _on_conflict(self, payload: dict) -> None:
        if self.op_worker is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("目标文件夹已有同名文件")
        box.setText("已存在：\n%s" % payload.get("dst", ""))
        box.setInformativeText("来源：\n%s" % payload.get("src", ""))
        overwrite = box.addButton("替换目标中的文件", QMessageBox.ButtonRole.DestructiveRole)
        skip = box.addButton("跳过此文件", QMessageBox.ButtonRole.AcceptRole)
        rename = box.addButton("保留两份（重命名）", QMessageBox.ButtonRole.ActionRole)
        box.addButton("取消整个操作", QMessageBox.ButtonRole.RejectRole)
        apply_box = QCheckBox("为所有当前项目执行此操作")
        box.setCheckBox(apply_box)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            choice = "overwrite"
        elif clicked is rename:
            choice = "rename"
        elif clicked is skip:
            choice = "skip"
        else:
            choice = "cancel"
        self.op_worker.answer(choice, apply_box.isChecked())

    def _on_op_progress(self, count: int) -> None:
        self.set_status("已处理 %d 个文件…" % count)

    def _on_op_done(self, result: dict) -> None:
        kind = getattr(self, "_op_kind", "")
        self.op_worker = None
        if kind == "undo":
            self.set_status(result.get("message", "已撤销"))
            self.model.clear()
            if self.roots() and search_mod.has_condition(
                    search_mod.parse_terms(self.terms_edit.text()),
                    search_mod.parse_types(self.types_edit.text())):
                self._start_search(False)
        elif kind == "delete":
            parts = ["送入回收站 %d" % result.get("ok", 0)]
            if result.get("bin_missing"):
                parts.append("其中 %d 个因该盘没有回收站被永久删除" % result["bin_missing"])
            if result.get("skipped"):
                parts.append("跳过 %d" % result["skipped"])
            if result.get("failed"):
                parts.append("失败 %d" % result["failed"])
            self.set_status("删除完成：%s" % "，".join(parts))
            gone = [item["src"] for item in result.get("items", [])
                    if item.get("status") == "ok"]
            if gone:                              # 删掉的行立刻从表里消失，不用重搜
                self.model.remove_paths(gone)
        else:
            parts = ["成功 %d" % result.get("ok", 0)]
            if result.get("skipped"):
                parts.append("跳过 %d" % result["skipped"])
            if result.get("failed"):
                parts.append("失败 %d" % result["failed"])
            if result.get("cancelled"):
                parts.append("已取消")
            self.set_status("移动完成：%s" % "，".join(parts))
            done = [item["src"] for item in result.get("items", [])
                    if item.get("status") == "ok"]
            if done:
                self.model.remove_paths(done)
        self._update_buttons()

    def _on_op_failed(self, message: str) -> None:
        self.op_worker = None
        self.set_status("操作失败：%s" % message)
        self._update_buttons()

    # ---------- 帮助 ----------
    def _show_help(self) -> None:
        dialog = self._help_dialog
        if dialog is not None:
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("FileMover 使用说明")
        dialog.resize(600, 560)
        text = QTextBrowser(dialog)
        text.setHtml(HELP_HTML)
        close = QPushButton("知道了", dialog)
        close.setFixedWidth(90)
        close.clicked.connect(dialog.accept)
        body = QVBoxLayout(dialog)
        body.addWidget(text, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        body.addLayout(row)
        dialog.finished.connect(self._on_help_closed)
        self._help_dialog = dialog
        dialog.show()

    def _on_help_closed(self, _result) -> None:
        dialog = self._help_dialog
        self._help_dialog = None
        if dialog is not None:
            dialog.deleteLater()

    # ---------- 杂项 ----------
    def _reveal_from_index(self, index) -> None:
        """双击：打开所在文件夹并锁定该文件。"""
        path = self.model.full_path(index.row())
        if path:
            self._reveal_in_explorer(path)

    def closeEvent(self, event) -> None:
        self._save_state()
        if self.search_worker is not None:
            self.search_worker.cancel()
            self.search_worker.wait(2000)
        if self.op_worker is not None:
            self.op_worker.cancel()
            if self.op_worker.isRunning():
                self.op_worker.answer("cancel", True)
            self.op_worker.wait(2000)
        super().closeEvent(event)
