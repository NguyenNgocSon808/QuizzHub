"""Question bank widgets, ready to mount in the desktop shell."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
    QTableWidget, QTableWidgetItem, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from ..user_messages import value_label
from .widgets import PrimaryButton, SecondaryButton, show_toast


def _response_data(response: object) -> dict[str, Any]:
    if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
        raise ValueError("Dữ liệu nhận được chưa hợp lệ. Vui lòng thử lại.")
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
        buttons.button(QDialogButtonBox.Save).setText("Lưu")
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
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
        self._export_path: Path | None = None
        self._export_rows: list[dict[str, Any]] = []
        self._export_offset = 0
        self._export_filters = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(12)
        header = QHBoxLayout()
        copy = QVBoxLayout()
        title = QLabel("Ngân hàng câu hỏi")
        title.setObjectName("pageTitle")
        copy.addWidget(title)
        subtitle = QLabel("Quản lý nội dung và trạng thái câu hỏi. Chỉ quản trị viên có quyền chỉnh sửa.")
        subtitle.setObjectName("subtle")
        copy.addWidget(subtitle)
        header.addLayout(copy, 1)
        add = PrimaryButton("＋ Thêm câu hỏi")
        add.clicked.connect(self._add)
        header.addWidget(add)
        import_csv_button = SecondaryButton("Nhập CSV")
        import_csv_button.clicked.connect(self._import_csv_file)
        header.addWidget(import_csv_button)
        self.export_csv_button = SecondaryButton("Xuất CSV")
        self.export_csv_button.clicked.connect(self._export_csv)
        header.addWidget(self.export_csv_button)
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
        self.include_inactive = QCheckBox("Hiện câu đã ngừng sử dụng")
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
            f"Bạn muốn {'ngừng sử dụng' if active else 'sử dụng lại'} câu hỏi #{question['id']}?",
            QMessageBox.Yes | QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        request_id = self.service.update_question(int(question["id"]), is_active=not active)
        self._pending[request_id] = action
        self.notice.setText("Đang cập nhật trạng thái…")

    @staticmethod
    def _csv_question_rows(file_name: str) -> list[dict[str, Any]]:
        required = {
            "content", "topic", "difficulty", "option_a", "option_b", "option_c", "option_d",
            "correct_option_index",
        }
        with Path(file_name).open("r", encoding="utf-8-sig", newline="") as source:
            first_line = source.readline()
            separator_hint = first_line.rstrip("\r\n")
            if separator_hint in ("sep=,", "sep=;"):
                delimiter = separator_hint[-1]
                header_offset = 1
            else:
                # Older exports and CSV files saved by Excel may use either delimiter.
                delimiter = next(
                    (candidate for candidate in (",", ";")
                     if required.issubset(next(csv.reader([first_line], delimiter=candidate), []))),
                    ",",
                )
                header_offset = 0
                source.seek(0)
            reader = csv.DictReader(source, delimiter=delimiter)
            if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
                raise ValueError("CSV cần các cột: " + ", ".join(sorted(required)))
            questions: list[dict[str, Any]] = []
            for row in reader:
                line_number = reader.line_num + header_offset
                content = (row.get("content") or "").strip()
                topic = (row.get("topic") or "").strip()
                difficulty = (row.get("difficulty") or "").strip()
                options = [(row.get(f"option_{letter}") or "").strip() for letter in "abcd"]
                correct_raw = (row.get("correct_option_index") or "").strip().upper()
                if correct_raw in {"A", "B", "C", "D"}:
                    correct_index = "ABCD".index(correct_raw)
                else:
                    try:
                        correct_index = int(correct_raw)
                    except ValueError as error:
                        raise ValueError(f"Dòng {line_number}: đáp án đúng (correct_option_index) cần là số 0–3 hoặc chữ A–D.") from error
                if not content or not topic or difficulty not in {"easy", "medium", "hard"} or not all(options):
                    raise ValueError(
                        f"Dòng {line_number}: cần có nội dung (content), chủ đề (topic), độ khó (difficulty: easy = Dễ, medium = Trung bình, hard = Khó) và đủ bốn đáp án."
                    )
                if correct_index not in range(4):
                    raise ValueError(f"Dòng {line_number}: đáp án đúng (correct_option_index) cần là số 0–3 tương ứng A–D.")
                active_raw = (row.get("is_active") or "1").strip()
                if active_raw not in ("0", "1"):
                    raise ValueError(f"Dòng {line_number}: cột trạng thái (is_active) cần là 1 (đang sử dụng) hoặc 0 (ngừng sử dụng).")
                questions.append({
                    "content": content,
                    "topic": topic,
                    "difficulty": difficulty,
                    "options": options,
                    "correct_option_index": correct_index,
                    "explanation": (row.get("explanation") or "").strip(),
                    "is_active": int(active_raw),
                })
        if not questions:
            raise ValueError("CSV không có câu hỏi nào.")
        if len(questions) > 100:
            raise ValueError("Mỗi lần nhập tối đa 100 câu hỏi. Vui lòng chia tệp lớn thành nhiều tệp nhỏ hơn.")
        return questions

    def _import_csv_file(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(self, "Chọn tệp CSV câu hỏi", "", "Tệp CSV (*.csv)")
        if not file_name:
            return
        try:
            questions = self._csv_question_rows(file_name)
        except OSError:
            QMessageBox.warning(self, "Không thể mở tệp", "Không đọc được tệp CSV. Vui lòng kiểm tra tệp có tồn tại và bạn có quyền mở tệp.")
            return
        except ValueError as error:
            QMessageBox.warning(self, "CSV không hợp lệ", str(error))
            return
        request_id = self.service.import_questions(questions)
        self._pending[request_id] = "import_csv"
        self.notice.setText(f"Đang nhập {len(questions)} câu hỏi từ CSV…")

    def _export_csv(self) -> None:
        file_name, _ = QFileDialog.getSaveFileName(
            self, "Xuất ngân hàng câu hỏi", "questions.csv", "Tệp CSV (*.csv)"
        )
        if not file_name:
            return
        output = Path(file_name)
        if output.suffix.lower() != ".csv":
            output = output.with_suffix(".csv")
        self.export_csv_button.setEnabled(False)
        self._export_filters = dict(
            query=self.query.text().strip(), topic=self.topic.text().strip(),
            difficulty=str(self.difficulty.currentData()),
            include_inactive=self.include_inactive.isChecked(),
        )
        self._export_path = output
        self._export_rows = []
        self._export_offset = 0
        self._request_export_page()

    def _request_export_page(self) -> None:
        request_id = self.service.list_questions(
            **self._export_filters,
            limit=20,
            offset=self._export_offset,
        )
        self._pending[request_id] = "export"
        self.notice.setText("Đang lấy dữ liệu để xuất CSV…")

    def _write_export_csv(self) -> None:
        if self._export_path is None:
            return
        fields = [
            "content", "topic", "difficulty", "option_a", "option_b", "option_c", "option_d",
            "correct_option_index", "explanation", "is_active",
        ]
        try:
            with self._export_path.open("w", encoding="utf-8-sig", newline="") as destination:
                # Explicit delimiter hint allows Excel to open the file as separate columns.
                destination.write("sep=;\r\n")
                writer = csv.DictWriter(destination, fieldnames=fields, delimiter=";")
                writer.writeheader()
                for question in self._export_rows:
                    raw_options = question.get("options")
                    options = raw_options if isinstance(raw_options, list) else []
                    option_contents = [
                        str(option.get("content", "")) if isinstance(option, dict) else str(option)
                        for option in options
                    ]
                    option_contents.extend([""] * (4 - len(option_contents)))
                    writer.writerow({
                        "content": question.get("content", ""),
                        "topic": question.get("topic", ""),
                        "difficulty": question.get("difficulty", ""),
                        "option_a": option_contents[0],
                        "option_b": option_contents[1],
                        "option_c": option_contents[2],
                        "option_d": option_contents[3],
                        "correct_option_index": question.get("correct_option_index", 0),
                        "explanation": question.get("explanation", ""),
                        "is_active": 1 if question.get("is_active") else 0,
                    })
        except OSError:
            self._reset_export()
            QMessageBox.warning(self, "Không thể xuất CSV", "Không ghi được tệp CSV. Hãy đóng tệp nếu đang mở trong Excel hoặc chọn thư mục lưu khác.")
            return
        self.notice.setText(f"Đã xuất {len(self._export_rows)} câu hỏi vào {self._export_path.name}.")
        show_toast(self, "Đã xuất CSV thành công.")
        self._reset_export()

    def _reset_export(self):
        self._export_path = None
        self._export_rows = []
        self.export_csv_button.setEnabled(True)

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
                value_label(question.get("difficulty")),
                correct_letter,
                "Hoạt động" if question.get("is_active") else "Ngừng sử dụng",
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
            actions = QToolButton()
            actions.setText("⋯")
            menu = QMenu(actions)
            edit = menu.addAction("Sửa câu hỏi")
            edit.triggered.connect(lambda _checked=False, item=question: self._edit(item))
            status = menu.addAction("Ngừng sử dụng" if question.get("is_active") else "Sử dụng lại")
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
                    raise ValueError("Dữ liệu câu hỏi nhận được chưa hợp lệ. Vui lòng tải lại.")
                self.questions = raw_questions
                self._has_more = bool(data.get("has_more"))
                self.notice.setText(f"Hiển thị {len(self.questions)} câu hỏi · trang từ vị trí {self.offset + 1}")
                self._render()
            except ValueError as error:
                self.notice.setText(str(error))
            return
        if action == "export":
            try:
                data = _response_data(response)
                raw_questions = data.get("questions")
                if not isinstance(raw_questions, list) or not all(isinstance(item, dict) for item in raw_questions):
                    raise ValueError("Dữ liệu câu hỏi nhận được chưa hợp lệ. Vui lòng tải lại.")
                self._export_rows.extend(raw_questions)
                if bool(data.get("has_more")):
                    self._export_offset += len(raw_questions)
                    self._request_export_page()
                else:
                    self._write_export_csv()
            except ValueError as error:
                self._reset_export()
                self.notice.setText(str(error))
            return
        messages = {
            "import_csv": "Đã nhập câu hỏi từ tệp CSV thành công.",
            "create": "Đã tạo câu hỏi.",
            "update": "Đã cập nhật câu hỏi.",
            "disable": "Đã ngừng sử dụng câu hỏi.",
            "enable": "Đã cho phép sử dụng lại câu hỏi.",
        }
        message = messages.get(action, "Đã hoàn tất.")
        self.notice.setText(message)
        self.refresh()

    def _on_failure(self, request_id: str, message: str) -> None:
        action = self._pending.pop(request_id, None)
        if action == "export":
            self._reset_export()
        if action is not None:
            self.notice.setText(f"Không thể hoàn tất: {message}")
            QMessageBox.warning(self, "Yêu cầu thất bại", message)
