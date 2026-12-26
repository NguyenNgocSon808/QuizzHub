"""Main desktop window shell for QuizzHub."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_TITLE, WINDOW_MIN_HEIGHT, WINDOW_MIN_WIDTH
from ..services.tcp_api_service import TcpApiService
from .auth_pages import LiveAuthPage, LiveDashboardPage, LiveUser
from .widgets import UserAvatar
from .question_bank import QuestionBankPage


class LiveMainWindow(QMainWindow):
    """Desktop shell managing login, logout, and workspace navigation."""

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self.user: LiveUser | None = None
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self.resize(1240, 820)

        self.root = QStackedWidget()
        self.root.setObjectName("root")
        self.setCentralWidget(self.root)

        self.auth = LiveAuthPage(service)
        self.auth.authenticated.connect(self._on_authenticated)
        self.root.addWidget(self.auth)

    def _on_authenticated(self, user: LiveUser) -> None:
        self.user = user
        if self.root.count() > 1:
            old = self.root.widget(1)
            self.root.removeWidget(old)
            old.deleteLater()

        workspace = QWidget()
        workspace.setObjectName("workspace")
        layout = QHBoxLayout(workspace)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar(user))

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(24, 20, 24, 20)
        main_layout.setSpacing(14)
        main_layout.addWidget(self._topbar(user))

        self.pages = QStackedWidget()
        self.dashboard = LiveDashboardPage(self.service, user)
        self.dashboard.logged_out.connect(self._on_logged_out)
        self.page_map: dict[str, QWidget] = {"dashboard": self.dashboard}
        if user.role == "ADMIN":
            self.page_map["questions"] = QuestionBankPage(self.service)
        for page in self.page_map.values():
            self.pages.addWidget(page)

        main_layout.addWidget(self.pages, 1)
        layout.addWidget(main, 1)
        self.root.addWidget(workspace)
        self.root.setCurrentWidget(workspace)
        self.show_page("dashboard")

    def _sidebar(self, user: LiveUser) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(235)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 16)

        brand = QLabel("◈  QuizzHub")
        brand.setObjectName("brand")
        layout.addWidget(brand)
        layout.addSpacing(24)

        self.identity = QLabel(f"{user.label}\n@{user.username} · {user.role}")
        self.identity.setObjectName("sideUser")
        self.identity.setWordWrap(True)
        layout.addWidget(self.identity)
        layout.addSpacing(16)

        self.nav_buttons: dict[str, QPushButton] = {}
        nav_items = [("dashboard", "⌂  Tổng quan")]
        if user.role == "ADMIN":
            nav_items.append(("questions", "Ngân hàng câu hỏi"))
        for key, text in nav_items:
            button = QPushButton(text)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, target=key: self.show_page(target))
            layout.addWidget(button)
            self.nav_buttons[key] = button

        layout.addStretch()
        note = QLabel("TCP/NDJSON · C Gateway")
        note.setObjectName("caption")
        note.setWordWrap(True)
        layout.addWidget(note)
        return sidebar

    def _topbar(self, user: LiveUser) -> QFrame:
        topbar = QFrame()
        topbar.setObjectName("topbar")
        layout = QHBoxLayout(topbar)
        layout.setContentsMargins(14, 8, 14, 8)
        self.page_title = QLabel("Tổng quan")
        self.page_title.setObjectName("sectionTitle")
        layout.addWidget(self.page_title)
        layout.addStretch()
        self.topbar_avatar = UserAvatar(user.label, 34)
        layout.addWidget(self.topbar_avatar)
        self.topbar_identity = QLabel(f"{user.label}\n@{user.username} · {user.role}")
        self.topbar_identity.setObjectName("caption")
        layout.addWidget(self.topbar_identity)
        return topbar

    def show_page(self, key: str) -> None:
        page = self.page_map.get(key)
        if page is None:
            return
        self.pages.setCurrentWidget(page)
        titles = {"dashboard": "Tổng quan"}
        titles["questions"] = "Ngân hàng câu hỏi"
        if isinstance(page, QuestionBankPage):
            page.refresh()
        self.page_title.setText(titles.get(key, "QuizzHub"))
        for nav_key, button in self.nav_buttons.items():
            button.setChecked(nav_key == key)

    def _on_logged_out(self) -> None:
        self.user = None
        self.root.setCurrentWidget(self.auth)
        self.auth.login_password.clear()
        if self.root.count() > 1:
            old = self.root.widget(1)
            self.root.removeWidget(old)
            old.deleteLater()

    def closeEvent(self, event: object) -> None:  # type: ignore[override]
        self.service.close()
        super().closeEvent(event)  # type: ignore[arg-type]
