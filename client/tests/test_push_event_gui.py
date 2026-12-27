import os
import subprocess
import sys


def test_lobby_refreshes_only_for_its_room():
    script = r'''
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from client.app.ui.live_main_window import LiveLobbyDialog

class Service(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)
    event_received = Signal(object)
    def __init__(self):
        super().__init__()
        self.calls = []
    def get_room_lobby(self, room_id):
        self.calls.append(room_id)
        return str(len(self.calls))

app = QApplication([])
service = Service()
dialog = LiveLobbyDialog(service, {"room": {"id": 1, "name": "R", "status": "WAITING"}, "participants": []})
dialog.show()
service.event_received.emit({"type": "EVENT_PARTICIPANT_JOINED", "data": {"room_id": 2}})
assert service.calls == []
service.event_received.emit({"type": "EVENT_PARTICIPANT_JOINED", "data": {"room_id": 1}})
assert service.calls == [1]
dialog.close()
service.event_received.emit({"type": "EVENT_ROOM_STARTED", "data": {"room_id": 1}})
assert service.calls == [1]
'''
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=30)
