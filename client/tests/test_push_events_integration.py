import os
import contextlib
import socket
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

from client.app.services.network_client import NetworkClient


def test_push_events_reach_authorized_clients_and_timer():
    server_dir = Path(__file__).resolve().parents[2] / "server"
    binary = server_dir / "build" / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "events.db"
        with contextlib.closing(sqlite3.connect(db_path)) as db, db:
            db.executescript((server_dir / "migrations" / "001_initial.sql").read_text(encoding="utf-8"))
            q = db.execute("INSERT INTO questions(content,topic,difficulty,is_active) VALUES('Q','TCP Socket','easy',1)").lastrowid
            options = [db.execute("INSERT INTO question_options(question_id,label,content,position) VALUES(?,?,?,?)", (q, label, label, i)).lastrowid for i, label in enumerate("ABCD", 1)]
            db.execute("UPDATE questions SET correct_option_id=? WHERE id=?", (options[0], q))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = subprocess.Popen([str(binary), str(port)], cwd=server_dir,
                                  env=dict(os.environ, QUIZZHUB_DB_PATH=str(db_path), QUIZZHUB_LOG_PATH=str(Path(tmp) / "server.log")),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        clients = []
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(.05)

            def login(name, role):
                client = NetworkClient("127.0.0.1", port, timeout=3)
                clients.append(client)
                assert client.request("REGISTER", {"username": name, "password": "Password123", "role": role})["type"] == "OK"
                token = client.request("LOGIN", {"username": name, "password": "Password123"})["data"]["token"]
                return client, token

            host, ht = login("event_host", "HOST")
            student, st = login("event_student", "STUDENT")
            host2, ht2 = login("event_host_two", "HOST")
            outsider, ot = login("event_outsider", "STUDENT")
            rules = [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}]
            room2 = host2.request("CREATE_ROOM", {"name": "other", "duration_seconds": 60, "rules": rules}, token=ht2)["data"]["room_id"]
            assert outsider.request("JOIN_ROOM", {"room_id": room2}, token=ot)["type"] == "OK"
            assert outsider.receive(3000)["type"] == "EVENT_PARTICIPANT_JOINED"
            assert host2.receive(3000)["data"]["room_id"] == room2
            room = host.request("CREATE_ROOM", {"name": "events", "duration_seconds": 60,
                        "rules": rules}, token=ht)["data"]["room_id"]
            assert student.request("JOIN_ROOM", {"room_id": room}, token=st)["type"] == "OK"

            def next_event(client, kind):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    message = client.receive(100)
                    if message and message.get("type") == kind:
                        assert message["data"]["room_id"] == room
                        return
                raise AssertionError(f"Missing {kind}")

            next_event(host, "EVENT_PARTICIPANT_JOINED")
            next_event(student, "EVENT_PARTICIPANT_JOINED")
            assert outsider.receive(400) is None
            assert host.request("START_ROOM", {"room_id": room}, token=ht)["type"] == "OK"
            next_event(host, "EVENT_ROOM_STARTED")
            next_event(student, "EVENT_ROOM_STARTED")
            with contextlib.closing(sqlite3.connect(db_path)) as db, db:
                db.execute("UPDATE exam_rooms SET ended_at=datetime('now','-1 second') WHERE id=?", (room,))
            next_event(student, "EVENT_EXAM_AUTO_SUBMITTED")
            next_event(student, "EVENT_ROOM_ENDED")
            next_event(host, "EVENT_ROOM_ENDED")
            assert outsider.receive(400) is None
            # The internal IPC commands are inaccessible through public TCP.
            assert outsider.request("__POLL_EVENTS", {}, token=ot)["error"]["code"] == "NOT_FOUND"
            assert outsider.request("__CONNECTION_CLOSED", {}, token=ot)["error"]["code"] == "NOT_FOUND"

            # Revoke a session on another connection; the old connection stays open.
            with NetworkClient("127.0.0.1", port) as revoke:
                assert revoke.request("LOGOUT", {}, token=ht2)["type"] == "OK"
            newcomer, nt = login("event_newcomer", "STUDENT")
            assert newcomer.request("JOIN_ROOM", {"room_id": room2}, token=nt)["type"] == "OK"
            event = outsider.receive(3000)
            assert event["type"] == "EVENT_PARTICIPANT_JOINED"
            assert event["data"]["room_id"] == room2
            assert host2.receive(500) is None

        finally:
            for client in clients:
                client.close()
            server.terminate()
            server.wait(timeout=5)
            if server.stderr:
                server.stderr.close()
            if os.name == "nt":
                time.sleep(.2)
