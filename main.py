# -*- coding: utf-8 -*-
"""FileMover 入口：python main.py"""

from __future__ import annotations

import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui import theme

APP_ID = "FileMover.App"


def resource_path(name: str) -> str:
    """打包后资源在 _MEIPASS 里，源码运行时在项目根目录。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def _set_taskbar_identity() -> None:
    """让任务栏用程序自己的图标而不是 python.exe 的。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass


def main() -> int:
    _set_taskbar_identity()
    app = QApplication(sys.argv)
    app.setApplicationName("FileMover")
    app.setOrganizationName("FileMover")
    theme.apply(app)
    icon = resource_path("FileMover.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
