"""Main desktop window shell for QuizzHub."""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from time import monotonic
from typing import Any

from PySide6.QtCore import QPoint, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_TITLE, TOPICS, WINDOW_MIN_HEIGHT, WINDOW_MIN_WIDTH
from ..services.tcp_api_service import TcpApiService
from ..user_messages import value_label
from .auth_pages import LiveAuthPage, LiveDashboardPage, LiveUser, _response_data
from .widgets import (
    ChartCanvas,
    MetricCard,
    PrimaryButton,
    SecondaryButton,
    StatusBadge,
    UserAvatar,
    show_toast,
)
from .question_bank import QuestionBankPage
from .activity_log_page import ActivityLogPage
from .history_page import LiveHistoryPage
from .profile_page import LiveProfilePage
from .result_page import LiveResultPage


DEFAULT_TOPICS = [topic for topic in TOPICS if topic != "Tất cả"]


def _make_topic_combo(default_topic: str) -> QComboBox:
    combo = QComboBox()
    combo.setEditable(True)
    combo.addItems(DEFAULT_TOPICS)
    combo.setCurrentText(default_topic)
    return combo


def _safe_int(value: object, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _format_duration(value: object) -> str:
    seconds = max(0, _safe_int(value))
    minutes, seconds = divmod(seconds, 60)
    if minutes and seconds:
        return f"{minutes} phút {seconds} giây"
    if minutes:
        return f"{minutes} phút"
    return f"{seconds} giây"


def _wire_data(response: object) -> dict[str, Any]:
    return _response_data(response)


class CreateRoomDialog(QDialog):
    """Build a validated CREATE_ROOM payload without guessing question rules."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tạo phòng thi")
        self.setMinimumWidth(620)
        self._rules: list[tuple[QFrame, QComboBox, QComboBox, QSpinBox]] = []
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Ví dụ: Kiểm tra TCP")
        self.duration = QSpinBox()
        self.duration.setRange(60, 7200)
        self.duration.setValue(600)
        self.duration.setSuffix(" giây")
        form.addRow("Tên phòng", self.name)
        form.addRow("Thời lượng", self.duration)
        root.addLayout(form)
        header = QHBoxLayout()
        header.addWidget(QLabel("Quy tắc chọn câu hỏi"))
        header.addStretch()
        add_rule = SecondaryButton("+ Thêm nhóm câu hỏi")
        add_rule.clicked.connect(self._add_rule)
        header.addWidget(add_rule)
        root.addLayout(header)
        self.rules_layout = QVBoxLayout()
        root.addLayout(self.rules_layout)
        self.notice = QLabel()
        self.notice.setObjectName("subtle")
        self.notice.setWordWrap(True)
        root.addWidget(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Lưu")
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._add_rule()

    def _add_rule(self) -> None:
        frame = QFrame()
        frame.setObjectName("sectionCard")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 8, 10, 8)
        default_topic = DEFAULT_TOPICS[len(self._rules) % len(DEFAULT_TOPICS)]
        topic = _make_topic_combo(default_topic)
        difficulty = QComboBox()
        difficulty.addItem("Dễ", "easy")
        difficulty.addItem("Trung bình", "medium")
        difficulty.addItem("Khó", "hard")
        quantity = QSpinBox()
        quantity.setRange(1, 50)
        quantity.setValue(3)
        remove = SecondaryButton("Bỏ")
        remove.clicked.connect(lambda: self._remove_rule(frame))
        row.addWidget(topic, 3)
        row.addWidget(difficulty, 2)
        row.addWidget(quantity)
        row.addWidget(remove)
        self.rules_layout.addWidget(frame)
        self._rules.append((frame, topic, difficulty, quantity))

    def _remove_rule(self, frame: QFrame) -> None:
        if len(self._rules) <= 1:
            self.notice.setText("Phòng cần ít nhất một nhóm câu hỏi.")
            return
        self._rules = [rule for rule in self._rules if rule[0] is not frame]
        self.rules_layout.removeWidget(frame)
        frame.deleteLater()

    def payload(self) -> dict[str, Any]:
        rules: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for _frame, topic, difficulty, quantity in self._rules:
            topic_value = topic.currentText().strip()
            difficulty_value = str(difficulty.currentData())
            key = (topic_value, difficulty_value)
            if not topic_value:
                raise ValueError("Mỗi nhóm câu hỏi cần có chủ đề.")
            if key in seen:
                raise ValueError("Không được lặp cùng chủ đề và độ khó.")
            seen.add(key)
            rules.append(
                {
                    "topic": topic_value,
                    "difficulty": difficulty_value,
                    "quantity": quantity.value(),
                }
            )
        name = self.name.text().strip()
        if not name:
            raise ValueError("Tên phòng là bắt buộc.")
        return {"name": name, "duration_seconds": self.duration.value(), "rules": rules}

    def _accept_if_valid(self) -> None:
        try:
            self.payload()
        except ValueError as error:
            self.notice.setText(str(error))
            return
        self.accept()


class LiveRoomsPage(QWidget):
    exam_requested = Signal(int)
    results_requested = Signal(int)
    leaderboard_requested = Signal(int)
    lobby_requested = Signal(int)

    def __init__(self, service: TcpApiService, user: LiveUser) -> None:
        super().__init__()
        self.service = service
        self.user = user
        self.rooms: list[dict[str, Any]] = []
        self._pending: dict[str, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        copy = QVBoxLayout()
        title = QLabel("Phòng thi")
        title.setObjectName("pageTitle")
        copy.addWidget(title)
        detail = QLabel("Chọn phòng để tham gia thi, xem kết quả hoặc bảng xếp hạng.")
        detail.setObjectName("subtle")
        copy.addWidget(detail)
        header.addLayout(copy, 1)
        refresh = SecondaryButton("Làm mới")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        if user.role in {"HOST", "ADMIN"}:
            create = PrimaryButton("+ Tạo phòng")
            create.clicked.connect(self._create_room)
            header.addWidget(create)
        root.addLayout(header)
        filters = QFrame()
        filters.setObjectName("sectionCard")
        filter_row = QHBoxLayout(filters)
        filter_row.setContentsMargins(12, 8, 12, 8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Tìm theo tên phòng hoặc chủ phòng…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._render)
        self.status_filter = QComboBox()
        self.status_filter.addItem("Mọi trạng thái", "")
        self.status_filter.addItem("Chờ", "WAITING")
        self.status_filter.addItem("Đang diễn ra", "RUNNING")
        self.status_filter.addItem("Đã kết thúc", "ENDED")
        self.status_filter.currentIndexChanged.connect(self._render)
        filter_row.addWidget(self.search_input, 3)
        filter_row.addWidget(self.status_filter, 1)
        root.addWidget(filters)
        self.notice = QLabel("Đang tải phòng…")
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        self.table = QTableWidget(0, 6)
        self.table.setObjectName("roomsTable")
        self.table.setHorizontalHeaderLabels(
            [
                "Tên phòng",
                "Chủ phòng",
                "Trạng thái",
                "Thí sinh",
                "Thời lượng",
                "Thao tác",
            ]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.verticalHeader().setMinimumSectionSize(46)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        root.addWidget(self.table, 1)
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def refresh(self) -> None:
        request_id = self.service.list_rooms()
        self._pending[request_id] = "list"
        self.notice.setText("Đang tải phòng…")

    def _create_room(self) -> None:
        dialog = CreateRoomDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        payload = dialog.payload()
        request_id = self.service.create_room(
            str(payload["name"]),
            _safe_int(payload["duration_seconds"]),
            list(payload["rules"]),
        )
        self._pending[request_id] = "create"
        self.notice.setText("Đang tạo phòng…")

    def _join(self, room_id: int) -> None:
        request_id = self.service.join_room(room_id)
        self._pending[request_id] = "join"
        self.notice.setText("Đang tham gia phòng…")

    def _start(self, room_id: int) -> None:
        if (
            QMessageBox.question(
                self,
                "Bắt đầu phòng",
                "Bắt đầu sẽ chốt đề và không cho thí sinh mới tham gia.",
                QMessageBox.Yes | QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        request_id = self.service.start_room(room_id)
        self._pending[request_id] = "start"
        self.notice.setText("Đang chốt đề và bắt đầu phòng…")

    def _end(self, room_id: int) -> None:
        if (
            QMessageBox.question(
                self,
                "Kết thúc phòng",
                "Kết thúc ngay và chấm các đáp án đã lưu của mọi thí sinh?",
                QMessageBox.Yes | QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self._pending[self.service.end_room(room_id)] = "end"
            self.notice.setText("Đang kết thúc phòng…")

    def _filtered_rooms(self) -> list[dict[str, Any]]:
        query = self.search_input.text().strip().lower()
        status_want = str(self.status_filter.currentData() or "")
        matched = []
        for room in self.rooms:
            if status_want and str(room.get("status", "")) != status_want:
                continue
            if query:
                haystack = (
                    f"{room.get('name', '')} {room.get('owner_name', '')}".lower()
                )
                if query not in haystack:
                    continue
            matched.append(room)
        return matched

    def _render(self) -> None:
        visible_rooms = self._filtered_rooms()
        self.table.setRowCount(len(visible_rooms))
        status_column_width = 0
        action_column_width = 0
        for row, room in enumerate(visible_rooms):
            room_id = _safe_int(room.get("id"))
            status = str(room.get("status", "WAITING"))
            is_owner = _safe_int(room.get("owner_id")) == self.user.id
            has_state_key = "participant_state" in room
            participant_state = room.get("participant_state") if has_state_key else None
            values = [
                str(room.get("name", "")),
                str(room.get("owner_name", "")),
                "",
                str(room.get("participant_count", 0)),
                _format_duration(room.get("duration_seconds")),
            ]
            for column, value in enumerate(values):
                if column == 2:
                    badge = StatusBadge(status)
                    badge.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
                    badge.setMinimumWidth(badge.sizeHint().width())
                    status_column_width = max(
                        status_column_width, badge.sizeHint().width() + 16
                    )
                    self.table.setCellWidget(row, column, badge)
                else:
                    self.table.setItem(row, column, QTableWidgetItem(value))
            action_cell = QWidget()
            action_cell.setObjectName("roomActions")
            action_layout = QHBoxLayout(action_cell)
            action_layout.setContentsMargins(8, 6, 8, 6)
            action_layout.setSpacing(8)
            action_layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            if status == "WAITING":
                if is_owner:
                    button = PrimaryButton("Bắt đầu")
                    button.clicked.connect(
                        lambda _checked=False, rid=room_id: self._start(rid)
                    )
                    action_layout.addWidget(button)
                    if not has_state_key or participant_state is None:
                        join_btn = SecondaryButton("Tham gia")
                        join_btn.clicked.connect(
                            lambda _checked=False, rid=room_id: self._join(rid)
                        )
                        action_layout.addWidget(join_btn)
                    lobby = SecondaryButton("Sảnh chờ")
                    lobby.clicked.connect(
                        lambda _checked=False, rid=room_id: self.lobby_requested.emit(
                            rid
                        )
                    )
                    action_layout.addWidget(lobby)
                elif participant_state == "JOINED":
                    joined_btn = SecondaryButton("Đã tham gia")
                    joined_btn.setEnabled(False)
                    action_layout.addWidget(joined_btn)
                    lobby = PrimaryButton("Sảnh chờ")
                    lobby.clicked.connect(
                        lambda _checked=False, rid=room_id: self.lobby_requested.emit(
                            rid
                        )
                    )
                    action_layout.addWidget(lobby)
                else:
                    button = PrimaryButton("Tham gia")
                    button.clicked.connect(
                        lambda _checked=False, rid=room_id: self._join(rid)
                    )
                    action_layout.addWidget(button)
                    if not has_state_key:
                        lobby = SecondaryButton("Sảnh chờ")
                        lobby.clicked.connect(
                            lambda _checked=False, rid=room_id: (
                                self.lobby_requested.emit(rid)
                            )
                        )
                        action_layout.addWidget(lobby)
            elif status == "RUNNING":
                if is_owner:
                    button = SecondaryButton("Kết thúc phòng")
                    button.clicked.connect(
                        lambda _checked=False, rid=room_id: self._end(rid)
                    )
                    action_layout.addWidget(button)
                    if participant_state == "IN_PROGRESS":
                        exam_btn = PrimaryButton("Vào thi")
                        exam_btn.clicked.connect(
                            lambda _checked=False, rid=room_id: (
                                self.exam_requested.emit(rid)
                            )
                        )
                        action_layout.addWidget(exam_btn)
                    lobby = SecondaryButton("Sảnh chờ")
                    lobby.clicked.connect(
                        lambda _checked=False, rid=room_id: self.lobby_requested.emit(
                            rid
                        )
                    )
                    action_layout.addWidget(lobby)
                elif not has_state_key or participant_state == "IN_PROGRESS":
                    button = PrimaryButton("Vào thi")
                    button.clicked.connect(
                        lambda _checked=False, rid=room_id: self.exam_requested.emit(
                            rid
                        )
                    )
                    action_layout.addWidget(button)
                elif participant_state in {"SUBMITTED", "AUTO_SUBMITTED"}:
                    done_btn = SecondaryButton("Đã nộp bài")
                    done_btn.setEnabled(False)
                    action_layout.addWidget(done_btn)
                else:
                    closed_btn = SecondaryButton("Đang thi")
                    closed_btn.setEnabled(False)
                    action_layout.addWidget(closed_btn)
            elif status == "ENDED":
                if is_owner or not has_state_key or participant_state is not None:
                    button = SecondaryButton("Kết quả")
                    button.clicked.connect(
                        lambda _checked=False, rid=room_id: self.results_requested.emit(
                            rid
                        )
                    )
                    action_layout.addWidget(button)
                leaderboard = SecondaryButton("BXH")
                leaderboard.clicked.connect(
                    lambda _checked=False, rid=room_id: self.leaderboard_requested.emit(
                        rid
                    )
                )
                action_layout.addWidget(leaderboard)
            for index in range(action_layout.count()):
                button = action_layout.itemAt(index).widget()
                button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            action_layout.activate()
            action_cell.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            action_column_width = max(
                action_column_width, action_cell.sizeHint().width() + 20
            )
            self.table.setCellWidget(row, 5, action_cell)
            self.table.setRowHeight(row, max(54, action_layout.sizeHint().height() + 2))
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, max(112, status_column_width))
        self.table.setColumnWidth(5, max(90, action_column_width))
        if len(visible_rooms) != len(self.rooms):
            self.notice.setText(
                f"Hiển thị {len(visible_rooms)}/{len(self.rooms)} phòng theo bộ lọc."
            )
        else:
            self.notice.setText(f"Có {len(self.rooms)} phòng.")

    def _on_success(self, request_id: str, response: object) -> None:
        action = self._pending.pop(request_id, None)
        if action is None:
            return
        try:
            data = _wire_data(response)
            if action == "list":
                raw_rooms = data.get("rooms")
                if not isinstance(raw_rooms, list) or not all(
                    isinstance(room, dict) for room in raw_rooms
                ):
                    raise ValueError("Dữ liệu phòng nhận được chưa hợp lệ. Vui lòng tải lại.")
                self.rooms = raw_rooms
                self.notice.setText(f"Có {len(self.rooms)} phòng.")
                self._render()
                return
        except ValueError as error:
            self.notice.setText(str(error))
            return
        messages = {
            "create": "Đã tạo phòng.",
            "join": "Đã tham gia phòng.",
            "start": "Phòng đã bắt đầu.",
            "end": "Phòng đã kết thúc và các bài đã được chấm.",
        }
        message = messages.get(action, "Đã hoàn tất.")
        self.notice.setText(message)
        show_toast(self, message)
        self.refresh()

    def _on_failure(self, request_id: str, message: str) -> None:
        if self._pending.pop(request_id, None) is not None:
            self.notice.setText(f"Không thể hoàn tất: {message}")
            QMessageBox.warning(self, "Yêu cầu thất bại", message)


class LivePracticePage(QWidget):
    exam_ready = Signal(object)

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self._pending: set[str] = set()
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        title = QLabel("Luyện tập")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        detail = QLabel(
            "Chọn chủ đề, độ khó và số câu để luyện tập. Đáp án sẽ hiển thị sau khi nộp bài."
        )
        detail.setObjectName("subtle")
        detail.setWordWrap(True)
        root.addWidget(detail)
        form_card = QFrame()
        form_card.setObjectName("sectionCard")
        form = QFormLayout(form_card)
        self.topic = _make_topic_combo("TCP Socket")
        self.difficulty = QComboBox()
        self.difficulty.addItem("Dễ", "easy")
        self.difficulty.addItem("Trung bình", "medium")
        self.difficulty.addItem("Khó", "hard")
        self.count = QSpinBox()
        self.count.setRange(1, 20)
        self.count.setValue(3)
        self.duration = QSpinBox()
        self.duration.setRange(60, 7200)
        self.duration.setValue(600)
        self.duration.setSuffix(" giây")
        form.addRow("Chủ đề", self.topic)
        form.addRow("Độ khó", self.difficulty)
        form.addRow("Số câu", self.count)
        form.addRow("Thời lượng", self.duration)
        root.addWidget(form_card)
        self.notice = QLabel()
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        start = PrimaryButton("Bắt đầu luyện tập")
        start.clicked.connect(self._start)
        root.addWidget(start, alignment=Qt.AlignLeft)
        root.addStretch()
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def _start(self) -> None:
        topic = self.topic.currentText().strip()
        if not topic:
            self.notice.setText("Chủ đề là bắt buộc.")
            return
        request_id = self.service.start_practice(
            topic,
            str(self.difficulty.currentData()),
            self.count.value(),
            self.duration.value(),
        )
        self._pending.add(request_id)
        self.notice.setText("Đang chuẩn bị câu hỏi cho bài luyện tập…")

    def _on_success(self, request_id: str, response: object) -> None:
        if request_id not in self._pending:
            return
        self._pending.remove(request_id)
        try:
            self.exam_ready.emit(_wire_data(response))
        except ValueError as error:
            self.notice.setText(str(error))

    def _on_failure(self, request_id: str, message: str) -> None:
        if request_id in self._pending:
            self._pending.remove(request_id)
            self.notice.setText(f"Không thể bắt đầu: {message}")


class _ExamOption(QRadioButton):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.setObjectName("answerOption")
        self.setAccessibleName(text)
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(45, 13, 13, 13)
        layout.addWidget(label)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def hitButton(self, position: QPoint) -> bool:
        return self.rect().contains(position)


class LiveExamPage(QWidget):
    submitted = Signal(object, bool, int)
    back_requested = Signal()

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self.mode = "room"
        self.room_id = 0
        self.attempt_id = 0
        self.questions: list[dict[str, Any]] = []
        self.answers: dict[int, int] = {}
        self.saved_answers: dict[int, int] = {}
        self.current_index = 0
        self._pending_saves: dict[str, tuple[int, int]] = {}
        self._submit_request: str | None = None
        self._deadline: float | None = None
        self._expired = False
        self._finished = False
        self._answer_group = QButtonGroup(self)
        self._nav_buttons: list[QPushButton] = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        self.title = QLabel("Làm bài")
        self.title.setObjectName("pageTitle")
        header.addWidget(self.title, 1)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("subtle")
        header.addWidget(self.progress_label)
        self.countdown = QLabel()
        self.countdown.setObjectName("sectionTitle")
        header.addWidget(self.countdown)
        root.addLayout(header)
        self.notice = QLabel()
        self.notice.setObjectName("subtle")
        self.notice.setWordWrap(True)
        root.addWidget(self.notice)
        body = QHBoxLayout()
        nav_panel = QFrame()
        nav_panel.setObjectName("sectionCard")
        nav_panel.setFixedWidth(220)
        nav_layout = QVBoxLayout(nav_panel)
        nav_layout.setContentsMargins(10, 10, 10, 10)
        nav_layout.setSpacing(8)
        nav_layout.addWidget(QLabel("Danh sách câu hỏi", objectName="sectionTitle"))
        self.navigator = QComboBox()
        self.navigator.currentIndexChanged.connect(self._select_question)
        nav_layout.addWidget(self.navigator)
        nav_grid_host = QWidget()
        self._nav_grid = QGridLayout(nav_grid_host)
        self._nav_grid.setContentsMargins(0, 4, 0, 4)
        self._nav_grid.setSpacing(6)
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setWidget(nav_grid_host)
        nav_layout.addWidget(nav_scroll, 1)
        legend = QLabel("Xanh: đã lưu · Vàng: đang lưu\nĐỏ: cần lưu lại")
        legend.setObjectName("caption")
        legend.setWordWrap(True)
        nav_layout.addWidget(legend)
        body.addWidget(nav_panel)
        content = QFrame()
        content.setObjectName("sectionCard")
        self.content_layout = QVBoxLayout(content)
        self.question_label = QLabel()
        self.question_label.setTextFormat(Qt.PlainText)
        self.question_label.setWordWrap(True)
        self.question_label.setObjectName("sectionTitle")
        self.content_layout.addWidget(self.question_label)
        self.options_layout = QVBoxLayout()
        self.content_layout.addLayout(self.options_layout)
        self.content_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        body.addWidget(scroll, 1)
        root.addLayout(body, 1)
        footer = QHBoxLayout()
        self.back_button = SecondaryButton("← Danh sách phòng")
        self.back_button.clicked.connect(self.back_requested)
        footer.addWidget(self.back_button)
        footer.addStretch()
        self.prev_button = SecondaryButton("← Câu trước")
        self.prev_button.clicked.connect(
            lambda: self._select_question(self.current_index - 1)
        )
        footer.addWidget(self.prev_button)
        self.next_button = SecondaryButton("Câu sau →")
        self.next_button.clicked.connect(
            lambda: self._select_question(self.current_index + 1)
        )
        footer.addWidget(self.next_button)
        self.retry_button = SecondaryButton("Lưu lại đáp án")
        self.retry_button.clicked.connect(self._retry_answer)
        self.retry_button.hide()
        footer.addWidget(self.retry_button)
        self.submit_button = PrimaryButton("Nộp bài")
        self.submit_button.clicked.connect(self._submit)
        footer.addWidget(self.submit_button)
        root.addLayout(footer)
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def is_active_unsubmitted(self) -> bool:
        return (
            bool(self.questions) and not self._finished and self._submit_request is None
        )

    def _rebuild_nav_grid(self) -> None:
        while self._nav_grid.count():
            item = self._nav_grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._nav_buttons = []
        for idx in range(len(self.questions)):
            btn = QPushButton(f"{idx + 1:02d}")
            btn.setObjectName("questionNumber")
            btn.setCheckable(True)
            btn.clicked.connect(
                lambda _checked=False, target=idx: self._select_question(target)
            )
            self._nav_grid.addWidget(btn, idx // 4, idx % 4)
            self._nav_buttons.append(btn)
        self._nav_grid.setRowStretch((len(self.questions) // 4) + 1, 1)
        self._refresh_nav_styles()

    def _refresh_nav_styles(self) -> None:
        saved_total = 0
        for idx, question in enumerate(self.questions):
            qid = _safe_int(question.get("id"))
            pending = any(pid == qid for pid, _ in self._pending_saves.values())
            is_saved = (
                qid in self.answers and self.saved_answers.get(qid) == self.answers[qid]
            )
            if is_saved:
                saved_total += 1
            if idx < len(self._nav_buttons):
                btn = self._nav_buttons[idx]
                btn.setChecked(idx == self.current_index)
                if pending:
                    btn.setStyleSheet(
                        "background:#FEF3C7;color:#92400E;border:1px solid #F59E0B;border-radius:7px;padding:6px;font-weight:700;"
                    )
                elif is_saved:
                    border = (
                        "2px solid #1E3A8A"
                        if idx == self.current_index
                        else "1px solid #2563EB"
                    )
                    btn.setStyleSheet(
                        f"background:#2563EB;color:#FFFFFF;border:{border};border-radius:7px;padding:6px;font-weight:700;"
                    )
                elif qid in self.answers:
                    btn.setStyleSheet(
                        "background:#FEE2E2;color:#B91C1C;border:2px solid #DC2626;border-radius:7px;padding:6px;font-weight:700;"
                    )
                elif idx == self.current_index:
                    btn.setStyleSheet(
                        "background:#EFF6FF;color:#1D4ED8;border:2px solid #2563EB;border-radius:7px;padding:6px;font-weight:700;"
                    )
                else:
                    btn.setStyleSheet("")
        self.progress_label.setText(
            f"Đã lưu: {saved_total}/{len(self.questions)} câu  ·  "
        )

    def load_exam(self, data: dict[str, Any], *, practice: bool) -> None:
        raw_questions = data.get("questions")
        if (
            not isinstance(raw_questions, list)
            or not raw_questions
            or not all(isinstance(question, dict) for question in raw_questions)
        ):
            raise ValueError("Đề thi nhận được chưa hợp lệ. Vui lòng mở lại bài thi.")
        self.mode = "practice" if practice else "room"
        self.room_id = _safe_int(data.get("room_id"))
        self.attempt_id = _safe_int(data.get("attempt_id"))
        self.questions = raw_questions
        self.answers = {}
        self._pending_saves.clear()
        self._submit_request = None
        self._expired = False
        self._finished = False
        self._deadline = None
        remaining = data.get("remaining_seconds")
        if isinstance(remaining, int):
            self._deadline = monotonic() + max(0, remaining)
        elif isinstance(data.get("ended_at"), str):
            try:
                deadline = datetime.strptime(
                    data["ended_at"], "%Y-%m-%d %H:%M:%S"
                ).replace(tzinfo=timezone.utc)
                self._deadline = (
                    monotonic()
                    + (deadline - datetime.now(timezone.utc)).total_seconds()
                )
            except ValueError:
                pass
        selected_key = "selected_option_position" if practice else "selected_option_id"
        for question in self.questions:
            question_id = _safe_int(question.get("id"))
            selected = question.get(selected_key)
            if question_id > 0 and isinstance(selected, int):
                self.answers[question_id] = selected
        self.saved_answers = self.answers.copy()
        self.title.setText("Luyện tập" if practice else "Làm bài thi phòng")
        self.back_button.setText("← Luyện tập" if practice else "← Danh sách phòng")
        self.navigator.blockSignals(True)
        self.navigator.clear()
        for index, question in enumerate(self.questions, start=1):
            marker = " ✓" if _safe_int(question.get("id")) in self.answers else ""
            self.navigator.addItem(f"Câu {index}{marker}", index - 1)
        self.navigator.setCurrentIndex(0)
        self.navigator.blockSignals(False)
        self.current_index = 0
        self.submit_button.setText("Nộp bài")
        self._rebuild_nav_grid()
        self._render_question()
        self._update_controls()
        self.notice.setText("Chọn đáp án để tự động lưu bài làm.")
        self.timer.start(1000)
        self._tick()

    def _select_question(self, index: int) -> None:
        if 0 <= index < len(self.questions):
            self.current_index = index
            if self.navigator.currentIndex() != index:
                self.navigator.blockSignals(True)
                self.navigator.setCurrentIndex(index)
                self.navigator.blockSignals(False)
            self._render_question()
            self._update_controls()
            self._refresh_nav_styles()

    def _render_question(self) -> None:
        if not self.questions:
            self.question_label.setText("Chưa có đề thi.")
            return
        question = self.questions[self.current_index]
        question_id = _safe_int(question.get("id"))
        position = _safe_int(question.get("position"), self.current_index + 1)
        self.question_label.setText(f"Câu {position}. {question.get('content', '')}")
        while self.options_layout.count():
            item = self.options_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        for button in self._answer_group.buttons():
            self._answer_group.removeButton(button)
        raw_options = question.get("options")
        if not isinstance(raw_options, list):
            self.notice.setText("Dữ liệu đáp án không hợp lệ.")
            return
        for raw_option in raw_options:
            if not isinstance(raw_option, dict):
                continue
            value = _safe_int(
                raw_option.get("position")
                if self.mode == "practice"
                else raw_option.get("id")
            )
            if value <= 0:
                continue
            label = str(raw_option.get("label", ""))
            content = str(raw_option.get("content", ""))
            button = _ExamOption(f"{label}. {content}")
            self._answer_group.addButton(button, value)
            if self.answers.get(question_id) == value:
                button.setChecked(True)
            button.toggled.connect(
                lambda checked, chosen=value, qid=question_id: self._answer_selected(
                    qid, chosen, checked
                )
            )
            self.options_layout.addWidget(button)
        self.options_layout.addStretch()

    def _answer_selected(self, question_id: int, value: int, checked: bool) -> None:
        if (
            not checked
            or question_id <= 0
            or self._expired
            or self._finished
            or self._submit_request
        ):
            return
        self.answers[question_id] = value
        self._save_answer(question_id, value)

    def _save_answer(self, question_id: int, value: int) -> None:
        if self.mode == "practice":
            request_id = self.service.save_practice_answer(
                self.attempt_id, question_id, value
            )
        else:
            request_id = self.service.save_answer(self.room_id, question_id, value)
        self._pending_saves[request_id] = (question_id, value)
        self._update_answer_marker(question_id)
        self._update_controls()
        self.notice.setText("Đang lưu đáp án…")

    def _update_answer_marker(self, question_id: int) -> None:
        pending = any(qid == question_id for qid, _ in self._pending_saves.values())
        if pending:
            marker = " ⏳"
        elif question_id not in self.answers:
            marker = ""
        elif self.saved_answers.get(question_id) == self.answers[question_id]:
            marker = " ✓"
        else:
            marker = " !"
        for index, question in enumerate(self.questions):
            if question.get("id") == question_id:
                self.navigator.setItemText(index, f"Câu {index + 1}{marker}")
                break
        self._refresh_nav_styles()

    def _update_controls(self) -> None:
        available = (
            bool(self.questions) and self._submit_request is None and not self._finished
        )
        for button in self._answer_group.buttons():
            button.setEnabled(available and not self._expired)
        self.prev_button.setEnabled(bool(self.questions) and self.current_index > 0)
        self.next_button.setEnabled(
            bool(self.questions) and self.current_index + 1 < len(self.questions)
        )
        self.submit_button.setEnabled(available and not self._pending_saves)
        self.retry_button.setVisible(
            available
            and not self._expired
            and not self._pending_saves
            and self._current_unsaved_answer() is not None
        )

    def _current_unsaved_answer(self) -> tuple[int, int] | None:
        if self.questions:
            question_id = _safe_int(self.questions[self.current_index].get("id"))
            value = self.answers.get(question_id)
            if value is not None and self.saved_answers.get(question_id) != value:
                return question_id, value
        return None

    def _retry_answer(self) -> None:
        selected = self._current_unsaved_answer()
        if selected is not None:
            self._save_answer(*selected)

    def _submit(self) -> None:
        if not self.submit_button.isEnabled():
            return
        if self._expired:
            self._send_submission()
            return
        unanswered = len(self.questions) - len(self.answers)
        unsaved = sum(
            self.saved_answers.get(qid) != value for qid, value in self.answers.items()
        )
        message = f"Bạn còn {unanswered} câu chưa chọn."
        if unsaved:
            message += f" Có {unsaved} lựa chọn chưa được xác nhận lưu. Bài thi sẽ được chấm theo các đáp án đã lưu thành công."
        if (
            QMessageBox.question(
                self,
                "Xác nhận nộp bài",
                f"{message} Nộp bài ngay?",
                QMessageBox.Yes | QMessageBox.No,
            )
            == QMessageBox.Yes
            and not self._expired
            and self.submit_button.isEnabled()
        ):
            self._send_submission()

    def _send_submission(self) -> None:
        if self._submit_request is not None or self._finished or self._pending_saves:
            return
        if self.mode == "practice":
            self._submit_request = self.service.submit_practice(self.attempt_id)
        else:
            self._submit_request = self.service.submit_exam(self.room_id)
        self._update_controls()
        self.notice.setText(
            "Đã hết giờ. Đang lấy kết quả…"
            if self._expired
            else "Đang chấm bài…"
        )

    def _tick(self) -> None:
        if self._deadline is None:
            self.countdown.clear()
            return
        remaining = max(0, ceil(self._deadline - monotonic()))
        self.countdown.setText(f"Còn {remaining // 60:02d}:{remaining % 60:02d}")
        if remaining <= 60:
            self.countdown.setStyleSheet(
                "color:#DC2626;font-size:17px;font-weight:700;"
            )
        else:
            self.countdown.setStyleSheet("")
        if remaining == 0:
            self._expired = True
            self.timer.stop()
            self.submit_button.setText("Lấy kết quả")
            self._update_controls()
            if self._pending_saves:
                self.notice.setText("Đã hết giờ. Đang chờ phản hồi lưu đáp án…")
            else:
                self._send_submission()

    def _on_success(self, request_id: str, response: object) -> None:
        if request_id not in self._pending_saves and request_id != self._submit_request:
            return
        try:
            data = _wire_data(response)
            if request_id in self._pending_saves and data.get("saved") is not True:
                raise ValueError("Chưa xác nhận được việc lưu đáp án. Vui lòng thử lại.")
        except ValueError as error:
            self._on_failure(request_id, str(error))
            return
        if request_id in self._pending_saves:
            question_id, value = self._pending_saves.pop(request_id)
            self.saved_answers[question_id] = value
            self._update_answer_marker(question_id)
            self._update_controls()
            if self._expired:
                self._send_submission()
            elif self._pending_saves:
                self.notice.setText("Đang lưu đáp án…")
            elif any(
                self.saved_answers.get(qid) != answer
                for qid, answer in self.answers.items()
            ):
                self.notice.setText(
                    "Một số đáp án chưa được xác nhận lưu. Chọn câu đánh dấu ! để lưu lại."
                )
            else:
                self.notice.setText("Đã lưu đáp án.")
            return
        self._submit_request = None
        self._finished = True
        self.timer.stop()
        self._update_controls()
        self.notice.setText("Đã nộp bài.")
        self.submitted.emit(data, self.mode == "practice", self.room_id)

    def _on_failure(self, request_id: str, message: str) -> None:
        pending = self._pending_saves.pop(request_id, None)
        if pending is not None:
            self._update_answer_marker(pending[0])
            self._update_controls()
            self.notice.setText(f"Không thể lưu đáp án: {message}")
            if self._expired:
                self._send_submission()
        elif request_id == self._submit_request:
            self._submit_request = None
            self._update_controls()
            self.notice.setText(
                f"Không thể lấy kết quả: {message}"
                if self._expired
                else f"Không thể nộp bài: {message}"
            )

    def stop(self) -> None:
        self.timer.stop()
        self._pending_saves.clear()
        self._submit_request = None
        self._finished = True
        self._update_controls()


class LiveLobbyDialog(QDialog):
    """Refreshable waiting-room view for an owner or an already joined user."""

    enter_exam_requested = Signal(int)
    start_room_requested = Signal(int)

    def __init__(
        self,
        service: TcpApiService,
        data: dict[str, Any],
        parent: QWidget | None = None,
        *,
        user_id: int = 0,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.user_id = user_id
        self.room_id = _safe_int(
            (data.get("room") or {}).get("id")
            if isinstance(data.get("room"), dict)
            else 0
        )
        self._pending: set[str] = set()
        self.setWindowTitle("Sảnh chờ")
        self.setMinimumSize(540, 380)
        root = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        self.detail = QLabel()
        self.detail.setObjectName("subtle")
        self.detail.setWordWrap(True)
        root.addWidget(self.detail)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["ID", "Người tham gia", "Trạng thái"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.start_room_button = PrimaryButton("Bắt đầu phòng")
        self.start_room_button.clicked.connect(self._on_start_room_clicked)
        self.start_room_button.hide()
        actions.addWidget(self.start_room_button)
        self.enter_exam_button = PrimaryButton("Vào làm bài ngay")
        self.enter_exam_button.clicked.connect(self._on_enter_exam_clicked)
        self.enter_exam_button.hide()
        actions.addWidget(self.enter_exam_button)
        actions.addStretch()
        refresh = SecondaryButton("Làm mới")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        close_btn = SecondaryButton("Đóng")
        close_btn.clicked.connect(self.reject)
        actions.addWidget(close_btn)
        root.addLayout(actions)
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)
        self.service.event_received.connect(self._on_event)
        self.load_data(data)

    def _on_start_room_clicked(self) -> None:
        if self.room_id > 0:
            self.start_room_requested.emit(self.room_id)
            self.accept()

    def _on_enter_exam_clicked(self) -> None:
        if self.room_id > 0:
            self.enter_exam_requested.emit(self.room_id)
            self.accept()

    def load_data(self, data: dict[str, Any]) -> None:
        room = data.get("room") if isinstance(data.get("room"), dict) else {}
        self.room_id = _safe_int(room.get("id"), self.room_id)
        status = str(room.get("status", ""))
        is_owner = bool(data.get("is_owner"))
        self.title.setText(f"Sảnh chờ · {room.get('name', '')}")
        self.detail.setText(
            f"Trạng thái: {value_label(status)} · "
            f"Thời lượng: {_format_duration(room.get('duration_seconds'))}. "
            "Danh sách thí sinh đã tham gia phòng."
        )
        raw_participants = data.get("participants")
        participants = raw_participants if isinstance(raw_participants, list) else []
        self.table.setRowCount(len(participants))
        is_active_participant = False
        for row, participant in enumerate(participants):
            if not isinstance(participant, dict):
                continue
            p_uid = _safe_int(participant.get("user_id"))
            p_state = str(participant.get("state", ""))
            if (
                self.user_id > 0
                and p_uid == self.user_id
                and p_state in {"JOINED", "IN_PROGRESS"}
            ):
                is_active_participant = True
            values = [
                str(participant.get("user_id", "")),
                str(participant.get("display_name", "")),
                value_label(p_state),
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.start_room_button.setVisible(status == "WAITING" and is_owner)
        can_enter_exam = status == "RUNNING" and (
            is_active_participant or (not is_owner and self.user_id == 0)
        )
        self.enter_exam_button.setVisible(can_enter_exam)
        if can_enter_exam:
            self.detail.setText(
                'Phòng thi đã bắt đầu! Bấm "Vào làm bài ngay" để mở đề thi.'
            )

    def _on_event(self, event):
        if not self.isVisible() or not isinstance(event, dict):
            return
        data = event.get("data")
        if (isinstance(data, dict) and data.get("room_id") == self.room_id
                and event.get("type") in ("EVENT_PARTICIPANT_JOINED", "EVENT_ROOM_STARTED", "EVENT_ROOM_ENDED")):
            self.refresh()

    def refresh(self) -> None:
        if self.room_id <= 0:
            return
        request_id = self.service.get_room_lobby(self.room_id)
        self._pending.add(request_id)
        self.detail.setText("Đang tải lại danh sách người tham gia…")

    def _on_success(self, request_id: str, response: object) -> None:
        if request_id not in self._pending:
            return
        self._pending.remove(request_id)
        try:
            self.load_data(_wire_data(response))
        except ValueError as error:
            self.detail.setText(str(error))

    def _on_failure(self, request_id: str, message: str) -> None:
        if request_id in self._pending:
            self._pending.remove(request_id)
            self.detail.setText(f"Không thể tải sảnh chờ: {message}")


class LiveMainWindow(QMainWindow):
    """Desktop shell managing login, logout, and workspace navigation."""

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self.user: LiveUser | None = None
        self._main_pending: dict[str, str] = {}
        self.service.request_succeeded.connect(self._on_main_success)
        self.service.request_failed.connect(self._on_main_failure)
        self.service.event_received.connect(self._on_event)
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
        self.dashboard.resume_exam.connect(self._request_exam)
        self.dashboard.logged_out.connect(self._on_logged_out)
        self.rooms = LiveRoomsPage(self.service, user)
        self.practice = LivePracticePage(self.service)
        self.exam = LiveExamPage(self.service)
        self.result = LiveResultPage()
        self.history = LiveHistoryPage(self.service)
        self.profile = LiveProfilePage(self.service, user)
        self.profile.profile_updated.connect(self._on_profile_updated)
        self.result.rooms_requested.connect(lambda: self.show_page("rooms"))
        self.result.practice_requested.connect(lambda: self.show_page("practice"))
        self.result.leaderboard_page_requested.connect(self._request_leaderboard)
        self.page_map: dict[str, QWidget] = {
            "dashboard": self.dashboard,
            "rooms": self.rooms,
            "practice": self.practice,
            "exam": self.exam,
            "result": self.result,
            "history": self.history,
            "profile": self.profile,
        }
        self.rooms.exam_requested.connect(self._request_exam)
        self.rooms.lobby_requested.connect(self._request_lobby)
        self.rooms.results_requested.connect(self._request_results)
        self.rooms.leaderboard_requested.connect(self._request_leaderboard)
        self.practice.exam_ready.connect(self._open_practice_exam)
        self.exam.submitted.connect(self._show_submission)
        self.exam.back_requested.connect(
            lambda: self.show_page(
                "practice" if self.exam.mode == "practice" else "rooms"
            )
        )
        if user.role == "ADMIN":
            self.page_map["questions"] = QuestionBankPage(self.service)
            self.page_map["activity_logs"] = ActivityLogPage(self.service)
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

        self.identity = QLabel(f"{user.label}\n@{user.username} · {value_label(user.role)}")
        self.identity.setObjectName("sideUser")
        self.identity.setWordWrap(True)
        layout.addWidget(self.identity)
        layout.addSpacing(16)

        self.nav_buttons: dict[str, QPushButton] = {}
        nav_items = [
            ("dashboard", "⌂  Tổng quan"),
            ("rooms", "▣  Phòng thi"),
            ("practice", "✦  Luyện tập"),
        ]
        nav_items.extend([("history", "Lịch sử"), ("profile", "Hồ sơ")])
        if user.role == "ADMIN":
            nav_items.append(("questions", "Ngân hàng câu hỏi"))
            nav_items.append(("activity_logs", "Nhật ký hoạt động"))
        for key, text in nav_items:
            button = QPushButton(text)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.clicked.connect(
                lambda _checked=False, target=key: self.show_page(target)
            )
            layout.addWidget(button)
            self.nav_buttons[key] = button

        layout.addStretch()
        note = QLabel("Học tập và thi trực tuyến")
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
        self.topbar_identity = QLabel(f"{user.label}\n@{user.username} · {value_label(user.role)}")
        self.topbar_identity.setObjectName("caption")
        layout.addWidget(self.topbar_identity)
        return topbar

    def show_page(self, key: str) -> None:
        page = self.page_map.get(key)
        if page is None:
            return
        if (
            self.pages.currentWidget() is self.exam
            and page is not self.exam
            and self.exam.mode == "practice"
            and self.exam.questions
            and not self.exam._finished
        ):
            QMessageBox.warning(
                self,
                "Bài luyện tập chưa nộp",
                "Bạn cần nộp bài luyện tập trước khi rời màn hình này.",
            )
            for button in self.nav_buttons.values():
                button.setChecked(False)
            return
        if (
            self.pages.currentWidget() is self.exam
            and page is not self.exam
            and self.exam.is_active_unsubmitted()
        ):
            answer = QMessageBox.question(
                self,
                "Rời màn hình làm bài?",
                "Bài làm chưa được nộp. Chỉ những đáp án đã lưu thành công mới được giữ lại. "
                "Bạn có muốn rời màn hình?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                for button in self.nav_buttons.values():
                    button.setChecked(False)
                return
            self.exam.stop()
        self.pages.setCurrentWidget(page)
        titles = {
            "dashboard": "Tổng quan",
            "questions": "Ngân hàng câu hỏi",
            "activity_logs": "Nhật ký hoạt động",
            "rooms": "Phòng thi",
            "practice": "Luyện tập",
            "exam": "Làm bài",
        }
        titles.update({"history": "Lịch sử", "profile": "Hồ sơ", "result": "Kết quả"})
        if key in ("dashboard", "history", "profile", "rooms", "activity_logs"):
            page.refresh()
        if key == "dashboard":
            self._check_active_exam()
        if isinstance(page, QuestionBankPage):
            page.refresh()
        self.page_title.setText(titles.get(key, "QuizzHub"))
        for nav_key, button in self.nav_buttons.items():
            button.setChecked(nav_key == key)

    def _check_active_exam(self) -> None:
        if hasattr(self.service, "get_my_active_exam"):
            self._main_pending[self.service.get_my_active_exam()] = "active_exam"

    def _request_exam(self, room_id: int) -> None:
        self._main_pending[self.service.get_exam(room_id)] = "exam"

    def _request_lobby(self, room_id: int) -> None:
        self._main_pending[self.service.get_room_lobby(room_id)] = "lobby"

    def _open_practice_exam(self, data: object) -> None:
        if not isinstance(data, dict):
            QMessageBox.warning(self, "Không thể mở đề", "Dữ liệu đề không hợp lệ.")
            return
        try:
            self.exam.load_exam(data, practice=True)
        except ValueError as error:
            QMessageBox.warning(self, "Không thể mở đề", str(error))
            return
        self.show_page("exam")

    def _show_submission(self, data: object, practice: bool, _room_id: int) -> None:
        if not isinstance(data, dict):
            QMessageBox.warning(self, "Lỗi", "Kết quả không hợp lệ.")
            return
        self.dashboard.set_active_exam(None)
        self.result.show_submission(data, practice=practice)
        self.show_page("result")

    def _request_results(self, room_id: int) -> None:
        self._clear_result_requests()
        self._main_pending[self.service.get_room_results(room_id)] = "results"

    def _request_leaderboard(self, room_id: int, offset: int = 0) -> None:
        self._clear_result_requests()
        self._main_pending[self.service.get_leaderboard(room_id, offset=offset)] = "leaderboard"

    def _clear_result_requests(self):
        self._main_pending = {
            key: action for key, action in self._main_pending.items()
            if action not in ("results", "leaderboard")
        }

    def _on_profile_updated(self, raw_user: object) -> None:
        if not isinstance(raw_user, dict) or self.user is None:
            return
        name = raw_user.get("display_name")
        if not isinstance(name, str):
            return
        self.user = LiveUser(self.user.id, self.user.username, self.user.role,
                             self.user.created_at, name)
        identity = f"{self.user.label}\n@{self.user.username} - {value_label(self.user.role)}"
        self.identity.setText(identity)
        self.topbar_identity.setText(identity)
        self.topbar_avatar.set_name(self.user.label)
        self.dashboard.user = self.user
        self.rooms.user = self.user
        self.profile.user = self.user
        self.dashboard.set_display_name(self.user.label)

    def _on_main_success(self, request_id: str, response: object) -> None:
        action = self._main_pending.pop(request_id, None)
        if action is None or self.user is None:
            return
        try:
            data = _wire_data(response)
            if action == "active_exam":
                active_exam = data.get("active_exam")
                self.dashboard.set_active_exam(
                    active_exam if isinstance(active_exam, dict) else None
                )
                if (
                    isinstance(active_exam, dict)
                    and self.pages.currentWidget() is self.dashboard
                ):
                    show_toast(
                        self,
                        "Phát hiện bài thi đang dở — bấm Tiếp tục làm bài để khôi phục.",
                        "info",
                    )
            elif action == "exam":
                self.exam.load_exam(data, practice=False)
                self.show_page("exam")
            elif action == "results":
                self.result.show_room_results(data)
                self.show_page("result")
            elif action == "leaderboard":
                self.result.show_leaderboard(data)
                self.show_page("result")
            elif action == "lobby":
                dialog = LiveLobbyDialog(
                    self.service, data, self, user_id=self.user.id
                )
                dialog.enter_exam_requested.connect(self._request_exam)
                dialog.start_room_requested.connect(self.rooms._start)
                dialog.exec()
                dialog.deleteLater()
        except ValueError as error:
            QMessageBox.warning(self, "Dữ liệu không hợp lệ", str(error))

    def _on_main_failure(self, request_id: str, message: str) -> None:
        action = self._main_pending.pop(request_id, None)
        if action is not None and action != "active_exam":
            QMessageBox.warning(self, "Yêu cầu thất bại", message)

    def _on_event(self, event):
        if self.user is None or not isinstance(event, dict):
            return
        data = event.get("data")
        if not isinstance(data, dict) or type(data.get("room_id")) is not int:
            return
        kind = event.get("type")
        messages = {
            "EVENT_PARTICIPANT_JOINED": "Có thí sinh mới tham gia phòng.",
            "EVENT_ROOM_STARTED": "Phòng thi đã bắt đầu.",
            "EVENT_ROOM_ENDED": "Phòng thi đã kết thúc.",
            "EVENT_EXAM_AUTO_SUBMITTED": "Bài thi đã được tự động nộp.",
        }
        if kind not in messages:
            return
        show_toast(self, messages[kind])
        if self.pages.currentWidget() is self.rooms:
            self.rooms.refresh()
        if (kind in ("EVENT_EXAM_AUTO_SUBMITTED", "EVENT_ROOM_ENDED")
                and self.pages.currentWidget() is self.exam
                and self.exam.mode == "room" and self.exam.room_id == data["room_id"]
                and not self.exam._finished):
            self.exam._expired = True
            self.exam.timer.stop()
            self.exam._update_controls()
            self.exam._send_submission()

    def _on_logged_out(self) -> None:
        self.exam.stop()
        self._main_pending.clear()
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
