from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QThread, QTimer

from client.app.services.tcp_api_service import TcpApiService


def _read_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Client closed the connection before its request")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def _send_json(connection: socket.socket, payload: dict[str, object]) -> None:
    connection.sendall((json.dumps(payload) + "\n").encode("utf-8"))


def test_tcp_api_service_runs_auth_in_worker_thread_and_tracks_session_token() -> None:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    host, port = listener.getsockname()
    server_errors: list[BaseException] = []

    def fake_server() -> None:
        try:
            connection, _ = listener.accept()
            with connection:
                reg = _read_line(connection)
                assert reg["type"] == "REGISTER"
                _send_json(
                    connection,
                    {
                        "type": "OK",
                        "request_id": reg["request_id"],
                        "data": {"user": {"id": 1, "username": "son_gui", "role": "STUDENT"}},
                    },
                )

                bad_login = _read_line(connection)
                assert bad_login["type"] == "LOGIN"
                _send_json(
                    connection,
                    {
                        "type": "ERROR",
                        "request_id": bad_login["request_id"],
                        "error": {"code": "UNAUTHORIZED", "message": "Invalid username or password"},
                    },
                )

                ok_login = _read_line(connection)
                assert ok_login["type"] == "LOGIN"
                time.sleep(0.05)  # simulate slow server; GUI thread must stay unblocked
                _send_json(
                    connection,
                    {
                        "type": "OK",
                        "request_id": ok_login["request_id"],
                        "data": {
                            "token": "a" * 64,
                            "expires_at": "2026-12-25 00:00:00",
                            "user": {
                                "id": 1,
                                "username": "son_gui",
                                "display_name": "son_gui",
                                "role": "STUDENT",
                            },
                        },
                    },
                )

                results = _read_line(connection)
                assert results["type"] == "GET_ROOM_RESULTS"
                assert results["token"] == "a" * 64
                assert results["payload"] == {"room_id": 7}
                _send_json(connection, {
                    "type": "OK", "request_id": results["request_id"],
                    "data": {"scope": "participant", "results": []},
                })

                logout = _read_line(connection)
                assert logout["type"] == "LOGOUT"
                assert logout["token"] == "a" * 64
                _send_json(
                    connection,
                    {
                        "type": "OK",
                        "request_id": logout["request_id"],
                        "data": {"logged_out": True},
                    },
                )
        except BaseException as exc:  # pragma: no cover
            server_errors.append(exc)
        finally:
            listener.close()

    thread = threading.Thread(target=fake_server, daemon=True)
    thread.start()

    app = QCoreApplication.instance() or QCoreApplication([])
    service = TcpApiService(str(host), int(port), timeout=2.0)
    assert service._worker.thread() is not QThread.currentThread()

    succeeded: dict[str, object] = {}
    failed: dict[str, str] = {}
    loop = QEventLoop()

    def _on_ok(req_id: str, resp: object) -> None:
        succeeded[req_id] = resp
        if loop.isRunning():
            loop.quit()

    def _on_err(req_id: str, msg: str) -> None:
        failed[req_id] = msg
        if loop.isRunning():
            loop.quit()

    service.request_succeeded.connect(_on_ok)
    service.request_failed.connect(_on_err)

    def wait_for(req_id: str) -> None:
        if req_id in succeeded or req_id in failed:
            return
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(2500)
        while req_id not in succeeded and req_id not in failed and timer.isActive():
            loop.exec()
        timer.stop()

    try:
        reg_id = service.register("son_gui", "StrongPass123", "STUDENT")
        wait_for(reg_id)
        assert reg_id in succeeded
        assert not service.authenticated

        bad_id = service.login("son_gui", "WrongPass123")
        wait_for(bad_id)
        assert failed[bad_id] == "Tên đăng nhập hoặc mật khẩu chưa đúng. Vui lòng kiểm tra lại."
        assert not service.authenticated

        ok_id = service.login("son_gui", "StrongPass123")
        wait_for(ok_id)
        assert ok_id in succeeded
        assert service.authenticated
        assert service.token == "a" * 64

        result_id = service.get_room_results(7)
        wait_for(result_id)
        assert succeeded[result_id]["data"]["scope"] == "participant"

        out_id = service.logout()
        wait_for(out_id)
        assert out_id in succeeded
        assert not service.authenticated
        assert service.token is None
    finally:
        service.close()
        thread.join(timeout=2.0)

    assert not server_errors


def test_live_auth_and_main_window_end_to_end_with_live_c_gateway() -> None:
    server_dir = Path(__file__).resolve().parents[2] / "server"
    binary = server_dir / "build" / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")
    assert binary.exists(), f"Missing server binary: {binary}; run make first"

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "gui_auth.db"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = int(probe.getsockname()[1])

        env = dict(os.environ, QUIZZHUB_DB_PATH=str(db_path))
        server = subprocess.Popen(
            [str(binary), str(port)],
            cwd=server_dir,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3) as conn:
                        conn.sendall(b'{"type":"PING","request_id":"ready","payload":{}}\n')
                        if _read_line(conn).get("type") == "OK":
                            break
                except (OSError, AssertionError, ValueError):
                    time.sleep(0.05)
            else:
                raise AssertionError("Server did not start in time")

            import contextlib
            import sqlite3
            sys.path.insert(0, str(server_dir))
            from backend.common import hash_password

            with contextlib.closing(sqlite3.connect(db_path)) as db:
                db.execute(
                    "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'ADMIN')",
                    ("gui_admin", hash_password("AdminPass123")),
                )
                db.commit()

            script = f"""
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from client.app.services.tcp_api_service import TcpApiService
from client.app.ui.live_main_window import LiveMainWindow

app = QApplication([])
service = TcpApiService("127.0.0.1", {port}, timeout=3.0)
window = LiveMainWindow(service)
window.show()

def wait_until(cond, ms=3000):
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: cond() and loop.quit())
    timer.start(20)
    QTimer.singleShot(ms, loop.quit)
    if not cond():
        loop.exec()
    timer.stop()
    assert cond(), "Timed out waiting for UI condition"

# 1. Register through LiveAuthPage
window.auth.register_username.setText("gui_student")
window.auth.register_password.setText("GuiPass123")
window.auth.register_confirm.setText("GuiPass123")
window.auth._register()
wait_until(lambda: "#16A34A" in window.auth.login_notice.styleSheet())
assert window.auth.stack.currentIndex() == 0

# 2. Wrong password displays red error and stays on auth screen
window.auth.login_password.setText("WrongPass123")
window.auth._login()
wait_until(lambda: "#DC2626" in window.auth.login_notice.styleSheet() and bool(window.auth.login_notice.text()))
assert window.user is None
assert not service.authenticated

# 3. Valid login opens LiveDashboardPage inside LiveMainWindow
window.auth.login_password.setText("GuiPass123")
window.auth._login()
wait_until(lambda: window.user is not None and window.root.currentIndex() == 1)
assert window.user.username == "gui_student"
assert service.authenticated
assert "questions" not in window.nav_buttons
assert "questions" not in window.page_map
assert "activity_logs" not in window.nav_buttons
assert "activity_logs" not in window.page_map
assert "gui_student" in window.dashboard.session_label.text()

# 4. Logout revokes session and returns cleanly to auth page
window.dashboard._logout()
wait_until(lambda: window.user is None and window.root.currentWidget() is window.auth)
assert not service.authenticated

# 5. ADMIN cannot be self-registered in UI; log in with a server-provisioned ADMIN.
assert window.auth.register_role.findData("ADMIN") == -1
window.auth.login_username.setText("gui_admin")
window.auth.login_password.setText("AdminPass123")
window.auth._login()
wait_until(lambda: window.user is not None and window.user.role == "ADMIN")
window.nav_buttons["activity_logs"].click()
logs = window.page_map["activity_logs"]
wait_until(lambda: logs._request_id is None)
assert window.pages.currentWidget() is logs
assert logs.table.rowCount() > 0
logs.actor.setText("gui_admin")
logs.action.setCurrentIndex(logs.action.findData("LOGIN_SUCCESS"))
logs.group.setCurrentIndex(logs.group.findData("account"))
logs.refresh()
wait_until(lambda: logs._request_id is None)
assert logs.table.rowCount() == 1
assert logs.table.item(0, 1).text() == "gui_admin"
assert logs.table.item(0, 2).toolTip() == "LOGIN_SUCCESS"
assert logs.date_from.isEnabled() and logs.date_to.isEnabled()
logs.period.setCurrentIndex(logs.period.findData("all"))
logs.date_from.setDate(logs.date_from.date().addDays(-1))
assert logs.period.currentData() == "custom"
logs.refresh()
wait_until(lambda: logs._request_id is None)
assert logs.table.rowCount() == 1
logs.period.setCurrentIndex(logs.period.findData("today"))
assert logs.date_from.date() == logs.date_to.date()
logs.actor.setText("gui_student")
logs.group.setCurrentIndex(logs.group.findData("security"))
logs.action.setCurrentIndex(logs.action.findData("LOGIN_FAILED"))
logs.refresh()
wait_until(lambda: logs._request_id is None)
assert logs.table.rowCount() == 1
assert logs.table.item(0, 2).toolTip() == "LOGIN_FAILED"
window.nav_buttons["questions"].click()
bank = window.page_map["questions"]
wait_until(lambda: not bank._pending)
assert window.pages.currentWidget() is bank
assert bank.table.rowCount() == 0

# Create through the real service, then filter and edit through the page.
from client.app.ui.question_bank import QuestionDialog
from PySide6.QtWidgets import QDialog, QMessageBox
def add_question():
    dialog = app.activeModalWidget()
    assert isinstance(dialog, QuestionDialog)
    dialog.content.setPlainText("Which protocol is connection oriented?")
    dialog.topic.setText("TCP Socket")
    for field, value in zip(dialog.options, ["TCP", "UDP", "IP", "ARP"]):
        field.setText(value)
    dialog._validate_and_accept()
QTimer.singleShot(0, add_question)
bank._add()
wait_until(lambda: not bank._pending and bank.table.rowCount() == 1)
assert bank.questions[0]["correct_option_index"] == 0
def edit_question():
    dialog = app.activeModalWidget()
    assert isinstance(dialog, QuestionDialog)
    dialog.content.setPlainText("Updated TCP question")
    dialog.correct_index.setCurrentIndex(1)
    dialog._validate_and_accept()
QTimer.singleShot(0, edit_question)
bank._edit(bank.questions[0])
wait_until(lambda: not bank._pending and bank.questions[0]["content"] == "Updated TCP question")
assert bank.questions[0]["correct_option_index"] == 1
bank.query.setText("no match")
bank._apply_filters()
wait_until(lambda: not bank._pending and bank.table.rowCount() == 0)
bank.query.clear()
bank._apply_filters()
wait_until(lambda: not bank._pending and bank.table.rowCount() == 1)
original_question = QMessageBox.question
QMessageBox.question = lambda *args, **kwargs: QMessageBox.Yes
try:
    bank._toggle_active(bank.questions[0])
    wait_until(lambda: not bank._pending and bank.questions[0]["is_active"] == 0)
finally:
    QMessageBox.question = original_question
bank.include_inactive.setChecked(False)
wait_until(lambda: not bank._pending and bank.table.rowCount() == 0)
# Standalone history page uses the real authenticated service.
from client.app.ui.history_page import LiveHistoryPage
history = LiveHistoryPage(service)
history.show()
history.refresh()
wait_until(lambda: not history._pending)
assert history.table.rowCount() == 0
assert history._stats["attempts"] == 0
responses = dict()
service.request_succeeded.connect(lambda rid, response: responses.update([(rid, response)]))
def request_data(rid):
    wait_until(lambda: rid in responses)
    return responses[rid]["data"]
qid = bank.questions[0]["id"] if bank.questions else request_data(service.list_questions())["questions"][0]["id"]
request_data(service.update_question(qid, is_active=True))
attempt = request_data(service.start_practice("TCP Socket", "easy", 1, 60))
request_data(service.save_practice_answer(attempt["attempt_id"], qid, 2))
request_data(service.submit_practice(attempt["attempt_id"]))
history.refresh()
wait_until(lambda: not history._pending)
assert history.table.rowCount() == 1
assert history._stats["attempts"] == 1
assert history._stats["accuracy_percent"] == 100
assert list(history.score_chart.figure.axes[0].lines[0].get_ydata()) == [10.0]
assert history.topic_chart.figure.axes[0].patches[0].get_height() == 100
history.close()

# CSV export/import and profile page use the same live service session.
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QFileDialog
from client.app.ui.profile_page import LiveProfilePage
with TemporaryDirectory() as csv_tmp:
    csv_path = str(Path(csv_tmp) / "questions.csv")
    original_save = QFileDialog.getSaveFileName
    original_open = QFileDialog.getOpenFileName
    QFileDialog.getSaveFileName = lambda *args, **kwargs: (csv_path, "")
    QFileDialog.getOpenFileName = lambda *args, **kwargs: (csv_path, "")
    try:
        bank._export_csv()
        wait_until(lambda: bank._export_path is None and Path(csv_path).exists())
        with Path(csv_path).open(encoding="utf-8-sig") as csv_file:
            assert csv_file.readline().strip() == "sep=;"
            assert len(csv_file.readline().strip().split(";")) == 10
        exported = bank._csv_question_rows(csv_path)
        assert len(exported) == 1
        assert exported[0]["correct_option_index"] == 1
        assert exported[0]["is_active"] == 1
        bank._import_csv_file()
        wait_until(lambda: not bank._pending and bank.table.rowCount() == 2)
    finally:
        QFileDialog.getSaveFileName = original_save
        QFileDialog.getOpenFileName = original_open

profile = LiveProfilePage(service, window.user)
profile.refresh()
wait_until(lambda: not profile._pending)
profile.display_name.setText("Updated Admin")
profile.current_password.setText("AdminPass123")
profile.new_password.setText("AdminNewPass123")
profile._save()
wait_until(lambda: not profile._pending)
assert profile.display_name.text() == "Updated Admin"
assert profile.current_password.text() == ""
assert profile.new_password.text() == ""
assert request_data(service.get_my_profile())["user"]["display_name"] == "Updated Admin"
profile.close()
window.dashboard._logout()
wait_until(lambda: window.user is None and not service.authenticated)
window.close()
"""
            gui_env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
            subprocess.run(
                [sys.executable, "-c", script],
                cwd=str(server_dir.parent),
                env=gui_env,
                check=True,
                timeout=30,
            )
        finally:
            server.terminate()
            server.wait(timeout=3)
            if server.stderr:
                server.stderr.close()
            if os.name == "nt":
                time.sleep(0.2)
