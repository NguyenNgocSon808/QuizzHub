"""PySide6 application bootstrap for QuizzHub."""

from __future__ import annotations

import sys

from PySide6.QtCore import QLocale, QTimer
from PySide6.QtGui import QColor, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from .config import SERVER_HOST, SERVER_PORT
from .services.tcp_api_service import TcpApiService
from .ui.design import APP_QSS
from .ui.live_main_window import LiveMainWindow
from .ui.translations import VietnameseTranslator


def run() -> None:
    application = QApplication(sys.argv)
    QLocale.setDefault(QLocale("vi_VN"))
    translator = VietnameseTranslator(application)
    application.installTranslator(translator)
    application.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "#F8FAFC"), (QPalette.WindowText, "#0F172A"),
        (QPalette.Base, "#FFFFFF"), (QPalette.AlternateBase, "#F8FAFC"),
        (QPalette.Text, "#0F172A"), (QPalette.Button, "#FFFFFF"),
        (QPalette.ButtonText, "#0F172A"), (QPalette.Highlight, "#DBEAFE"),
        (QPalette.HighlightedText, "#1E3A8A"),
    ):
        palette.setColor(role, QColor(color))
    application.setPalette(palette)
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
