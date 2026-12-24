"""PySide6 application bootstrap for QuizzHub."""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from .config import SERVER_HOST, SERVER_PORT
from .services.tcp_api_service import TcpApiService
from .ui.design import APP_QSS
from .ui.live_main_window import LiveMainWindow


def run() -> None:
    application = QApplication(sys.argv)
    application.setStyleSheet(APP_QSS)
    pixmap = QPixmap(420, 220)
    pixmap.fill(QColor("#102a43"))
    splash = QSplashScreen(pixmap)
    splash.showMessage("QuizzHub\nĐang kết nối TCP…", 0x84, QColor("white"))
    splash.show()

    service = TcpApiService(SERVER_HOST, SERVER_PORT)
    application.aboutToQuit.connect(service.close)
    window = LiveMainWindow(service)
    QTimer.singleShot(500, lambda: (window.show(), splash.finish(window)))
    sys.exit(application.exec())
