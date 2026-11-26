# -*- coding: utf-8 -*-
"""界面主题：一套浅色样式表（Qt 样式表，纯内置能力，无外部依赖）。"""

from PySide6.QtGui import QFont

ACCENT = "#2563EB"          # 主色，换一行就能改整体色调
ACCENT_HOVER = "#1D4ED8"
ACCENT_PRESSED = "#1E40AF"
ACCENT_DISABLED = "#A9C1F5"

TEXT = "#1F2937"
TEXT_SOFT = "#374151"
MUTED = "#6B7280"
BORDER = "#D7DCE3"
BORDER_SOFT = "#E5E7EB"
PANEL = "#F8FAFC"
SURFACE = "#FFFFFF"
HOVER = "#F5F7FA"
SELECT = "#CFE1FD"
SELECT_BLUR = "#E7EEFB"
DANGER = "#DC2626"

def apply(app) -> None:
    """把主题装到 QApplication 上；入口和 UI 自检都走这里。"""
    app.setStyle("Fusion")                      # QSS 在 Fusion 下表现最一致
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(STYLE)


STYLE = """
QWidget { color: %(text)s; }
QDialog, QWidget#root { background: %(surface)s; }

/* ---------- 条件区卡片 ---------- */
QFrame#condPanel {
    background: %(panel)s;
    border: 1px solid #EDF1F6;
    border-radius: 8px;
}
QLabel { background: transparent; color: %(text_soft)s; }

/* ---------- 输入框 ---------- */
QLineEdit {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #CFE0FD;
    selection-color: %(text)s;
}
QLineEdit:hover { border-color: #B9C1CC; }
QLineEdit:focus { border: 1px solid %(accent)s; }

/* ---------- 按钮 ---------- */
QPushButton, QToolButton {
    background: %(surface)s;
    border: 1px solid %(border)s;
    border-radius: 6px;
    padding: 5px 12px;
    color: %(text_soft)s;
}
QPushButton:hover, QToolButton:hover { background: %(hover)s; border-color: #B9C1CC; }
QPushButton:pressed, QToolButton:pressed { background: #EEF2F7; }
QPushButton:disabled, QToolButton:disabled {
    color: #A7ADB5; background: #FAFBFC; border-color: #E8EBEF;
}
QToolButton::menu-indicator { image: none; width: 0px; }

QPushButton#primary {
    background: %(accent)s; border: 1px solid %(accent)s;
    color: #FFFFFF; font-weight: 600;
}
QPushButton#primary:hover { background: %(accent_hover)s; border-color: %(accent_hover)s; }
QPushButton#primary:pressed { background: %(accent_pressed)s; border-color: %(accent_pressed)s; }
QPushButton#primary:disabled {
    background: %(accent_disabled)s; border-color: %(accent_disabled)s; color: #FFFFFF;
}

QPushButton#secondary { color: %(accent)s; border: 1px solid #BFD3FA; }
QPushButton#secondary:hover { background: #EFF5FF; border-color: #A9C4F7; }
QPushButton#secondary:disabled { color: #A7ADB5; border-color: #E8EBEF; background: #FAFBFC; }

QPushButton#danger { color: %(danger)s; border: 1px solid #F1C4C4; }
QPushButton#danger:hover { background: #FDF3F3; border-color: #E9AFAF; }
QPushButton#danger:disabled { color: #A7ADB5; border-color: #E8EBEF; background: #FAFBFC; }

/* ---------- 复选 ---------- */
QCheckBox { spacing: 6px; color: %(text_soft)s; }

/* ---------- 结果表 ---------- */
QTableView {
    background: %(surface)s;
    alternate-background-color: #F7F9FC;
    border: 1px solid %(border_soft)s;
    border-radius: 8px;
    gridline-color: transparent;
    selection-background-color: %(select)s;
    selection-color: %(text)s;
    outline: 0;
}
QTableView::item { padding: 0 8px; border-bottom: 1px solid #F2F4F7; }
QTableView::item:hover { background: %(hover)s; }
QTableView::item:selected { background: %(select)s; color: %(text)s; }
/* 失焦态的选中行不写在 QSS 里，交给 ui/model.py 的 RowDelegate 画 */
QLabel#emptyHint { color: #9AA3AF; background: transparent; }
QFrame#actionBar { background: %(panel)s; border: 1px solid #EDF1F6; border-radius: 8px; }
QFrame#vsep { background: #E1E6EC; border: 0px; border-radius: 0px; }

QHeaderView::section {
    background: #F7F9FB;
    color: #4B5563;
    border: 0px;
    border-bottom: 1px solid %(border_soft)s;
    border-right: 1px solid #F1F4F8;
    padding: 6px 8px;
    font-weight: 600;
}
QHeaderView::section:hover { background: #EEF2F7; }
QTableCornerButton::section { background: #F7F9FB; border: 0px; }

/* ---------- 滚动条 ---------- */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #CDD4DC; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #B3BCC7; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #CDD4DC; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: #B3BCC7; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- 菜单 ---------- */
QMenu {
    background: %(surface)s; border: 1px solid %(border_soft)s;
    border-radius: 6px; padding: 4px;
}
QMenu::item { padding: 6px 20px 6px 16px; border-radius: 4px; }
QMenu::item:selected { background: #EFF5FF; color: %(text)s; }
QMenu::item:disabled { color: #A7ADB5; }
QMenu::separator { height: 1px; background: #EEF1F5; margin: 4px 8px; }

/* ---------- 帮助窗口 ---------- */
QTextBrowser {
    border: 1px solid %(border_soft)s; border-radius: 6px;
    background: %(surface)s; padding: 8px;
}

/* ---------- 状态行 ---------- */
QLabel#statusLine { color: %(muted)s; padding: 2px 2px 0px 2px; }

/* ---------- 输入框里的清除按钮 ----------
   它是 QLineEdit 内部的 QToolButton，会继承上面全局按钮的内边距、最小高度，
   结果 ✕ 被挤到格子右下角。放在样式表最后，覆盖前面的按钮规则。 */
QLineEdit QToolButton {
    border: 0px; background: transparent; padding: 0px; margin: 0px;
    min-width: 0px; max-width: 22px; min-height: 18px; max-height: 18px;
}
QLineEdit QToolButton:hover { background: #E9EEF5; border-radius: 9px; }
""" % {
    "accent": ACCENT, "accent_hover": ACCENT_HOVER, "accent_pressed": ACCENT_PRESSED,
    "accent_disabled": ACCENT_DISABLED, "text": TEXT, "text_soft": TEXT_SOFT,
    "muted": MUTED, "border": BORDER, "border_soft": BORDER_SOFT,
    "panel": PANEL, "surface": SURFACE, "hover": HOVER, "select": SELECT,
    "select_blur": SELECT_BLUR,
    "danger": DANGER,
}
