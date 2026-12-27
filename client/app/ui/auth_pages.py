"""Server-backed authentication and dashboard shell pages for QuizzHub."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import SERVER_HOST, SERVER_PORT
from ..services.tcp_api_service import TcpApiService
from ..user_messages import value_label
from .widgets import MetricCard, PrimaryButton, SecondaryButton


@dataclass(frozen=True)
class LiveUser:
    id: int
    username: str
    role: str
    created_at: str = ""
    display_name: str = ""

    @property
    def label(self) -> str:
        return self.display_name.strip() or self.username

    @classmethod
    def from_wire(cls, value: object) -> "LiveUser":
        if not isinstance(value, dict):
            raise ValueError("Chưa nhận được thông tin tài khoản. Vui lòng đăng nhập lại.")
        user_id = value.get("id")
        username = value.get("username")
        role = value.get("role")
        if not isinstance(user_id, int) or not isinstance(username, str) or not isinstance(role, str):
            raise ValueError("Thông tin tài khoản nhận được chưa hợp lệ. Vui lòng đăng nhập lại.")
        created_at = value.get("created_at", "")
        display_name = value.get("display_name", "")
        return cls(
            user_id,
            username,
            role,
            created_at if isinstance(created_at, str) else "",
            display_name.strip() if isinstance(display_name, str) else "",
        )


def _response_data(response: object) -> dict[str, Any]:
    if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
        raise ValueError("Dữ liệu nhận được chưa hợp lệ. Vui lòng thử lại.")
    return response["data"]


class LiveAuthPage(QWidget):
    """Login and registration screen connected to the TCP server."""

    authenticated = Signal(object)

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self._pending: dict[str, str] = {}
        self.stack = QStackedWidget()
        self.stack.addWidget(self._login_form())
        self.stack.addWidget(self._register_form())

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._brand_panel(), 5)
        form_area = QWidget()
        form_layout = QVBoxLayout(form_area)
        form_layout.setContentsMargins(72, 42, 72, 42)
        form_layout.addStretch()
        form_layout.addWidget(self.stack)
        form_layout.addStretch()
        outer.addWidget(form_area, 6)

        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def _brand_panel(self) -> QFrame:
        panel = QFrame()
        panel.setStyleSheet("background:#0F2742;")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(54, 48, 54, 48)
        mark = QLabel("Q")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(42, 42)
        mark.setStyleSheet(
            "background:#2563EB;color:white;border-radius:11px;font-size:20px;font-weight:700;"
        )
        layout.addWidget(mark)
        layout.addStretch()
        title = QLabel("QuizzHub")
        title.setStyleSheet("color:white;font-size:34px;font-weight:700;")
        layout.addWidget(title)
        copy = QLabel("Học và thi trắc nghiệm trực tuyến\nĐăng nhập để tham gia phòng thi và quản lý bài làm.")
        copy.setStyleSheet("color:#BFD4EA;font-size:16px;")
        copy.setWordWrap(True)
        layout.addWidget(copy)
        layout.addSpacing(22)
        facts = QLabel(
            "✓  Tham gia phòng thi cùng mọi người\n"
            "✓  Luyện tập theo chủ đề và độ khó\n"
            "✓  Theo dõi kết quả và tiến bộ học tập"
        )
        facts.setStyleSheet("color:#D7E5F3;line-height:1.8;")
        layout.addWidget(facts)
        layout.addStretch()
        host = getattr(self.service, "host", SERVER_HOST)
        port = getattr(self.service, "port", SERVER_PORT)
        self.endpoint_caption = QLabel(f"Máy chủ: {host}:{port}")
        self.endpoint_caption.setStyleSheet("color:#8CA8C1;font-size:12px;")
        layout.addWidget(self.endpoint_caption)
        return panel

    @staticmethod
    def _form_shell(title: str, detail: str) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("sectionCard")
        frame.setMaximumWidth(480)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        description = QLabel(detail)
        description.setObjectName("subtle")
        description.setWordWrap(True)
        layout.addWidget(description)
        return frame, layout

    @staticmethod
    def _notice_label() -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        label.setStyleSheet("color:#DC2626;font-size:12px;")
        return label

    def _apply_endpoint(self) -> bool:
        if not hasattr(self.service, "set_endpoint"):
            return True
        host = self.server_host.text().strip()
        port_text = self.server_port.text().strip()
        try:
            port = int(port_text)
            self.service.set_endpoint(host, port)
        except ValueError:
            self._set_login_error("Địa chỉ máy chủ hoặc cổng kết nối chưa hợp lệ. Cổng cần là số từ 1 đến 65535.")
            return False
        self.endpoint_caption.setText(f"Máy chủ: {host}:{port}")
        return True

    def _set_login_error(self, message: str) -> None:
        self.login_notice.setStyleSheet("color:#DC2626;font-size:12px;")
        self.login_notice.setText(message)

    def _set_login_success(self, message: str) -> None:
        self.login_notice.setStyleSheet("color:#16A34A;font-size:12px;")
        self.login_notice.setText(message)

    def _switch_form(self, index: int) -> None:
        self.login_notice.clear()
        self.register_notice.clear()
        self.stack.setCurrentIndex(index)

    def _login_form(self) -> QWidget:
        frame, layout = self._form_shell("Chào mừng trở lại", "Đăng nhập để tiếp tục học tập và tham gia phòng thi.")
        form = QFormLayout()
        self.login_username = QLineEdit()
        self.login_username.setPlaceholderText("Tên đăng nhập")
        self.login_password = QLineEdit()
        self.login_password.setPlaceholderText("Mật khẩu")
        self.login_password.setEchoMode(QLineEdit.Password)
        endpoint_row = QHBoxLayout()
        endpoint_row.setSpacing(8)
        self.server_host = QLineEdit(str(getattr(self.service, "host", SERVER_HOST)))
        self.server_host.setPlaceholderText("Địa chỉ máy chủ (vd: 127.0.0.1)")
        self.server_port = QLineEdit(str(getattr(self.service, "port", SERVER_PORT)))
        self.server_port.setPlaceholderText("Cổng")
        self.server_port.setFixedWidth(84)
        endpoint_row.addWidget(self.server_host, 1)
        endpoint_row.addWidget(self.server_port)
        form.addRow("Máy chủ", endpoint_row)
        form.addRow("Tên đăng nhập", self.login_username)
        form.addRow("Mật khẩu", self.login_password)
        layout.addLayout(form)
        self.login_notice = self._notice_label()
        layout.addWidget(self.login_notice)
        self.login_button = PrimaryButton("Đăng nhập")
        self.login_button.clicked.connect(self._login)
        self.login_password.returnPressed.connect(self._login)
        layout.addWidget(self.login_button)
        switch = SecondaryButton("Chưa có tài khoản? Đăng ký")
        switch.clicked.connect(lambda: self._switch_form(1))
        layout.addWidget(switch)
        return frame

    def _register_form(self) -> QWidget:
        frame, layout = self._form_shell(
            "Tạo tài khoản",
            "Tạo tài khoản để luyện tập, tham gia thi hoặc quản lý phòng thi.",
        )
        form = QFormLayout()
        self.register_username = QLineEdit()
        self.register_username.setPlaceholderText("3–32 ký tự: chữ, số, _, -, .")
        self.register_password = QLineEdit()
        self.register_password.setPlaceholderText("Ít nhất 8 ký tự")
        self.register_password.setEchoMode(QLineEdit.Password)
        self.register_confirm = QLineEdit()
        self.register_confirm.setPlaceholderText("Nhập lại mật khẩu")
        self.register_confirm.setEchoMode(QLineEdit.Password)
        self.register_role = QComboBox()
        self.register_role.addItem("Thí sinh", "STUDENT")
        self.register_role.addItem("Chủ phòng", "HOST")
        self.register_role.addItem("Quản trị viên", "ADMIN")
        form.addRow("Tên đăng nhập", self.register_username)
        form.addRow("Mật khẩu", self.register_password)
        form.addRow("Xác nhận", self.register_confirm)
        form.addRow("Vai trò", self.register_role)
        layout.addLayout(form)
        self.register_notice = self._notice_label()
        layout.addWidget(self.register_notice)
        self.register_button = PrimaryButton("Tạo tài khoản")
        self.register_button.clicked.connect(self._register)
        self.register_confirm.returnPressed.connect(self._register)
        layout.addWidget(self.register_button)
        back = SecondaryButton("← Quay về đăng nhập")
        back.clicked.connect(lambda: self._switch_form(0))
        layout.addWidget(back)
        return frame

    def _login(self) -> None:
        if not self._apply_endpoint():
            return
        username = self.login_username.text().strip()
        password = self.login_password.text()
        if not username or not password:
            self._set_login_error("Vui lòng nhập tên đăng nhập và mật khẩu.")
            return
        self.login_notice.clear()
        self.login_button.setEnabled(False)
        self.login_button.setText("Đang đăng nhập…")
        request_id = self.service.login(username, password)
        self._pending[request_id] = "login"

    def _register(self) -> None:
        if not self._apply_endpoint():
            self.register_notice.setText("Địa chỉ máy chủ hoặc cổng kết nối chưa hợp lệ. Vui lòng quay lại màn đăng nhập để chỉnh.")
            return
        username = self.register_username.text().strip()
        password = self.register_password.text()
        if not username or not password:
            self.register_notice.setText("Vui lòng nhập tên đăng nhập và mật khẩu.")
            return
        if password != self.register_confirm.text():
            self.register_notice.setText("Xác nhận mật khẩu chưa khớp.")
            return
        self.register_notice.clear()
        self.register_button.setEnabled(False)
        self.register_button.setText("Đang tạo tài khoản…")
        request_id = self.service.register(username, password, str(self.register_role.currentData()))
        self._pending[request_id] = "register"

    def _on_success(self, request_id: str, response: object) -> None:
        action = self._pending.pop(request_id, None)
        if action == "register":
            self.register_button.setEnabled(True)
            self.register_button.setText("Tạo tài khoản")
            self.stack.setCurrentIndex(0)
            self.login_username.setText(self.register_username.text().strip())
            self.login_password.clear()
            self._set_login_success("Đăng ký thành công. Hãy đăng nhập.")
        elif action == "login":
            self.login_button.setEnabled(True)
            self.login_button.setText("Đăng nhập")
            try:
                user = LiveUser.from_wire(_response_data(response).get("user"))
            except ValueError as error:
                self._set_login_error(str(error))
                return
            self.login_notice.clear()
            self.authenticated.emit(user)

    def _on_failure(self, request_id: str, message: str) -> None:
        action = self._pending.pop(request_id, None)
        if action == "register":
            self.register_button.setEnabled(True)
            self.register_button.setText("Tạo tài khoản")
            self.register_notice.setText(message)
        elif action == "login":
            self.login_button.setEnabled(True)
            self.login_button.setText("Đăng nhập")
            self._set_login_error(message)


class LiveDashboardPage(QWidget):
    """Overview shell displaying current TCP session and account logout."""

    resume_exam = Signal(int)
    logged_out = Signal()

    def __init__(self, service: TcpApiService, user: LiveUser) -> None:
        super().__init__()
        self.service = service
        self.user = user
        self._pending_logout: str | None = None
        self._pending_stats: str | None = None
        self._active_room_id: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(16)

        hero = QFrame()
        hero.setObjectName("heroCard")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(24, 22, 24, 22)
        self.greeting = QLabel(f"Xin chào, {user.label}!")
        self.greeting.setObjectName("pageTitle")
        hero_layout.addWidget(self.greeting)
        copy = QLabel("Tổng quan hoạt động học tập")
        copy.setObjectName("subtle")
        copy.setWordWrap(True)
        hero_layout.addWidget(copy)
        root.addWidget(hero)

        self.resume_card = QFrame()
        self.resume_card.setObjectName("resumeCard")
        self.resume_card.setStyleSheet(
            "QFrame#resumeCard{background:#FEF3C7;border:1px solid #F59E0B;border-radius:12px;}"
        )
        resume_layout = QHBoxLayout(self.resume_card)
        resume_layout.setContentsMargins(18, 14, 18, 14)
        self.resume_label = QLabel()
        self.resume_label.setWordWrap(True)
        self.resume_label.setStyleSheet("color:#92400E;font-weight:600;")
        resume_layout.addWidget(self.resume_label, 1)
        self.resume_button = PrimaryButton("Tiếp tục làm bài")
        self.resume_button.clicked.connect(
            lambda: self._active_room_id > 0 and self.resume_exam.emit(self._active_room_id)
        )
        resume_layout.addWidget(self.resume_button)
        self.resume_card.hide()
        root.addWidget(self.resume_card)

        metrics = QHBoxLayout()
        self.metric_attempts = MetricCard("Bài hoàn thành", "0")
        self.metric_average = MetricCard("Điểm trung bình", "0.00/10")
        self.metric_accuracy = MetricCard("Tỷ lệ đúng", "0%")
        for metric in (self.metric_attempts, self.metric_average, self.metric_accuracy):
            metrics.addWidget(metric)
        root.addLayout(metrics)
        self.stats_notice = QLabel()
        self.stats_notice.setObjectName("subtle")
        root.addWidget(self.stats_notice)

        session_card = QFrame()
        session_card.setObjectName("sectionCard")
        session_layout = QVBoxLayout(session_card)
        session_layout.setContentsMargins(18, 16, 18, 16)
        session_layout.addWidget(QLabel("Phiên hiện tại", objectName="sectionTitle"))
        host = getattr(service, "host", SERVER_HOST)
        port = getattr(service, "port", SERVER_PORT)
        self.session_label = QLabel(
            f"Tên hiển thị: {user.label} · Tài khoản: @{user.username} · Vai trò: {value_label(user.role)} · Máy chủ: {host}:{port}"
        )
        self.session_label.setObjectName("subtle")
        self.session_label.setWordWrap(True)
        session_layout.addWidget(self.session_label)
        root.addWidget(session_card)

        action_card = QFrame()
        action_card.setObjectName("sectionCard")
        actions = QVBoxLayout(action_card)
        actions.setContentsMargins(18, 16, 18, 16)
        actions.addWidget(QLabel("Thao tác tài khoản", objectName="sectionTitle"))
        self.logout_button = SecondaryButton("Đăng xuất")
        self.logout_button.clicked.connect(self._logout)
        actions.addWidget(self.logout_button, alignment=Qt.AlignLeft)
        root.addWidget(action_card)
        root.addStretch()

        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def refresh(self):
        self._pending_stats = self.service.get_my_stats()
        self.stats_notice.setText("Đang tải thống kê...")

    def set_active_exam(self, exam: dict[str, Any] | None) -> None:
        if not isinstance(exam, dict) or not isinstance(exam.get("room_id"), int):
            self._active_room_id = 0
            self.resume_card.hide()
            return
        self._active_room_id = exam["room_id"]
        name = str(exam.get("room_name") or f"Phòng #{self._active_room_id}")
        saved_count = (
            len(exam.get("saved_answers") or [])
            if isinstance(exam.get("saved_answers"), list)
            else 0
        )
        total_count = (
            len(exam.get("questions") or [])
            if isinstance(exam.get("questions"), list)
            else 0
        )
        self.resume_label.setText(
            f'Bạn đang có bài thi chưa nộp: "{name}" (đã lưu {saved_count}/{total_count} câu).'
        )
        self.resume_card.show()

    def set_display_name(self, name: str) -> None:
        clean = name.strip() or self.user.username
        self.greeting.setText(f"Xin chào, {clean}!")
        host = getattr(self.service, "host", SERVER_HOST)
        port = getattr(self.service, "port", SERVER_PORT)
        self.session_label.setText(
            f"Tên hiển thị: {clean} - Tài khoản: @{self.user.username} - {value_label(self.user.role)} - Máy chủ: {host}:{port}"
        )

    def _logout(self) -> None:
        self.logout_button.setEnabled(False)
        self.logout_button.setText("Đang đăng xuất…")
        self._pending_logout = self.service.logout()

    def _on_success(self, request_id: str, _response: object) -> None:
        if request_id == self._pending_stats:
            self._pending_stats = None
            try:
                data = _response_data(_response)
                self.metric_attempts.set_value(str(data["attempts"]))
                self.metric_average.set_value(f"{data['average_score']:.2f}/10")
                self.metric_accuracy.set_value(f"{data['accuracy_percent']:.1f}%")
                self.stats_notice.clear()
            except (ValueError, KeyError, TypeError):
                self.stats_notice.setText("Thống kê không hợp lệ")
            return
        if request_id == self._pending_logout:
            self._pending_logout = None
            self.logged_out.emit()

    def _on_failure(self, request_id: str, message: str) -> None:
        if request_id == self._pending_stats:
            self._pending_stats = None
            self.stats_notice.setText(message)
            return
        if request_id == self._pending_logout:
            self._pending_logout = None
            self.logout_button.setEnabled(True)
            self.logout_button.setText("Đăng xuất")
            QMessageBox.warning(self, "Không thể đăng xuất", message)
