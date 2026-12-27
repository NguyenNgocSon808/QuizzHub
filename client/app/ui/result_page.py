"""Result, answer review and leaderboard views."""
from __future__ import annotations

from typing import Any
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from ..user_messages import value_label
from .widgets import SecondaryButton


def _safe_int(value, default=0):
    return value if type(value) is int else default


def _safe_float(value):
    return float(value) if isinstance(value, (int, float)) else 0.0


class LiveResultPage(QWidget):
    rooms_requested = Signal()
    practice_requested = Signal()
    leaderboard_page_requested = Signal(int, int)

    def __init__(self) -> None:
        super().__init__()
        self._practice_result = False
        self._leaderboard_room = 0
        self._leaderboard_offset = 0
        self._leaderboard_limit = 20
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        self.title = QLabel("Kết quả")
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        self.summary = QLabel("Chưa có kết quả để hiển thị.")
        self.summary.setObjectName("subtle")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)
        self.results = QTableWidget(0, 7)
        self.results.setHorizontalHeaderLabels(["Hạng", "Người dùng", "Trạng thái", "Đúng", "Tổng", "Điểm", "Nộp lúc"])
        self.results.setEditTriggers(QTableWidget.NoEditTriggers)
        self.results.verticalHeader().setVisible(False)
        self.results.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.results, 1)
        self.review = QTableWidget(0, 5)
        self.review.setHorizontalHeaderLabels(["Câu", "Nội dung", "Bạn chọn", "Đáp án", "Kết quả"])
        self.review.setEditTriggers(QTableWidget.NoEditTriggers)
        self.review.verticalHeader().setVisible(False)
        self.review.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.review, 1)
        footer = QHBoxLayout()
        self.back_button = SecondaryButton("← Phòng thi")
        self.back_button.clicked.connect(self._go_back)
        footer.addWidget(self.back_button)
        self.previous = SecondaryButton("← Trang trước")
        self.next = SecondaryButton("Trang sau →")
        self.previous.clicked.connect(lambda: self._page(-1))
        self.next.clicked.connect(lambda: self._page(1))
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        self._hide_pager()
        footer.addStretch()
        root.addLayout(footer)

    def show_submission(self, data: dict[str, Any], *, practice: bool) -> None:
        self._hide_pager()
        self._practice_result = practice
        self.title.setText("Kết quả luyện tập" if practice else "Đã nộp bài thi")
        self.back_button.setText("← Luyện tập" if practice else "← Phòng thi")
        self.summary.setText(
            f"Điểm: {_safe_float(data.get('score')):.2f}/10 · "
            f"Đúng {_safe_int(data.get('correct_count'))}/{_safe_int(data.get('total'))} · "
            f"Trạng thái {value_label(data.get('state'))}."
        )
        if not practice:
            self.results.setRowCount(0)
            self.review.setRowCount(0)
            return

        self.results.setRowCount(1)
        summary_cells = [
            "1", str(data.get("username", "Bạn")), value_label(data.get("state")),
            str(data.get("correct_count", "")), str(data.get("total", "")),
            f"{_safe_float(data.get('score')):.2f}", str(data.get("submitted_at") or "—"),
        ]
        for column, text in enumerate(summary_cells):
            self.results.setItem(0, column, QTableWidgetItem(text))

        raw_review = data.get("review")
        review = raw_review if isinstance(raw_review, list) else []
        self.review.setRowCount(len(review))
        for row, value in enumerate(review):
            if not isinstance(value, dict):
                continue
            cells = [
                str(value.get("position", "")), str(value.get("content", "")),
                str(value.get("selected_answer") or "Chưa chọn"),
                str(value.get("correct_answer") or ""),
                "Đúng" if value.get("is_correct") else "Sai/chưa làm",
            ]
            for column, text in enumerate(cells):
                self.review.setItem(row, column, QTableWidgetItem(text))
        self.results.resizeColumnsToContents()
        self.review.resizeColumnsToContents()

    def show_room_results(self, data: dict[str, Any]) -> None:
        self._hide_pager()
        self._practice_result = False
        self.back_button.setText("← Phòng thi")
        room = data.get("room") if isinstance(data.get("room"), dict) else {}
        self.title.setText(f"Kết quả · {room.get('name', '')}")
        scope = str(data.get("scope", "participant"))
        self.summary.setText(
            "Chủ phòng xem toàn bộ kết quả." if scope == "owner" else "Chỉ hiển thị kết quả của bạn sau khi phòng kết thúc."
        )
        raw_results = data.get("results")
        results = raw_results if isinstance(raw_results, list) else []
        self.results.setRowCount(len(results))
        for row, value in enumerate(results):
            if not isinstance(value, dict):
                continue
            cells = [
                str(row + 1), str(value.get("username", "")), value_label(value.get("state")),
                str(value.get("correct_count", "")), str(value.get("total", "")),
                f"{_safe_float(value.get('score')):.2f}", str(value.get("submitted_at") or "—"),
            ]
            for column, text in enumerate(cells):
                self.results.setItem(row, column, QTableWidgetItem(text))
        raw_review = data.get("review")
        review = raw_review if isinstance(raw_review, list) else []
        self.review.setRowCount(len(review))
        for row, value in enumerate(review):
            if not isinstance(value, dict):
                continue
            options = value.get("options") if isinstance(value.get("options"), list) else []
            option_labels = { _safe_int(option.get("id")): f"{option.get('label', '')}. {option.get('content', '')}"
                              for option in options if isinstance(option, dict) }
            selected = option_labels.get(_safe_int(value.get("selected_option_id")), "Chưa chọn")
            correct = option_labels.get(_safe_int(value.get("correct_option_id")), "")
            cells = [
                str(value.get("position", "")), str(value.get("content", "")), selected, correct,
                "Đúng" if value.get("is_correct") else "Sai/chưa làm",
            ]
            for column, text in enumerate(cells):
                self.review.setItem(row, column, QTableWidgetItem(text))
        self.results.resizeColumnsToContents()
        self.review.resizeColumnsToContents()
        if data.get("results_truncated") or data.get("review_truncated"):
            self.summary.setText(self.summary.text() + " Danh sách dài nên chỉ hiển thị một phần dữ liệu.")

    def show_leaderboard(self, data: dict[str, Any]) -> None:
        self._practice_result = False
        self.back_button.setText("← Phòng thi")
        self.title.setText(f"Bảng xếp hạng · {data.get('room_name', '')}")
        self.summary.setText("Bảng xếp hạng chỉ công bố sau khi phòng đã kết thúc.")
        raw_entries = data.get("entries")
        entries = raw_entries if isinstance(raw_entries, list) else []
        self.results.setRowCount(len(entries))
        for row, value in enumerate(entries):
            if not isinstance(value, dict):
                continue
            cells = [
                str(value.get("rank", row + 1)), str(value.get("username", "")), value_label(value.get("state")),
                str(value.get("correct_count", "")), str(value.get("total", "")),
                f"{_safe_float(value.get('score')):.2f}", str(value.get("submitted_at") or "—"),
            ]
            for column, text in enumerate(cells):
                self.results.setItem(row, column, QTableWidgetItem(text))
        self.review.setRowCount(0)
        self.results.resizeColumnsToContents()
        self._leaderboard_room = _safe_int(data.get("room_id"))
        self._leaderboard_offset = _safe_int(data.get("offset"))
        self._leaderboard_limit = _safe_int(data.get("limit"), 20)
        self.previous.setVisible(True)
        self.next.setVisible(True)
        self.previous.setEnabled(self._leaderboard_offset > 0)
        self.next.setEnabled(bool(data.get("has_more")))

    def _hide_pager(self):
        self.previous.hide()
        self.next.hide()

    def _page(self, direction):
        offset = max(0, self._leaderboard_offset + direction * self._leaderboard_limit)
        self.leaderboard_page_requested.emit(self._leaderboard_room, offset)

    def _go_back(self) -> None:
        if self._practice_result:
            self.practice_requested.emit()
        else:
            self.rooms_requested.emit()
