import os
import subprocess
import sys


def test_lobby_button_only_for_owner():
    script = r'''
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QPushButton
from client.app.ui.auth_pages import LiveUser
from client.app.ui.live_main_window import LiveRoomsPage

class Service(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)

app = QApplication([])
service = Service()
room = {"id": 1, "owner_id": 1, "name": "R", "status": "WAITING"}

def actions(user, state, status="WAITING", include_state=True):
    page = LiveRoomsPage(service, user)
    item = dict(room, status=status)
    if include_state:
        item["participant_state"] = state
    page.rooms = [item]
    page._render()
    labels = [button.text() for button in page.table.cellWidget(0, 5).findChildren(QPushButton)]
    page.deleteLater()
    return labels

assert "Sảnh chờ" in actions(LiveUser(1, "owner", "HOST"), None)
assert "Tham gia" not in actions(LiveUser(1, "owner", "HOST"), None)
assert "Tham gia" not in actions(LiveUser(1, "owner", "HOST"), None, include_state=False)
assert "Bắt đầu" in actions(LiveUser(1, "owner", "HOST"), None)
assert "Sảnh chờ" in actions(LiveUser(1, "owner", "HOST"), None, "RUNNING")
assert "Sảnh chờ" not in actions(LiveUser(2, "student", "STUDENT"), "JOINED")
assert "Sảnh chờ" not in actions(LiveUser(2, "student", "STUDENT"), None, include_state=False)
assert "Tham gia" in actions(LiveUser(2, "student", "STUDENT"), None)
assert "Vào thi" in actions(LiveUser(2, "student", "STUDENT"), "IN_PROGRESS", "RUNNING")
'''
    subprocess.run([sys.executable, "-c", script], env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                   check=True, timeout=30)
