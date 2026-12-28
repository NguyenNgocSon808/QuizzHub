"""Standalone history and statistics page for the desktop workspace."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from ..services.tcp_api_service import TcpApiService
from ..user_messages import value_label
from .auth_pages import _response_data
from .widgets import ChartCanvas, MetricCard, SecondaryButton


def _wire_data(response: object) -> dict[str, Any]:
    return _response_data(response)


def _safe_int(value: object, default: int = 0) -> int:
    return value if isinstance(value, int) else default


def _safe_float(value: object, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) else default

class LiveHistoryPage(QWidget):
    PAGE_SIZE = 20

    def __init__(self, service: TcpApiService) -> None:
        super().__init__()
        self.service = service
        self._pending: dict[str, str] = {}
        self._history: list[dict[str, Any]] = []
        self._stats: dict[str, Any] = {}
        self._offset = 0
        self._has_more = False
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        title = QLabel("Lịch sử và thống kê")
        title.setObjectName("pageTitle")
        header.addWidget(title, 1)
        refresh = SecondaryButton("Làm mới")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        root.addLayout(header)
        metrics = QHBoxLayout()
        self.metric_attempts = MetricCard("Bài đã hoàn thành", "0")
        self.metric_average = MetricCard("Điểm trung bình", "0.00/10")
        self.metric_accuracy = MetricCard("Tỷ lệ đúng", "0%")
        self.metric_streak = MetricCard("Chuỗi học", "0 ngày")
        for metric in (self.metric_attempts, self.metric_average, self.metric_accuracy, self.metric_streak):
            metrics.addWidget(metric)
        root.addLayout(metrics)
        charts = QHBoxLayout()
        self.score_chart = ChartCanvas(4.3, 2.4)
        self.topic_chart = ChartCanvas(4.3, 2.4)
        charts.addWidget(self.score_chart, 1)
        charts.addWidget(self.topic_chart, 1)
        root.addLayout(charts)
        self.notice = QLabel()
        self.notice.setObjectName("subtle")
        root.addWidget(self.notice)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Loại", "Tên", "Chủ đề", "Độ khó", "Đúng/Tổng", "Điểm", "Hoàn thành"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        table_header = self.table.horizontalHeader()
        table_header.setStretchLastSection(False)
        table_header.setSectionResizeMode(QHeaderView.ResizeToContents)
        table_header.setSectionResizeMode(1, QHeaderView.Stretch)
        table_header.setSectionResizeMode(2, QHeaderView.Stretch)
        root.addWidget(self.table, 1)
        pager = QHBoxLayout()
        self.prev_page = SecondaryButton("← Trang trước")
        self.prev_page.clicked.connect(self._prev_page)
        self.next_page = SecondaryButton("Trang sau →")
        self.next_page.clicked.connect(self._next_page)
        pager.addWidget(self.prev_page)
        pager.addWidget(self.next_page)
        pager.addStretch()
        root.addLayout(pager)
        self.prev_page.setEnabled(False)
        self.next_page.setEnabled(False)
        self.service.request_succeeded.connect(self._on_success)
        self.service.request_failed.connect(self._on_failure)

    def refresh(self) -> None:
        self._offset = 0
        self._load_page()

    def _load_page(self) -> None:
        self._pending.clear()
        self._load_failed = False
        self.prev_page.setEnabled(False)
        self.next_page.setEnabled(False)
        self._pending[self.service.get_my_stats()] = "stats"
        self._pending[self.service.get_my_history(limit=self.PAGE_SIZE, offset=self._offset)] = "history"
        self.notice.setText("Đang tải lịch sử và thống kê…")

    def _prev_page(self) -> None:
        if self._offset >= self.PAGE_SIZE:
            self._offset -= self.PAGE_SIZE
            self._load_page()

    def _next_page(self) -> None:
        if self._has_more:
            self._offset += self.PAGE_SIZE
            self._load_page()

    @staticmethod
    def aggregate_topic_accuracy(buckets: list[dict[str, Any]]) -> tuple[list[str], list[float]]:
        totals: dict[str, list[int]] = {}
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            topic = str(bucket.get("topic") or "Khác")
            correct = _safe_int(bucket.get("correct_count"))
            total = _safe_int(bucket.get("total"))
            if total <= 0:
                continue
            pair = totals.setdefault(topic, [0, 0])
            pair[0] += correct
            pair[1] += total
        if not totals:
            return ["Chưa có dữ liệu"], [0.0]
        labels = list(totals.keys())
        values = [round(100.0 * totals[label][0] / totals[label][1], 1) for label in labels]
        return labels, values

    def _render(self) -> None:
        self.metric_attempts.set_value(str(_safe_int(self._stats.get("attempts"))))
        self.metric_average.set_value(f"{_safe_float(self._stats.get('average_score')):.2f}/10")
        self.metric_accuracy.set_value(f"{_safe_float(self._stats.get('accuracy_percent')):.1f}%")
        self.metric_streak.set_value(f"{_safe_int(self._stats.get('streak_days'))} ngày")
        self.table.setRowCount(len(self._history))
        for row, attempt in enumerate(self._history):
            cells = [
                value_label(attempt.get("kind")), str(attempt.get("title", "")), str(attempt.get("topic") or "—"),
                value_label(attempt.get("difficulty")),
                f"{_safe_int(attempt.get('correct_count'))}/{_safe_int(attempt.get('total'))}",
                f"{_safe_float(attempt.get('score')):.2f}", str(attempt.get("completed_at", "")),
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row, column, item)
        self.prev_page.setEnabled(not self._pending and self._offset > 0)
        self.next_page.setEnabled(not self._pending and self._has_more)

        score_axis = self.score_chart.axes()
        ordered = list(reversed(self._history))
        scores = [_safe_float(attempt.get("score")) for attempt in ordered]
        if scores:
            score_axis.plot(range(1, len(scores) + 1), scores, marker="o", color="#2563EB")
        else:
            score_axis.text(0.5, 0.5, "Chưa có dữ liệu điểm", ha="center", va="center", color="#64748B", transform=score_axis.transAxes)
        score_axis.set_ylim(0, 10.5)
        score_axis.set_title("Điểm theo thời gian")
        score_axis.set_xlabel("Bài làm")
        score_axis.set_ylabel("Điểm / 10")
        self.score_chart.draw_idle()

        topic_axis = self.topic_chart.axes()
        raw_buckets = self._stats.get("by_topic")
        buckets = raw_buckets if isinstance(raw_buckets, list) else []
        labels, values = self.aggregate_topic_accuracy(buckets)
        topic_axis.bar(labels, values, color="#16A34A")
        topic_axis.set_ylim(0, 100)
        topic_axis.set_title("Tỷ lệ đúng theo chủ đề")
        topic_axis.set_ylabel("% đúng")
        topic_axis.tick_params(axis="x", rotation=18)
        self.topic_chart.draw_idle()

    def _on_success(self, request_id: str, response: object) -> None:
        action = self._pending.pop(request_id, None)
        if action is None:
            return
        try:
            data = _wire_data(response)
            if action == "stats":
                self._stats = data
            else:
                raw_history = data.get("attempts")
                if not isinstance(raw_history, list) or not all(isinstance(item, dict) for item in raw_history):
                    raise ValueError("Dữ liệu lịch sử nhận được chưa hợp lệ. Vui lòng tải lại.")
                self._history = raw_history
                self._has_more = bool(data.get("has_more"))
            self._render()
            if not self._pending and not self._load_failed:
                self.notice.setText(f"Hiển thị {len(self._history)} bài làm (từ mục {self._offset + 1}).")
        except ValueError as error:
            self._load_failed = True
            self.notice.setText(str(error))

    def _on_failure(self, request_id: str, message: str) -> None:
        if self._pending.pop(request_id, None) is not None:
            self._load_failed = True
            self.notice.setText(f"Không thể tải dữ liệu: {message}")
