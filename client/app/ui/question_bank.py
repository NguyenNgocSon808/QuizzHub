"""Question bank widgets, ready to mount in the desktop shell."""
from __future__ import annotations

from typing import Any
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
    QTableWidget, QTableWidgetItem, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from .widgets import PrimaryButton, SecondaryButton


def _response_data(response: object) -> dict[str, Any]:
    if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
        raise ValueError("Server returned an invalid success response")
    return response["data"]


class QuestionDialog(QDialog):
    def __init__(self, question: dict[str, Any] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sửa câu hỏi" if question else "Thêm câu hỏi")
        self.resize(640, 580)
        layout = QVBoxLayout(self)
        title = QLabel("Cập nhật câu hỏi" if question else "Thêm câu hỏi mới")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        form = QFormLayout()
        self.content = QTextEdit()
        self.content.setFixedHeight(72)
        self.options = [QLineEdit() for _ in range(4)]
        self.correct_index = QComboBox()
        self.correct_index.addItems(["A", "B", "C", "D"])
        self.topic = QLineEdit()
        self.topic.setPlaceholderText("Ví dụ: TCP Socket")
        self.difficulty = QComboBox()
        self.difficulty.addItem("Dễ", "easy")
        self.difficulty.addItem("Trung bình", "medium")
        self.difficulty.addItem("Khó", "hard")
        self.explanation = QTextEdit()
        self.explanation.setFixedHeight(64)
        form.addRow("Nội dung *", self.content)
        for index, option in enumerate(self.options):
            option.setPlaceholderText(f"Đáp án {chr(65 + index)}")
            form.addRow(f"Đáp án {chr(65 + index)} *", option)
        form.addRow("Đáp án đúng", self.correct_index)
        form.addRow("Chủ đề *", self.topic)
        form.addRow("Độ khó", self.difficulty)
        form.addRow("Giải thích", self.explanation)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setStyleSheet("color:#DC2626;font-size:12px;")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if question is not None:
            self._load(question)

    def _load(self, question: dict[str, Any]) -> None:
        self.content.setPlainText(str(question.get("content", "")))
        options = question.get("options", [])
        if isinstance(options, list):
            for field, option in zip(self.options, options):
                field.setText(str(option.get("content", "")) if isinstance(option, dict) else str(option))
        correct = question.get("correct_option_index", 0)
        self.correct_index.setCurrentIndex(correct if isinstance(correct, int) and 0 <= correct < 4 else 0)
        self.topic.setText(str(question.get("topic", "")))
        difficulty_index = self.difficulty.findData(question.get("difficulty"))
        self.difficulty.setCurrentIndex(difficulty_index if difficulty_index >= 0 else 0)
        self.explanation.setPlainText(str(question.get("explanation", "")))

    def _validate_and_accept(self) -> None:
        data = self.question_data()
        if not data["content"].strip() or not data["topic"].strip() or not all(data["options"]):
            self.error.setText("Nội dung, chủ đề và đủ bốn đáp án là bắt buộc.")
            return
        self.accept()

    def question_data(self) -> dict[str, Any]:
        return {
            "content": self.content.toPlainText().strip(),
            "topic": self.topic.text().strip(),
            "difficulty": str(self.difficulty.currentData()),
            "options": [field.text().strip() for field in self.options],
            "correct_option_index": self.correct_index.currentIndex(),
            "explanation": self.explanation.toPlainText().strip(),
        }


class QuestionBankPage(QWidget):
    back_to_dashboard = Signal()

    def __init__(self, service) -> None:
        super().__init__()
        self.service = service
        self.questions: list[dict[str, Any]] = []
        self.offset = 0
        self._pending: dict[str, str] = {}
        self._has_more = False
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(12)
        header = QHBoxLayout()
        copy = QVBoxLayout()
        title = QLabel("Ngân hàng câu hỏi")
        title.setObjectName("pageTitle")
        copy.addWidget(title)
        subtitle = QLabel("Dữ liệu đọc và ghi trực tiếp qua TCP server; chỉ ADMIN có quyền thao tác.")
        subtitle.setObjectName("subtle")
        copy.addWidget(subtitle)
        header.addLayout(copy, 1)
        add = PrimaryButton("＋ Thêm câu hỏi")
        add.clicked.connect(self._add)
        header.addWidget(add)
        root.addLayout(header)

        filters = QFrame()
        filters.setObjectName("sectionCard")
        filter_layout = QHBoxLayout(filters)
        filter_layout.setContentsMargins(12, 10, 12, 10)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Tìm theo nội dung")
        self.query.returnPressed.connect(self._apply_filters)
        self.topic = QLineEdit()
        self.topic.setPlaceholderText("Chủ đề (tùy chọn)")
        self.topic.returnPressed.connect(self._apply_filters)
        self.difficulty = QComboBox()
        self.difficulty.addItem("Mọi độ khó", "")
        self.difficulty.addItem("Dễ", "easy")
        self.difficulty.addItem("Trung bình", "medium")
        self.difficulty.addItem("Khó", "hard")
        self.difficulty.currentIndexChanged.connect(self._apply_filters)
        self.include_inactive = QCheckBox("Hiện câu đã disable")
        self.include_inactive.setChecked(True)
        self.include_inactive.toggled.connect(self._apply_filters)
        refresh = SecondaryButton("Lọc")
        refresh.clicked.connect(self._apply_filters)
        filter_layout.addWidget(self.query, 3)
        filter_layout.addWidget(self.topic, 2)
        filter_layout.addWidget(self.difficulty)
        filter_layout.addWidget(self.include_inactive)
        filter_layout.addWidget(refresh)
        root.addWidget(filters)

        self.notice = QLabel("Đang tải câu hỏi…")
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["ID", "Nội dung", "Chủ đề", "Độ khó", "Đúng", "Trạng thái", ""])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.verticalHeader().setMinimumSectionSize(42)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)
        pagination = QHBoxLayout()
        self.previous = SecondaryButton("← Trước")
        self.previous.clicked.connect(self._previous)
        self.next = SecondaryButton("Sau →")
        self.next.clicked.connect(self._next)
        pagination.addWidget(self.previous)
        pagination.addWidget(self.next)
        pagination.addStretch()
        root.addLayout(pagination)

        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)

    def _apply_filters(self) -> None:
        self.offset = 0
        self.refresh()

    def _previous(self) -> None:
        if self.offset >= 20:
            self.offset -= 20
            self.refresh()

    def _next(self) -> None:
        if self._has_more:
            self.offset += 20
            self.refresh()

    def refresh(self) -> None:
        self.notice.setText("Đang tải câu hỏi…")
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self._pending = {key: action for key, action in self._pending.items() if action != "list"}
        request_id = self.service.list_questions(
            query=self.query.text().strip(),
            topic=self.topic.text().strip(),
            difficulty=str(self.difficulty.currentData()),
            include_inactive=self.include_inactive.isChecked(),
            limit=20,
            offset=self.offset,
        )
        self._pending[request_id] = "list"

    def _add(self) -> None:
        dialog = QuestionDialog(parent=self)
        if dialog.exec() == QDialog.Accepted:
            request_id = self.service.create_question(dialog.question_data())
            self._pending[request_id] = "create"
            self.notice.setText("Đang tạo câu hỏi…")

    def _edit(self, question: dict[str, Any]) -> None:
        dialog = QuestionDialog(question, self)
        if dialog.exec() == QDialog.Accepted:
            request_id = self.service.update_question(int(question["id"]), question=dialog.question_data())
            self._pending[request_id] = "update"
            self.notice.setText("Đang cập nhật câu hỏi…")

    def _toggle_active(self, question: dict[str, Any]) -> None:
        active = bool(question.get("is_active"))
        action = "disable" if active else "enable"
        if QMessageBox.question(
            self,
            "Xác nhận",
            f"Bạn muốn {'disable' if active else 'enable'} câu hỏi #{question['id']}?",
            QMessageBox.Yes | QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        request_id = self.service.update_question(int(question["id"]), is_active=not active)
        self._pending[request_id] = action
        self.notice.setText("Đang cập nhật trạng thái…")

    def _render(self) -> None:
        self.table.setRowCount(len(self.questions))
        for row, question in enumerate(self.questions):
            content = str(question.get("content", ""))
            raw_idx = question.get("correct_option_index")
            correct_letter = chr(65 + raw_idx) if isinstance(raw_idx, int) and 0 <= raw_idx <= 3 else "?"
            values = [
                str(question.get("id", "")),
                content[:90] + ("…" if len(content) > 90 else ""),
                str(question.get("topic", "")),
                str(question.get("difficulty", "")),
                correct_letter,
                "Hoạt động" if question.get("is_active") else "Đã disable",
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
            actions = QToolButton()
            actions.setText("⋯")
            menu = QMenu(actions)
            edit = menu.addAction("Sửa câu hỏi")
            edit.triggered.connect(lambda _checked=False, item=question: self._edit(item))
            status = menu.addAction("Disable" if question.get("is_active") else "Enable")
            status.triggered.connect(lambda _checked=False, item=question: self._toggle_active(item))
            actions.setMenu(menu)
            actions.setPopupMode(QToolButton.InstantPopup)
            self.table.setCellWidget(row, 6, actions)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, 430)
        self.previous.setEnabled(self.offset > 0)
        self.next.setEnabled(self._has_more)

    def _on_success(self, request_id: str, response: object) -> None:
        action = self._pending.pop(request_id, None)
        if action is None:
            return
        if action == "list":
            try:
                data = _response_data(response)
                raw_questions = data.get("questions")
                if not isinstance(raw_questions, list) or not all(isinstance(item, dict) for item in raw_questions):
                    raise ValueError("Server returned invalid question data")
                self.questions = raw_questions
                self._has_more = bool(data.get("has_more"))
                self.notice.setText(f"Hiển thị {len(self.questions)} câu hỏi · trang từ vị trí {self.offset + 1}")
                self._render()
            except ValueError as error:
                self.notice.setText(str(error))
            return
        messages = {
            "create": "Đã tạo câu hỏi.",
            "update": "Đã cập nhật câu hỏi.",
            "disable": "Đã disable câu hỏi.",
            "enable": "Đã enable câu hỏi.",
        }
        message = messages.get(action, "Đã hoàn tất.")
        self.notice.setText(message)
        self.refresh()

    def _on_failure(self, request_id: str, message: str) -> None:
        if self._pending.pop(request_id, None) is not None:
            self.notice.setText(f"Không thể hoàn tất: {message}")
            QMessageBox.warning(self, "Yêu cầu thất bại", message)
