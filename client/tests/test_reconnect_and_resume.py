"""Client reconnect safety and active-exam resume UI tests for QuizzHub."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading

import pytest

from client.app.services.network_client import NetworkClient, NetworkClientError


def _read_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Peer closed before newline")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def test_network_client_auto_reconnects_after_idle_drop() -> None:
    accepted: list[int] = []
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    host, port = listener.getsockname()

    def server() -> None:
        try:
            # First connection answers PING then immediately closes (simulates idle drop)
            conn1, _ = listener.accept()
            accepted.append(1)
            with conn1:
                req1 = _read_line(conn1)
                conn1.sendall(
                    (
                        json.dumps(
                            {
                                "type": "OK",
                                "request_id": req1["request_id"],
                                "data": {"message": "pong"},
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                )
            # Second connection is opened transparently by NetworkClient retry
            conn2, _ = listener.accept()
            accepted.append(2)
            with conn2:
                req2 = _read_line(conn2)
                conn2.sendall(
                    (
                        json.dumps(
                            {
                                "type": "OK",
                                "request_id": req2["request_id"],
                                "data": {"rooms": []},
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                )
        finally:
            listener.close()

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    client = NetworkClient(str(host), int(port), timeout=2.0)
    try:
        assert client.ping(request_id="p1")["data"]["message"] == "pong"
        resp = client.request("LIST_ROOMS", {}, request_id="r2")
        assert resp["type"] == "OK"
        assert resp["data"] == {"rooms": []}
    finally:
        client.close()
    thread.join(timeout=2.0)
    assert accepted == [1, 2]


def test_network_client_does_not_replay_non_idempotent_on_receive_drop() -> None:
    accepted: list[int] = []
    received_types: list[str] = []
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    listener.settimeout(1.0)
    host, port = listener.getsockname()

    def server() -> None:
        try:
            conn1, _ = listener.accept()
            accepted.append(1)
            with conn1:
                req1 = _read_line(conn1)
                received_types.append(str(req1["type"]))
                conn1.sendall(
                    (
                        json.dumps(
                            {
                                "type": "OK",
                                "request_id": req1["request_id"],
                                "data": {"message": "pong"},
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                )
                # Receive non-idempotent CREATE_ROOM then drop before replying
                req2 = _read_line(conn1)
                received_types.append(str(req2["type"]))
            try:
                conn2, _ = listener.accept()
                accepted.append(2)
                conn2.close()
            except socket.timeout:
                pass
        finally:
            listener.close()

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    client = NetworkClient(str(host), int(port), timeout=2.0)
    try:
        assert client.ping(request_id="p1")["data"]["message"] == "pong"
        with pytest.raises(NetworkClientError):
            client.request(
                "CREATE_ROOM",
                {"name": "Once Only", "duration_seconds": 600, "rules": []},
                request_id="create-1",
            )
    finally:
        client.close()
    thread.join(timeout=2.0)
    assert accepted == [1]
    assert received_types == ["PING", "CREATE_ROOM"]


def test_dashboard_resume_banner_shows_and_triggers_get_exam() -> None:
    script = r'''
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from client.app.ui.auth_pages import LiveUser
from client.app.ui.live_main_window import LiveMainWindow


class FakeService(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)
    event_received = Signal(object)

    def __init__(self):
        super().__init__()
        self.host = "127.0.0.1"
        self.port = 5050
        self.counter = 0
        self.calls = []

    def _next(self, name, *args):
        self.counter += 1
        rid = f"req-{self.counter}"
        self.calls.append((rid, name, args))
        return rid

    def get_my_stats(self): return self._next("get_my_stats")
    def get_my_active_exam(self): return self._next("get_my_active_exam")
    def get_exam(self, room_id): return self._next("get_exam", room_id)
    def close(self): pass


app = QApplication([])
svc = FakeService()
window = LiveMainWindow(svc)
window._on_authenticated(LiveUser(2, "student_recon", "STUDENT"))

# Dashboard entry triggers GET_MY_ACTIVE_EXAM automatically
active_calls = [call for call in svc.calls if call[1] == "get_my_active_exam"]
assert len(active_calls) == 1
assert window.dashboard.resume_card.isHidden()

# Returning an active exam reveals the amber resume banner
active_rid = active_calls[0][0]
svc.request_succeeded.emit(
    active_rid,
    {
        "type": "OK",
        "data": {
            "active_exam": {
                "room_id": 42,
                "room_name": "Kiem tra TCP",
                "questions": [{"question_id": 1}, {"question_id": 2}],
                "saved_answers": [{"question_id": 1, "selected_option_id": 10}],
            }
        },
    },
)
assert not window.dashboard.resume_card.isHidden()
assert "Kiem tra TCP" in window.dashboard.resume_label.text()
assert "1/2" in window.dashboard.resume_label.text()

# Clicking "Tiếp tục làm bài" requests GET_EXAM for room 42
window.dashboard.resume_button.click()
exam_calls = [call for call in svc.calls if call[1] == "get_exam"]
assert len(exam_calls) == 1
assert exam_calls[0][2] == (42,)

# Submitting hides the banner again
window._show_submission(
    {"score": 10.0, "correct_count": 2, "total": 2, "review": []},
    False,
    42,
)
assert window.dashboard.resume_card.isHidden()
window.close()
'''
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=30)
