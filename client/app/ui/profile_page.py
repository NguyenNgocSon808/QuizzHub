"""Profile and achievement page for the desktop workspace."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..services.tcp_api_service import TcpApiService
from ..user_messages import value_label
from .auth_pages import LiveUser, _response_data
from .widgets import PrimaryButton, SecondaryButton, show_toast


class LiveProfilePage(QWidget):
    profile_updated = Signal(object)

    def __init__(self, service: TcpApiService, user: LiveUser) -> None:
        super().__init__()
        self.service = service
        self.user = user
        self._pending: dict[str, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        title = QLabel("Hồ sơ")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        card = QFrame()
        card.setObjectName("sectionCard")
        form = QFormLayout(card)
        self.username = QLabel(user.username)
        self.role = QLabel(value_label(user.role))
        self.display_name = QLineEdit(user.label)
        self.current_password = QLineEdit()
        self.current_password.setEchoMode(QLineEdit.Password)
        self.current_password.setPlaceholderText("Chỉ cần khi đổi mật khẩu")
        self.new_password = QLineEdit()
        self.new_password.setEchoMode(QLineEdit.Password)
        self.new_password.setPlaceholderText("Ít nhất 8 ký tự")
        form.addRow("Tên đăng nhập", self.username)
        form.addRow("Vai trò", self.role)
        form.addRow("Tên hiển thị", self.display_name)
        form.addRow("Mật khẩu hiện tại", self.current_password)
        form.addRow("Mật khẩu mới", self.new_password)
        root.addWidget(card)
        self.achievements = QLabel("Đang tải thành tích…")
        self.achievements.setWordWrap(True)
        root.addWidget(QLabel("Thành tích", objectName="sectionTitle"))
        root.addWidget(self.achievements)
        self.notice = QLabel()
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        actions = QHBoxLayout()
        refresh = SecondaryButton("Tải lại")
        refresh.clicked.connect(self.refresh)
        save = PrimaryButton("Lưu thay đổi")
        save.clicked.connect(self._save)
        actions.addWidget(refresh)
        actions.addWidget(save)
        actions.addStretch()
        root.addLayout(actions)
        root.addStretch()
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def refresh(self) -> None:
        self._pending = {key: value for key, value in self._pending.items() if value not in ("profile", "stats")}
        self._pending[self.service.get_my_profile()] = "profile"
        self._pending[self.service.get_my_stats()] = "stats"
        self.achievements.setText("Đang tải thành tích…")
        self.notice.setText("Đang tải hồ sơ…")

    def _save(self) -> None:
        display_name = self.display_name.text().strip()
        current_password = self.current_password.text()
        new_password = self.new_password.text()
        if not display_name:
            self.notice.setText("Tên hiển thị không được để trống.")
            return
        if bool(current_password) != bool(new_password):
            self.notice.setText("Nhập cả mật khẩu hiện tại và mật khẩu mới để đổi mật khẩu.")
            return
        request_id = self.service.update_my_profile(
            display_name=display_name,
            current_password=current_password or None,
            new_password=new_password or None,
        )
        self._pending[request_id] = "update"
        self.notice.setText("Đang lưu hồ sơ…")

    def _on_success(self, request_id: str, response: object) -> None:
        action = self._pending.pop(request_id, None)
        if action is None:
            return
        try:
            data = _response_data(response)
            if action == "stats":
                attempts = data.get("attempts")
                streak = data.get("streak_days")
                if type(attempts) is not int or attempts < 0 or type(streak) is not int or streak < 0:
                    raise ValueError("Dữ liệu thành tích nhận được chưa hợp lệ. Vui lòng tải lại.")
                badges = []
                if attempts >= 5:
                    badges.append("Hoàn thành 5 bài")
                if streak >= 5:
                    badges.append("Học 5 ngày liên tiếp")
                self.achievements.setText(" • ".join(badges) if badges else "Chưa có thành tích. Hoàn thành 5 bài để nhận thành tích đầu tiên.")
                return
            raw_user = data.get("user")
            if not isinstance(raw_user, dict):
                raise ValueError("Dữ liệu hồ sơ nhận được chưa hợp lệ. Vui lòng tải lại.")
            display_name = raw_user.get("display_name")
            if isinstance(display_name, str):
                self.display_name.setText(display_name)
            if action == "update":
                self.current_password.clear()
                self.new_password.clear()
                show_toast(self, "Đã cập nhật hồ sơ.")
                self.profile_updated.emit(raw_user)
            self.notice.setText("Đã tải thông tin hồ sơ mới nhất.")
        except ValueError as error:
            if action == "stats":
                self.achievements.setText(str(error))
            else:
                self.notice.setText(str(error))

    def _on_failure(self, request_id: str, message: str) -> None:
        action = self._pending.pop(request_id, None)
        if action == "stats":
            self.achievements.setText(f"Không thể tải thành tích: {message}")
        elif action is not None:
            self.notice.setText(f"Không thể cập nhật hồ sơ: {message}")
