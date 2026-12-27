from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from client.app.services.tcp_api_service import TcpApiService
from client.app.ui.auth_pages import LiveUser
from client.app.ui.live_main_window import CreateRoomDialog, LiveMainWindow
from server.backend.common import hash_password
from server.backend.database import init_db


def test_room_and_practice_with_live_gateway(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    binary = (
        root
        / "server"
        / "build"
        / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")
    )
    assert binary.exists(), "Build the gateway with make before running this test"
    db_path = tmp_path / "t20b.db"
    db = init_db(db_path)
    for name, role in (("host_t20b", "HOST"), ("student_t20b", "STUDENT")):
        db.execute(
            "INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
            (name, hash_password("TestPassword123"), role),
        )
    question_id = db.execute(
        "INSERT INTO questions(content,topic,difficulty) VALUES(?,?,?)",
        ("Test question", "T20B", "easy"),
    ).lastrowid
    option_ids = []
    for position, label in enumerate("ABCD", 1):
        option_ids.append(
            db.execute(
                "INSERT INTO question_options(question_id,label,content,position) "
                "VALUES(?,?,?,?)",
                (question_id, label, label, position),
            ).lastrowid
        )
    db.execute(
        "UPDATE questions SET correct_option_id=? WHERE id=?",
        (option_ids[1], question_id),
    )

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = dict(
        os.environ,
        QUIZZHUB_DB_PATH=str(db_path),
        QUIZZHUB_LOG_PATH=str(tmp_path / "server.log"),
    )
    server = subprocess.Popen(
        [str(binary), str(port)],
        cwd=root / "server",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    app = QApplication.instance() or QApplication([])
    services = []
    windows = []

    def wait_for(predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return
            if server.poll() is not None:
                raise AssertionError("Gateway stopped unexpectedly")
            time.sleep(0.01)
        raise AssertionError("Timed out waiting for response")

    def call(service, method, *args):
        responses = {}

        def success(rid, data):
            responses[rid] = (True, data)

        def failure(rid, error):
            responses[rid] = (False, error)

        service.request_succeeded.connect(success)
        service.request_failed.connect(failure)
        try:
            rid = getattr(service, method)(*args)
            wait_for(lambda: rid in responses)
            ok, response = responses[rid]
            assert ok, response
            return response["data"]
        finally:
            service.request_succeeded.disconnect(success)
            service.request_failed.disconnect(failure)

    try:
        deadline = time.monotonic() + 8
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                if time.monotonic() > deadline:
                    raise AssertionError("Gateway did not start")
                time.sleep(0.05)

        for username in ("host_t20b", "student_t20b"):
            service = TcpApiService("127.0.0.1", port, timeout=1)
            services.append(service)
            data = call(service, "login", username, "TestPassword123")
            window = LiveMainWindow(service)
            windows.append(window)
            window._on_authenticated(LiveUser.from_wire(data["user"]))
        host, student = windows
        host_service, student_service = services
        monkeypatch.setattr(
            QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes
        )
        warnings = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda *args, **kwargs: warnings.append(args) or QMessageBox.Ok,
        )
        monkeypatch.setattr(
            QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok
        )
        monkeypatch.setattr(CreateRoomDialog, "exec", lambda self: QDialog.Accepted)
        monkeypatch.setattr(
            CreateRoomDialog,
            "payload",
            lambda self: {
                "name": "T20B room",
                "duration_seconds": 600,
                "rules": [{"topic": "T20B", "difficulty": "easy", "quantity": 1}],
            },
        )

        host.show_page("rooms")
        host.rooms._create_room()
        wait_for(
            lambda: db.execute("SELECT COUNT(*) FROM exam_rooms").fetchone()[0] == 1
        )
        room_id = db.execute("SELECT id FROM exam_rooms").fetchone()[0]
        student.show_page("rooms")
        wait_for(lambda: any(room["id"] == room_id for room in student.rooms.rooms))
        student.rooms._join(room_id)
        wait_for(
            lambda: (
                db.execute(
                    "SELECT COUNT(*) FROM room_participants WHERE room_id=?", (room_id,)
                ).fetchone()[0]
                == 1
            )
        )
        host.rooms._start(room_id)
        wait_for(
            lambda: (
                db.execute(
                    "SELECT status FROM exam_rooms WHERE id=?", (room_id,)
                ).fetchone()[0]
                == "RUNNING"
            )
        )
        student._request_exam(room_id)
        wait_for(lambda: student.pages.currentWidget() is student.exam)
        student.exam._answer_selected(question_id, option_ids[0], True)
        wait_for(lambda: not student.exam._pending_saves)
        student.exam._answer_selected(question_id, option_ids[1], True)
        wait_for(lambda: not student.exam._pending_saves)
        exam = call(student_service, "get_exam", room_id)
        assert exam["questions"][0]["selected_option_id"] == option_ids[1]
        student.exam._send_submission()
        wait_for(lambda: student.pages.currentWidget() is student.result)
        assert student.result.review.rowCount() == 0
        student.result.back_button.click()
        assert student.pages.currentWidget() is student.rooms
        result = db.execute(
            "SELECT score FROM room_participants WHERE room_id=?", (room_id,)
        ).fetchone()
        assert result["score"] == 10

        call(host_service, "end_room", room_id)
        host.rooms.results_requested.emit(room_id)
        wait_for(lambda: host.pages.currentWidget() is host.result)
        assert host.result.results.rowCount() == 1
        assert host.result.review.rowCount() == 0
        student.rooms.results_requested.emit(room_id)
        wait_for(lambda: student.pages.currentWidget() is student.result)
        assert student.result.review.rowCount() == 1
        assert student.result.review.item(0, 2).text().startswith("B.")
        student.result.back_button.click()
        student.rooms.leaderboard_requested.emit(room_id)
        wait_for(lambda: student.pages.currentWidget() is student.result)
        assert student.result.results.item(0, 0).text() == "1"
        assert student.result.review.rowCount() == 0
        student.result.back_button.click()

        room2 = call(
            host_service,
            "create_room",
            "Timer",
            600,
            [{"topic": "T20B", "difficulty": "easy", "quantity": 1}],
        )["room_id"]
        call(student_service, "join_room", room2)
        call(host_service, "start_room", room2)
        db.execute(
            "UPDATE exam_rooms SET ended_at=datetime('now','-1 second') WHERE id=?",
            (room2,),
        )
        wait_for(
            lambda: (
                db.execute(
                    "SELECT status FROM exam_rooms WHERE id=?", (room2,)
                ).fetchone()[0]
                == "ENDED"
            )
        )
        assert (
            db.execute(
                "SELECT state FROM room_participants WHERE room_id=?", (room2,)
            ).fetchone()[0]
            == "AUTO_SUBMITTED"
        )

        student.show_page("practice")
        student.practice.topic.setCurrentText("T20B")
        student.practice.count.setValue(1)
        student.practice._start()
        wait_for(lambda: student.pages.currentWidget() is student.exam)
        student.show_page("rooms")
        assert student.pages.currentWidget() is student.exam and warnings
        student.exam.back_requested.emit()
        assert student.pages.currentWidget() is student.exam

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            unavailable_port = probe.getsockname()[1]
        student_service.set_endpoint("127.0.0.1", unavailable_port)
        student.exam._answer_selected(question_id, 1, True)
        wait_for(lambda: not student.exam._pending_saves)
        assert question_id not in student.exam.saved_answers
        assert student.exam._current_unsaved_answer() == (question_id, 1)
        assert "Không thể lưu" in student.exam.notice.text()
        assert (
            db.execute(
                "SELECT COUNT(*) FROM practice_answers WHERE session_id=?",
                (student.exam.attempt_id,),
            ).fetchone()[0]
            == 0
        )
        student_service.set_endpoint("127.0.0.1", port)
        student.exam._retry_answer()
        wait_for(lambda: not student.exam._pending_saves)
        assert student.exam.saved_answers[question_id] == 1
        assert (
            db.execute(
                "SELECT selected_option_position FROM practice_answers WHERE session_id=?",
                (student.exam.attempt_id,),
            ).fetchone()[0]
            == 1
        )
        student.exam._answer_selected(question_id, 2, True)
        wait_for(lambda: not student.exam._pending_saves)
        student.exam._send_submission()
        wait_for(lambda: student.pages.currentWidget() is student.result)
        assert student.result.review.rowCount() == 1
        student.result.back_button.click()
        assert student.pages.currentWidget() is student.practice
        result = db.execute(
            "SELECT score FROM practice_sessions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert result["score"] == 10
        student.nav_buttons["history"].click()
        wait_for(lambda: not student.history._pending and student.history.table.rowCount() == 3)
        assert student.history._stats["attempts"] == 3
        student.nav_buttons["profile"].click()
        wait_for(lambda: not student.profile._pending)
        student.profile.display_name.setText("Updated Student")
        student.profile._save()
        wait_for(lambda: not student.profile._pending)
        assert student.user.label == "Updated Student"
        assert "Updated Student" in student.identity.text()
        student.nav_buttons["dashboard"].click()
        wait_for(lambda: student.dashboard._pending_stats is None)
        assert student.dashboard.metric_attempts.value.text() == "3"
        assert "Updated Student" in student.dashboard.session_label.text()
    finally:
        for window in windows:
            window.close()
        for service in services:
            service.close()
        server.terminate()
        server.wait(timeout=5)
        db.close()
