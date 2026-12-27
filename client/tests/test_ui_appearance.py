"""Check dialog contrast and room button layout under desktop scaling."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scale", ["1", "1.5"])
def test_room_actions_and_dialogs_remain_readable(scale):
    script = '''
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QPushButton, QWidget, QMessageBox
from PySide6.QtTest import QTest
from client.app.ui.design import APP_QSS
from client.app.ui.auth_pages import LiveUser
from client.app.ui.live_main_window import CreateRoomDialog, LiveRoomsPage
from client.app.ui.question_bank import QuestionDialog
from client.app.ui.translations import VietnameseTranslator
from client.app.ui.widgets.design_widgets import ToastNotification

class Service(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)

app = QApplication([])
translator = VietnameseTranslator(app)
app.installTranslator(translator)
box = QMessageBox(QMessageBox.Question, "Xác nhận", "Tiếp tục?", QMessageBox.Yes | QMessageBox.No)
assert box.button(QMessageBox.Yes).text() == "Có"
assert box.button(QMessageBox.No).text() == "Không"
app.setStyle("Fusion")
palette = app.palette()
palette.setColor(QPalette.Window, QColor("#202020"))
palette.setColor(QPalette.Base, QColor("#202020"))
app.setPalette(palette)
app.setStyleSheet(APP_QSS)
for dialog in (CreateRoomDialog(), QuestionDialog()):
    dialog.show()
    app.processEvents()
    assert dialog.palette().color(QPalette.Window).lightness() > 220
    assert dialog.palette().color(QPalette.WindowText).lightness() < 100
    dialog.close()

service = Service()
page = LiveRoomsPage(service, LiveUser(1, "host", "HOST"))
page.resize(1000, 500)
page.rooms = [
    {"id": 1, "owner_id": 1, "name": "Owned", "owner_name": "host", "status": "ENDED", "participant_state": None},
    {"id": 2, "owner_id": 2, "name": "Outside", "owner_name": "other", "status": "ENDED", "participant_state": None},
    {"id": 3, "owner_id": 1, "name": "Waiting", "owner_name": "host", "status": "WAITING", "participant_state": None},
]
page.show()
page._render()
app.processEvents()
action_width = page.table.columnWidth(5)
name_width = page.table.columnWidth(0)
for width in (1100, 1400):
    page.resize(width, 500)
    app.processEvents()
    assert page.table.columnWidth(5) == action_width
assert page.table.columnWidth(0) > name_width
for row in range(3):
    cell = page.table.cellWidget(row, 5)
    for button in cell.findChildren(QPushButton):
        assert button.width() >= button.sizeHint().width()
        assert button.height() >= button.sizeHint().height()
        assert cell.rect().contains(button.geometry())
requested = []
page.leaderboard_requested.connect(requested.append)
page.table.cellWidget(1, 5).findChild(QPushButton).click()
assert requested == [2]
page.close()

host = QWidget()
host.resize(900, 600)
host.show()
message = "Phòng thi đã kết thúc và các bài đã được chấm. Bạn có thể xem kết quả và bảng xếp hạng."
toast = ToastNotification(host, message)
toast.show_for()
app.processEvents()
for width in (900, 360, 700):
    host.resize(width, 600)
    app.processEvents()
    label = toast.text_label
    measured = label.fontMetrics().boundingRect(0, 0, label.width(), 2000, Qt.TextWordWrap, message)
    assert label.text() == message
    assert label.height() >= measured.height()
    assert toast.rect().contains(label.geometry())
    assert host.rect().contains(toast.geometry())
assert toast.isVisible()
QTest.qWait(5300)
assert host._active_toasts == []
for index in range(4):
    ToastNotification(host, f"Thông báo {index}").show_for()
app.processEvents()
assert len(host._active_toasts) == 3
active = list(host._active_toasts)
for first, second in zip(active, active[1:]):
    assert not first.geometry().intersects(second.geometry())
for item in active:
    item.close_button.click()
assert host._active_toasts == []
host.close()
'''
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[2],
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale),
        check=True,
        timeout=30,
    )
