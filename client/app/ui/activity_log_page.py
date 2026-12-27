"""ADMIN activity log browser backed by the TCP service."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..services.tcp_api_service import TcpApiService
from .auth_pages import _response_data
from .widgets import PrimaryButton, SecondaryButton


ACTIONS = {
    "REGISTER_SUCCESS": "Đăng ký thành công",
    "LOGIN_SUCCESS": "Đăng nhập thành công",
    "LOGIN_FAILED": "Đăng nhập thất bại",
    "LOGIN_RATE_LIMITED": "Giới hạn đăng nhập",
    "LOGOUT": "Đăng xuất",
    "PROFILE_UPDATED": "Cập nhật hồ sơ",
    "ACCESS_DENIED": "Từ chối truy cập",
    "ROOM_CREATED": "Tạo phòng",
    "ROOM_JOINED": "Tham gia phòng",
    "ROOM_STARTED": "Bắt đầu phòng",
    "ANSWER_SAVED": "Lưu đáp án",
    "EXAM_SUBMITTED": "Nộp bài thi",
    "EXAM_AUTO_SUBMITTED": "Tự động nộp bài",
    "ROOM_ENDED": "Kết thúc phòng",
    "PRACTICE_SUBMITTED": "Nộp bài luyện tập",
    "QUESTION_CREATED": "Tạo câu hỏi",
    "QUESTION_UPDATED": "Cập nhật câu hỏi",
    "QUESTIONS_IMPORTED": "Nhập câu hỏi",
    "SYSTEM_ERROR": "Lỗi hệ thống",
    "CONNECTION_CLOSED": "Đóng kết nối",
}


class ActivityLogPage(QWidget):
    PAGE_SIZE = 25

    def __init__(self, service: TcpApiService):
        super().__init__()
        self.service = service
        self._request_id: str | None = None
        self._offset = 0
        self._has_more = False
        self._filters: dict[str, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        title = QLabel("Nhật ký hoạt động")
        title.setObjectName("pageTitle")
        root.addWidget(title)

        panel = QFrame()
        panel.setObjectName("sectionCard")
        grid = QGridLayout(panel)
        self.actor = QLineEdit()
        self.actor.setPlaceholderText("Username hoặc tên hiển thị")
        self.actor.setClearButtonEnabled(True)
        self.target = QLineEdit()
        self.target.setPlaceholderText("ID phòng, câu hỏi, phiên…")
        self.target.setClearButtonEnabled(True)
        self.group = QComboBox()
        for label, code in (
            ("Tất cả nhóm", ""), ("Tài khoản", "account"), ("Bảo mật", "security"),
            ("Phòng thi và bài thi", "exam"), ("Luyện tập", "practice"),
            ("Ngân hàng câu hỏi", "question"), ("Hệ thống và kết nối", "system"),
        ):
            self.group.addItem(label, code)
        self.action = QComboBox()
        self.action.addItem("Tất cả hành động", "")
        for code, label in ACTIONS.items():
            self.action.addItem(label, code)
        self.period = QComboBox()
        for label, code in (("Tất cả thời gian", "all"), ("Hôm nay", "today"),
                            ("7 ngày gần đây", "week"), ("30 ngày gần đây", "month"),
                            ("Khoảng thời gian", "custom")):
            self.period.addItem(label, code)
        today = self._today()
        self.date_from = QDateEdit(today.addDays(-6))
        self.date_to = QDateEdit(today)
        for field in (self.date_from, self.date_to):
            field.setCalendarPopup(True)
            field.setDisplayFormat("dd/MM/yyyy")
            field.setEnabled(False)
        self.period.currentIndexChanged.connect(self._period_changed)
        self.actor.returnPressed.connect(self.refresh)
        self.target.returnPressed.connect(self.refresh)

        grid.addWidget(QLabel("Người dùng"), 0, 0)
        grid.addWidget(self.actor, 0, 1)
        grid.addWidget(QLabel("Mã đối tượng"), 0, 2)
        grid.addWidget(self.target, 0, 3)
        grid.addWidget(QLabel("Nhóm sự kiện"), 1, 0)
        grid.addWidget(self.group, 1, 1)
        grid.addWidget(QLabel("Hành động"), 1, 2)
        grid.addWidget(self.action, 1, 3)
        grid.addWidget(QLabel("Thời gian (UTC)"), 2, 0)
        grid.addWidget(self.period, 2, 1)
        dates = QHBoxLayout()
        dates.addWidget(self.date_from)
        dates.addWidget(QLabel("Đến"))
        dates.addWidget(self.date_to)
        grid.addLayout(dates, 2, 2, 1, 2)
        buttons = QHBoxLayout()
        reset = SecondaryButton("Xóa bộ lọc")
        reset.clicked.connect(self._reset)
        apply = PrimaryButton("Tìm kiếm / Làm mới")
        apply.clicked.connect(self.refresh)
        buttons.addStretch()
        buttons.addWidget(reset)
        buttons.addWidget(apply)
        grid.addLayout(buttons, 3, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        root.addWidget(panel)

        self.notice = QLabel("Nhật ký lưu trong SQLite · Thời gian UTC")
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "Thời gian (UTC)", "Người dùng", "Hành động", "Loại đối tượng", "Mã", "Chi tiết",
        ])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((150, 125, 165, 115, 80)):
            self.table.setColumnWidth(column, width)
        root.addWidget(self.table, 1)

        pager = QHBoxLayout()
        self.previous = SecondaryButton("← Trang trước")
        self.next = SecondaryButton("Trang sau →")
        self.previous.clicked.connect(lambda: self._move(-self.PAGE_SIZE))
        self.next.clicked.connect(lambda: self._move(self.PAGE_SIZE))
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        pager.addWidget(self.previous)
        pager.addWidget(self.next)
        pager.addStretch()
        root.addLayout(pager)
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    @staticmethod
    def _today():
        today = datetime.now(timezone.utc).date()
        return QDate(today.year, today.month, today.day)

    def _period_changed(self):
        custom = self.period.currentData() == "custom"
        self.date_from.setEnabled(custom)
        self.date_to.setEnabled(custom)

    def _reset(self):
        self.actor.clear()
        self.target.clear()
        self.group.setCurrentIndex(0)
        self.action.setCurrentIndex(0)
        self.period.setCurrentIndex(0)
        self.refresh()

    def refresh(self):
        filters = {
            "actor": self.actor.text().strip(), "target": self.target.text().strip(),
            "group": self.group.currentData(), "action": self.action.currentData(),
        }
        period = self.period.currentData()
        today = self._today()
        if period == "custom":
            if self.date_from.date() > self.date_to.date():
                self.notice.setText("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.")
                return
            start, end = self.date_from.date(), self.date_to.date()
        elif period != "all":
            start = today.addDays(-{"today": 0, "week": 6, "month": 29}[period])
            end = today
        else:
            start = end = None
        if start is not None:
            filters.update(date_from=start.toString(Qt.ISODate), date_to=end.toString(Qt.ISODate))
        self._filters = filters
        self._offset = 0
        self._load()

    def _move(self, amount):
        self._offset = max(0, self._offset + amount)
        self._load()

    def _load(self):
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.notice.setText("Đang tải nhật ký…")
        self._request_id = self.service.list_activity_logs(
            self._filters, limit=self.PAGE_SIZE, offset=self._offset,
        )

    def _on_success(self, request_id, response):
        if request_id != self._request_id:
            return
        self._request_id = None
        try:
            data = _response_data(response)
            logs = data.get("logs")
            if not isinstance(logs, list) or not all(isinstance(row, dict) for row in logs):
                raise ValueError("Dữ liệu nhật ký không hợp lệ.")
        except ValueError as error:
            self.notice.setText(str(error))
            return
        self._has_more = bool(data.get("has_more"))
        self.table.setRowCount(len(logs))
        for index, record in enumerate(logs):
            action = str(record.get("action", ""))
            detail = str(record.get("detail_json") or "")
            try:
                detail = json.dumps(json.loads(detail), ensure_ascii=False) if detail else ""
            except ValueError:
                pass
            cells = [str(record.get("created_at", "")), str(record.get("username") or "Hệ thống / khách"),
                     ACTIONS.get(action, action), str(record.get("entity_type", "")),
                     str(record.get("entity_id", "")), detail if detail != "{}" else ""]
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                item.setToolTip(action if column == 2 else value)
                if action in ("SYSTEM_ERROR", "ACCESS_DENIED", "LOGIN_FAILED", "LOGIN_RATE_LIMITED") and column == 2:
                    item.setForeground(Qt.darkRed)
                self.table.setItem(index, column, item)
        self.previous.setEnabled(self._offset > 0)
        self.next.setEnabled(self._has_more)
        self.notice.setText(
            f"Hiển thị {self._offset + 1}–{self._offset + len(logs)} bản ghi · UTC"
            if logs else "Không có nhật ký phù hợp."
        )

    def _on_failure(self, request_id, message):
        if request_id != self._request_id:
            return
        self._request_id = None
        self.notice.setText(f"Không thể tải nhật ký: {message}")
