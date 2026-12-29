from __future__ import annotations

import contextlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from backend.common import hash_password
SERVER_BINARY = SERVER_DIR / "build" / "quizzhub-server"
if os.name == "nt":
    SERVER_BINARY = SERVER_BINARY.with_suffix(".exe")


def receive_json_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Server closed the connection before its response")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def sample_question(content: str = "Which call binds a TCP socket?") -> dict[str, object]:
    return {
        "content": content,
        "topic": "TCP Socket",
        "difficulty": "easy",
        "options": ["bind()", "accept()", "connect()", "close()"],
        "correct_option_index": 0,
        "explanation": "bind() attaches a local address and port.",
    }


class AccessControlTests(unittest.TestCase):
    server: subprocess.Popen[str]
    port: int
    temp_dir: tempfile.TemporaryDirectory[str]
    db_path: Path
    user_seq = 0

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.temp_dir.name) / "access_control.db"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            cls.port = int(probe.getsockname()[1])

        env = os.environ.copy()
        env["QUIZZHUB_DB_PATH"] = str(cls.db_path)
        cls.log_path = Path(cls.temp_dir.name) / "server.log"
        env["QUIZZHUB_LOG_PATH"] = str(cls.log_path)
        cls.server = subprocess.Popen(
            [str(SERVER_BINARY), str(cls.port)],
            cwd=SERVER_DIR,
            text=True,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5) as conn:
                    conn.sendall(b'{"type":"PING","request_id":"ready","payload":{}}\n')
                    if receive_json_line(conn).get("type") == "OK":
                        break
            except (OSError, AssertionError, ValueError):
                time.sleep(0.03)
        else:
            cls.tearDownClass()
            raise RuntimeError("Server did not start for access control tests")

        with contextlib.closing(sqlite3.connect(cls.db_path)) as db:
            for idx in range(3):
                q_id = db.execute(
                    "INSERT INTO questions(content, topic, difficulty, is_active) "
                    "VALUES (?, 'TCP Socket', 'easy', 1)",
                    (f"ACL seed question {idx}",),
                ).lastrowid
                option_ids = []
                for pos, label in enumerate("ABCD", start=1):
                    option_ids.append(
                        db.execute(
                            "INSERT INTO question_options(question_id, label, content, position) "
                            "VALUES (?, ?, ?, ?)",
                            (q_id, label, f"Choice {label}", pos),
                        ).lastrowid
                    )
                db.execute(
                    "UPDATE questions SET correct_option_id = ? WHERE id = ?",
                    (option_ids[0], q_id),
                )
            db.commit()

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "server"):
            if cls.server.poll() is None:
                cls.server.terminate()
                cls.server.wait(timeout=3)
                time.sleep(0.2)
            if cls.server.stderr is not None:
                cls.server.stderr.close()
        if hasattr(cls, "temp_dir"):
            cls.temp_dir.cleanup()

    def send_request(
        self,
        req_type: str,
        payload: dict[str, object] | None = None,
        *,
        token: str | None = None,
        request_id: str = "acl-req",
    ) -> dict[str, object]:
        envelope: dict[str, object] = {
            "type": req_type,
            "request_id": request_id,
            "payload": payload or {},
        }
        if token is not None:
            envelope["token"] = token
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as conn:
            conn.sendall(json.dumps(envelope, separators=(",", ":")).encode("utf-8") + b"\n")
            return receive_json_line(conn)

    def create_user_token(self, role: str) -> tuple[str, int]:
        type(self).user_seq += 1
        username = f"acl_{role.lower()}_{self.user_seq}"
        password = "StrongPassword123"
        if role == "ADMIN":
            with contextlib.closing(sqlite3.connect(self.db_path)) as db:
                db.execute(
                    "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'ADMIN')",
                    (username, hash_password(password)),
                )
                db.commit()
        else:
            reg = self.send_request(
                "REGISTER",
                {"username": username, "password": password, "role": role},
                request_id=f"reg-{username}",
            )
            self.assertEqual(reg["type"], "OK")
        login = self.send_request(
            "LOGIN",
            {"username": username, "password": password},
            request_id=f"login-{username}",
        )
        self.assertEqual(login["type"], "OK")
        return login["data"]["token"], login["data"]["user"]["id"]  # type: ignore[index,return-value]

    def test_01_protected_endpoints_require_valid_session_token(self) -> None:
        protected = [
            ("LOGOUT", {}),
            ("LIST_QUESTIONS", {}),
            ("CREATE_QUESTION", sample_question()),
            ("UPDATE_QUESTION", {"id": 1, "is_active": 0}),
            (
                "CREATE_ROOM",
                {
                    "name": "No Token Room",
                    "duration_seconds": 300,
                    "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}],
                },
            ),
            ("LIST_ROOMS", {}),
            ("JOIN_ROOM", {"room_id": 1}),
            ("GET_ROOM_LOBBY", {"room_id": 1}),
            ("START_ROOM", {"room_id": 1}),
            ("END_ROOM", {"room_id": 1}),
            ("GET_EXAM", {"room_id": 1}),
            ("SAVE_ANSWER", {"room_id": 1, "question_id": 1, "option_id": 1}),
            ("SUBMIT_EXAM", {"room_id": 1}),
        ]
        for req_type, payload in protected:
            no_token = self.send_request(req_type, payload, request_id=f"no-tok-{req_type}")
            self.assertEqual(no_token["type"], "ERROR", req_type)
            self.assertEqual(no_token["error"]["code"], "UNAUTHORIZED", req_type)  # type: ignore[index]

            bad_token = self.send_request(
                req_type, payload, token="f" * 64, request_id=f"bad-tok-{req_type}"
            )
            self.assertEqual(bad_token["type"], "ERROR", req_type)
            self.assertEqual(bad_token["error"]["code"], "UNAUTHORIZED", req_type)  # type: ignore[index]

    def test_02_question_bank_requires_admin_and_blocks_student_and_host(self) -> None:
        admin_token, _ = self.create_user_token("ADMIN")
        host_token, _ = self.create_user_token("HOST")
        student_token, _ = self.create_user_token("STUDENT")

        created = self.send_request(
            "CREATE_QUESTION", sample_question("Admin-only TCP question"), token=admin_token
        )
        self.assertEqual(created["type"], "OK")
        qid = created["data"]["question_id"]  # type: ignore[index]

        for role_name, token in (("STUDENT", student_token), ("HOST", host_token)):
            for req_type, payload in (
                ("LIST_QUESTIONS", {}),
                ("CREATE_QUESTION", sample_question("Blocked question")),
                ("UPDATE_QUESTION", {"id": qid, "is_active": 0}),
            ):
                res = self.send_request(req_type, payload, token=token, request_id=f"{role_name}-{req_type}")
                self.assertEqual(res["type"], "ERROR", f"{role_name} on {req_type}")
                self.assertEqual(res["error"]["code"], "FORBIDDEN", f"{role_name} on {req_type}")  # type: ignore[index]

    def test_03_create_room_requires_host_or_admin_and_blocks_student(self) -> None:
        student_token, _ = self.create_user_token("STUDENT")
        host_token, _ = self.create_user_token("HOST")
        admin_token, _ = self.create_user_token("ADMIN")

        room_payload = {
            "name": "ACL Created Room",
            "duration_seconds": 300,
            "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}],
        }
        denied = self.send_request("CREATE_ROOM", room_payload, token=student_token)
        self.assertEqual(denied["type"], "ERROR")
        self.assertEqual(denied["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        self.assertEqual(self.send_request("CREATE_ROOM", room_payload, token=host_token)["type"], "OK")
        self.assertEqual(self.send_request("CREATE_ROOM", room_payload, token=admin_token)["type"], "OK")

    def test_04_only_room_owner_can_start_and_end_room(self) -> None:
        owner_token, _ = self.create_user_token("HOST")
        other_host_token, _ = self.create_user_token("HOST")
        admin_token, _ = self.create_user_token("ADMIN")
        student_token, _ = self.create_user_token("STUDENT")

        created = self.send_request(
            "CREATE_ROOM",
            {
                "name": "Owner Exclusive Room",
                "duration_seconds": 300,
                "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}],
            },
            token=owner_token,
        )
        self.assertEqual(created["type"], "OK")
        room_id = created["data"]["room_id"]  # type: ignore[index]
        self.assertEqual(self.send_request("JOIN_ROOM", {"room_id": room_id}, token=student_token)["type"], "OK")

        # Non-owners (STUDENT, another HOST, non-owner ADMIN) cannot START_ROOM
        for label, tok in (("student", student_token), ("other_host", other_host_token), ("admin", admin_token)):
            res = self.send_request("START_ROOM", {"room_id": room_id}, token=tok)
            self.assertEqual(res["type"], "ERROR", label)
            self.assertEqual(res["error"]["code"], "FORBIDDEN", label)  # type: ignore[index]

        # Owner starts room
        started = self.send_request("START_ROOM", {"room_id": room_id}, token=owner_token)
        self.assertEqual(started["type"], "OK")
        self.assertEqual(started["data"]["status"], "RUNNING")  # type: ignore[index]

        # Non-owners cannot END_ROOM
        for label, tok in (("student", student_token), ("other_host", other_host_token), ("admin", admin_token)):
            res = self.send_request("END_ROOM", {"room_id": room_id}, token=tok)
            self.assertEqual(res["type"], "ERROR", label)
            self.assertEqual(res["error"]["code"], "FORBIDDEN", label)  # type: ignore[index]

        # Owner ends room
        ended = self.send_request("END_ROOM", {"room_id": room_id}, token=owner_token)
        self.assertEqual(ended["type"], "OK")
        self.assertEqual(ended["data"]["status"], "ENDED")  # type: ignore[index]

    def test_05_outsider_and_non_participant_owner_blocked_from_lobby_and_exam(self) -> None:
        owner_token, _ = self.create_user_token("HOST")
        participant_token, _ = self.create_user_token("STUDENT")
        outsider_token, _ = self.create_user_token("STUDENT")
        other_host_token, _ = self.create_user_token("HOST")

        created = self.send_request(
            "CREATE_ROOM",
            {
                "name": "Strict Participant Room",
                "duration_seconds": 300,
                "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}],
            },
            token=owner_token,
        )
        room_id = created["data"]["room_id"]  # type: ignore[index]
        own_join = self.send_request("JOIN_ROOM", {"room_id": room_id}, token=owner_token)
        self.assertEqual(own_join["type"], "ERROR")
        self.assertEqual(own_join["error"]["code"], "FORBIDDEN")  # type: ignore[index]
        self.assertEqual(self.send_request("JOIN_ROOM", {"room_id": room_id}, token=participant_token)["type"], "OK")

        # While WAITING: outsider gets FORBIDDEN on lobby AND on GET_EXAM (must not leak CONFLICT)
        for tok in (outsider_token, other_host_token):
            lobby_denied = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=tok)
            self.assertEqual(lobby_denied["type"], "ERROR")
            self.assertEqual(lobby_denied["error"]["code"], "FORBIDDEN")  # type: ignore[index]

            exam_waiting_denied = self.send_request("GET_EXAM", {"room_id": room_id}, token=tok)
            self.assertEqual(exam_waiting_denied["type"], "ERROR")
            self.assertEqual(exam_waiting_denied["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        # Only the room owner can access the lobby, even after a student joins.
        owner_lobby = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=owner_token)
        self.assertEqual(owner_lobby["type"], "OK")
        self.assertTrue(owner_lobby["data"]["is_owner"])  # type: ignore[index]

        part_lobby = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=participant_token)
        self.assertEqual(part_lobby["type"], "ERROR")
        self.assertEqual(part_lobby["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        # Start room
        self.assertEqual(self.send_request("START_ROOM", {"room_id": room_id}, token=owner_token)["type"], "OK")

        self.assertEqual(self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=owner_token)["type"], "OK")
        running_lobby = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=participant_token)
        self.assertEqual(running_lobby["type"], "ERROR")
        self.assertEqual(running_lobby["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        # Participant loads exam (and must never receive correct_option fields)
        exam_res = self.send_request("GET_EXAM", {"room_id": room_id}, token=participant_token)
        self.assertEqual(exam_res["type"], "OK")
        q = exam_res["data"]["questions"][0]  # type: ignore[index]
        self.assertNotIn("correct_option_id", q)
        self.assertNotIn("correct_option_snapshot", q)
        question_id = q["id"]
        option_id = q["options"][0]["id"]

        # Outsider AND non-participant owner cannot GET_EXAM, SAVE_ANSWER, or SUBMIT_EXAM
        for label, tok in (("outsider", outsider_token), ("owner_non_participant", owner_token)):
            get_denied = self.send_request("GET_EXAM", {"room_id": room_id}, token=tok)
            self.assertEqual(get_denied["type"], "ERROR", label)
            self.assertEqual(get_denied["error"]["code"], "FORBIDDEN", label)  # type: ignore[index]

            save_denied = self.send_request(
                "SAVE_ANSWER",
                {"room_id": room_id, "question_id": question_id, "option_id": option_id},
                token=tok,
            )
            self.assertEqual(save_denied["type"], "ERROR", label)
            self.assertEqual(save_denied["error"]["code"], "FORBIDDEN", label)  # type: ignore[index]

            submit_denied = self.send_request("SUBMIT_EXAM", {"room_id": room_id}, token=tok)
            self.assertEqual(submit_denied["type"], "ERROR", label)
            self.assertEqual(submit_denied["error"]["code"], "FORBIDDEN", label)  # type: ignore[index]

        # Participant saves answer and submits successfully
        self.assertEqual(
            self.send_request(
                "SAVE_ANSWER",
                {"room_id": room_id, "question_id": question_id, "option_id": option_id},
                token=participant_token,
            )["type"],
            "OK",
        )
        submitted = self.send_request("SUBMIT_EXAM", {"room_id": room_id}, token=participant_token)
        self.assertEqual(submitted["type"], "OK")
        self.assertEqual(submitted["data"]["state"], "SUBMITTED")  # type: ignore[index]

    def test_activity_logs_recorded_without_sensitive_secrets(self):
        admin, admin_id = self.create_user_token("ADMIN")
        host, host_id = self.create_user_token("HOST")
        student, student_id = self.create_user_token("STUDENT")
        outsider, outsider_id = self.create_user_token("STUDENT")
        secret = "private-wrong-password"
        self.assertEqual(self.send_request("LOGIN", {
            "username": "unknown_user", "password": secret
        })["error"]["code"], "UNAUTHORIZED")

        def ok(kind, payload, token):
            response = self.send_request(kind, payload, token=token)
            self.assertEqual(response["type"], "OK", response)
            return response["data"]

        qid = ok("CREATE_QUESTION", sample_question("Log test question"), admin)["question_id"]
        ok("UPDATE_QUESTION", {"id": qid, "is_active": 1}, admin)
        room_id = ok("CREATE_ROOM", {
            "name": "Audit room", "duration_seconds": 300,
            "rules": [{"topic": "TCP Socket", "difficulty": "easy", "quantity": 1}],
        }, host)["room_id"]
        ok("JOIN_ROOM", {"room_id": room_id}, student)
        auto_student, auto_id = self.create_user_token("STUDENT")
        ok("JOIN_ROOM", {"room_id": room_id}, auto_student)
        ok("START_ROOM", {"room_id": room_id}, host)
        question = ok("GET_EXAM", {"room_id": room_id}, student)["questions"][0]
        answer = {"room_id": room_id, "question_id": question["id"], "option_id": question["options"][0]["id"]}
        self.assertEqual(self.send_request("SAVE_ANSWER", answer, token=outsider)["error"]["code"], "FORBIDDEN")
        ok("SAVE_ANSWER", answer, student)
        ok("SUBMIT_EXAM", {"room_id": room_id}, student)
        ok("SUBMIT_EXAM", {"room_id": room_id}, student)
        ok("END_ROOM", {"room_id": room_id}, host)
        ok("LOGOUT", {}, student)

        # Force a database failure with a sensitive exception message.
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            db.execute("CREATE TRIGGER audit_test_failure BEFORE INSERT ON questions "
                       "BEGIN SELECT RAISE(ABORT, 'private-error-marker'); END")
            db.commit()
        try:
            failed = self.send_request("CREATE_QUESTION", sample_question("Fail audit"), token=admin)
            self.assertEqual(failed["error"]["code"], "INTERNAL_ERROR")
        finally:
            with contextlib.closing(sqlite3.connect(self.db_path)) as db:
                db.execute("DROP TRIGGER audit_test_failure")
                db.commit()

        expected = {"REGISTER_SUCCESS", "LOGIN_SUCCESS", "LOGIN_FAILED", "ACCESS_DENIED",
                    "QUESTION_CREATED", "QUESTION_UPDATED", "ROOM_CREATED", "ROOM_JOINED",
                    "ROOM_STARTED", "ANSWER_SAVED", "EXAM_SUBMITTED", "EXAM_AUTO_SUBMITTED", "ROOM_ENDED",
                    "LOGOUT", "SYSTEM_ERROR"}
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            rows = db.execute("SELECT action, actor_id, entity_id, detail_json FROM activity_logs").fetchall()
            self.assertTrue(expected <= {row[0] for row in rows})
            self.assertTrue(any(row[:2] == ("ACCESS_DENIED", outsider_id) for row in rows))
            self.assertEqual(sum(row[:3] == ("EXAM_SUBMITTED", student_id, str(room_id)) for row in rows), 1)
            self.assertTrue(any(row[:3] == ("EXAM_AUTO_SUBMITTED", auto_id, str(room_id)) for row in rows))
            hashes = [row[0] for row in db.execute("SELECT password_hash FROM users UNION SELECT token_hash FROM sessions")]
        text = self.log_path.read_text(encoding="utf-8")
        records = [json.loads(line) for line in text.splitlines()]
        self.assertTrue(expected <= {record["action"] for record in records})
        self.assertTrue(all(record["timestamp"] for record in records))
        for value in [secret, "private-error-marker", "StrongPassword123", admin, host, student, outsider, *hashes]:
            self.assertNotIn(value, text)
            self.assertNotIn(value, str(rows))

    def test_room_results_are_private_and_use_graded_snapshots(self):
        host, _ = self.create_user_token("HOST")
        admin, _ = self.create_user_token("ADMIN")
        student, student_id = self.create_user_token("STUDENT")
        other, other_id = self.create_user_token("STUDENT")
        outsider, _ = self.create_user_token("ADMIN")

        def ok(kind, payload, token):
            response = self.send_request(kind, payload, token=token)
            self.assertEqual(response["type"], "OK", response)
            return response["data"]

        question = sample_question("Results snapshot question")
        question["topic"] = "Results test"
        qid = ok("CREATE_QUESTION", question, admin)["question_id"]
        room_id = ok("CREATE_ROOM", {
            "name": "Results room", "duration_seconds": 300,
            "rules": [{"topic": "Results test", "difficulty": "easy", "quantity": 1}],
        }, host)["room_id"]
        payload = {"room_id": room_id}
        ok("JOIN_ROOM", payload, student)
        ok("JOIN_ROOM", payload, other)
        for token in (host, student):
            self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload, token=token)["error"]["code"], "CONFLICT")
        self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload, token=outsider)["error"]["code"], "FORBIDDEN")
        ok("START_ROOM", payload, host)
        exam_question = ok("GET_EXAM", payload, student)["questions"][0]
        correct = exam_question["options"][0]["id"]
        ok("SAVE_ANSWER", {**payload, "question_id": qid, "option_id": correct}, student)
        submission = ok("SUBMIT_EXAM", payload, student)
        self.assertEqual(submission["score"], 10.0)
        self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload, token=student)["error"]["code"], "CONFLICT")
        ok("END_ROOM", payload, host)

        # Editing question bank content after the exam cannot change the review.
        changed = dict(question, content="Edited bank question", correct_option_index=1,
                       options=["Changed A", "Changed B", "Changed C", "Changed D"])
        ok("UPDATE_QUESTION", {"id": qid, "question": changed}, admin)

        owner_result = ok("GET_ROOM_RESULTS", payload, host)
        self.assertEqual(owner_result["scope"], "owner")
        self.assertEqual([row["user_id"] for row in owner_result["results"]], [student_id, other_id])
        self.assertNotIn("review", owner_result)
        result = ok("GET_ROOM_RESULTS", payload, student)
        self.assertEqual(result["scope"], "participant")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["user_id"], student_id)
        self.assertEqual(result["results"][0]["score"], submission["score"])
        self.assertEqual(result["results"][0]["correct_count"], submission["correct_count"])
        review = result["review"][0]
        self.assertEqual(review["content"], question["content"])
        self.assertEqual(review["correct_option_id"], correct)
        self.assertEqual(review["selected_option_id"], correct)
        self.assertEqual([item["content"] for item in review["options"]], question["options"])
        self.assertTrue(review["is_correct"])

        other_result = ok("GET_ROOM_RESULTS", payload, other)
        self.assertEqual([row["user_id"] for row in other_result["results"]], [other_id])
        self.assertEqual(other_result["results"][0]["state"], "AUTO_SUBMITTED")
        self.assertIsNone(other_result["review"][0]["selected_option_id"])
        self.assertFalse(other_result["review"][0]["is_correct"])
        self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload, token=outsider)["error"]["code"], "FORBIDDEN")
        self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload)["error"]["code"], "UNAUTHORIZED")

    def test_history_and_stats_combine_completed_exam_and_practice(self):
        admin, _ = self.create_user_token("ADMIN")
        host, _ = self.create_user_token("HOST")
        student, _ = self.create_user_token("STUDENT")
        outsider, _ = self.create_user_token("STUDENT")

        def ok(kind, payload, token):
            response = self.send_request(kind, payload, token=token)
            self.assertEqual(response["type"], "OK", response)
            return response["data"]

        question = sample_question("History snapshot question")
        question["topic"] = "History topic"
        qid = ok("CREATE_QUESTION", question, admin)["question_id"]
        settings = {"topic": "History topic", "difficulty": "easy",
                    "question_count": 1, "duration_seconds": 300}
        practice = ok("START_PRACTICE", settings, student)
        ok("SAVE_PRACTICE_ANSWER", {"attempt_id": practice["attempt_id"],
            "question_id": qid, "selected_option_position": 1}, student)
        ok("SUBMIT_PRACTICE", {"attempt_id": practice["attempt_id"]}, student)
        ok("START_PRACTICE", settings, student)  # unfinished: excluded
        room = ok("CREATE_ROOM", {"name": "History room", "duration_seconds": 300,
            "rules": [{"topic": "History topic", "difficulty": "easy", "quantity": 1}]}, host)
        payload = {"room_id": room["room_id"]}
        ok("JOIN_ROOM", payload, student)
        ok("JOIN_ROOM", payload, outsider)
        ok("START_ROOM", payload, host)
        ok("END_ROOM", payload, host)  # both automatically submitted

        changed = dict(question, topic="Changed topic", difficulty="hard")
        ok("UPDATE_QUESTION", {"id": qid, "question": changed}, admin)
        history = ok("GET_MY_HISTORY", {}, student)
        self.assertEqual(len(history["attempts"]), 2)
        self.assertEqual({row["kind"] for row in history["attempts"]}, {"PRACTICE", "EXAM"})
        first = ok("GET_MY_HISTORY", {"limit": 1}, student)
        second = ok("GET_MY_HISTORY", {"limit": 1, "offset": 1}, student)
        self.assertTrue(first["has_more"])
        self.assertFalse(second["has_more"])
        self.assertEqual(first["attempts"] + second["attempts"], history["attempts"])
        stats = ok("GET_MY_STATS", {}, student)
        self.assertEqual(stats["attempts"], 2)
        self.assertEqual(stats["average_score"], 5)
        self.assertEqual(stats["correct_count"], 1)
        self.assertEqual(stats["total_questions"], 2)
        self.assertEqual(stats["accuracy_percent"], 50)
        self.assertEqual(stats["by_topic"], [{"topic": "History topic", "difficulty": "easy",
            "correct_count": 1, "total": 2, "accuracy_percent": 50}])
        self.assertEqual(ok("GET_MY_STATS", {}, outsider)["attempts"], 1)
        self.assertEqual(ok("GET_MY_HISTORY", {}, host)["attempts"], [])
        self.assertEqual(ok("GET_MY_STATS", {}, host)["accuracy_percent"], 0)
        self.assertEqual(self.send_request("GET_MY_HISTORY", {}, token=None)["error"]["code"], "UNAUTHORIZED")
        self.assertEqual(self.send_request("GET_MY_HISTORY", {"limit": 0}, token=student)["error"]["code"], "BAD_REQUEST")

    def test_csv_profile_and_leaderboard(self):
        admin, _ = self.create_user_token("ADMIN")
        host, _ = self.create_user_token("HOST")
        student, student_id = self.create_user_token("STUDENT")
        other, other_id = self.create_user_token("STUDENT")
        def ok(kind, payload, token):
            response = self.send_request(kind, payload, token=token)
            self.assertEqual(response["type"], "OK", response)
            return response["data"]

        question = sample_question("Imported question")
        question["topic"] = "CSV test"
        invalid = dict(question, correct_option_index=9)
        self.assertEqual(self.send_request("IMPORT_QUESTIONS", {"questions": [question, invalid]}, token=admin)["error"]["code"], "BAD_REQUEST")
        self.assertEqual(ok("LIST_QUESTIONS", {"topic": "CSV test"}, admin)["questions"], [])
        self.assertEqual(self.send_request("IMPORT_QUESTIONS", {"questions": [question]}, token=student)["error"]["code"], "FORBIDDEN")
        inactive = dict(question, content="Inactive imported question", is_active=0)
        self.assertEqual(ok("IMPORT_QUESTIONS", {"questions": [question, inactive]}, admin)["imported"], 2)
        rows = ok("LIST_QUESTIONS", {"topic": "CSV test"}, admin)["questions"]
        self.assertEqual([row["is_active"] for row in rows], [0, 1])
        qid = rows[1]["id"]

        self.assertEqual(self.send_request("UPDATE_MY_PROFILE", {"display_name": "No change", "current_password": "bad", "new_password": "NewPass123"}, token=student)["error"]["code"], "UNAUTHORIZED")
        profile = ok("GET_MY_PROFILE", {}, student)["user"]
        self.assertNotEqual(profile["display_name"], "No change")
        updated = ok("UPDATE_MY_PROFILE", {"display_name": "New Name", "current_password": "StrongPassword123", "new_password": "NewPass123"}, student)["user"]
        self.assertEqual(updated["display_name"], "New Name")
        self.assertNotIn("password_hash", updated)
        self.assertEqual(ok("GET_MY_PROFILE", {}, student)["user"]["display_name"], "New Name")
        self.assertEqual(self.send_request("LOGIN", {"username": profile["username"], "password": "StrongPassword123"})["error"]["code"], "UNAUTHORIZED")
        self.assertEqual(ok("LOGIN", {"username": profile["username"], "password": "NewPass123"}, None)["user"]["id"], student_id)

        room_id = ok("CREATE_ROOM", {"name": "Leaderboard room", "duration_seconds": 300,
            "rules": [{"topic": "CSV test", "difficulty": "easy", "quantity": 1}]}, host)["room_id"]
        payload = {"room_id": room_id}
        self.assertEqual(self.send_request("GET_LEADERBOARD", payload, token=admin)["error"]["code"], "CONFLICT")
        ok("JOIN_ROOM", payload, student)
        ok("JOIN_ROOM", payload, other)
        ok("START_ROOM", payload, host)
        question = ok("GET_EXAM", payload, student)["questions"][0]
        ok("SAVE_ANSWER", {**payload, "question_id": qid, "option_id": question["options"][0]["id"]}, student)
        ok("SUBMIT_EXAM", payload, student)
        ok("END_ROOM", payload, host)
        first = ok("GET_LEADERBOARD", {**payload, "limit": 1}, admin)
        second = ok("GET_LEADERBOARD", {**payload, "limit": 1, "offset": 1}, admin)
        self.assertTrue(first["has_more"])
        self.assertFalse(second["has_more"])
        self.assertEqual((first["entries"][0]["rank"], first["entries"][0]["user_id"]), (1, student_id))
        self.assertEqual((second["entries"][0]["rank"], second["entries"][0]["user_id"]), (2, other_id))
        self.assertEqual(self.send_request("GET_ROOM_RESULTS", payload, token=admin)["error"]["code"], "FORBIDDEN")
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            self.assertTrue(db.execute("SELECT 1 FROM activity_logs WHERE action='QUESTIONS_IMPORTED'").fetchone())


    def test_activity_log_browser_admin_filters_and_pagination(self):
        admin_token, admin_id = self.create_user_token("ADMIN")
        student_token, student_id = self.create_user_token("STUDENT")
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            username = db.execute("SELECT username FROM users WHERE id=?", (student_id,)).fetchone()[0]
            db.executemany(
                "INSERT INTO activity_logs(actor_id,action,entity_type,entity_id,created_at) VALUES(?,?,?,?,?)",
                [
                    (student_id, "LOGIN_FAILED", "user", "audit-target", "2020-01-01 23:59:59"),
                    (student_id, "ACCESS_DENIED", "user", "audit-target", "2020-01-02 00:00:00"),
                    (student_id, "ACCESS_DENIED", "user", "audit-target", "2020-01-02 23:59:59"),
                    (student_id, "LOGIN_SUCCESS", "session", "audit-target", "2020-01-02 22:00:00"),
                    (admin_id, "ACCESS_DENIED", "user", "audit-target", "2020-01-02 20:00:00"),
                ],
            )
            db.commit()
        self.assertEqual(self.send_request("LIST_ACTIVITY_LOGS", {})["error"]["code"], "UNAUTHORIZED")
        self.assertEqual(self.send_request("LIST_ACTIVITY_LOGS", {}, token=student_token)["error"]["code"], "FORBIDDEN")
        filters = {"actor": username, "group": "security", "action": "ACCESS_DENIED",
                   "target": "audit-target", "date_from": "2020-01-02", "date_to": "2020-01-02", "limit": 1}
        first = self.send_request("LIST_ACTIVITY_LOGS", filters, token=admin_token)["data"]
        second = self.send_request("LIST_ACTIVITY_LOGS", {**filters, "offset": 1}, token=admin_token)["data"]
        self.assertTrue(first["has_more"])
        self.assertFalse(second["has_more"])
        self.assertEqual(first["logs"][0]["created_at"], "2020-01-02 23:59:59")
        self.assertEqual(second["logs"][0]["created_at"], "2020-01-02 00:00:00")
        self.assertEqual(first["logs"][0]["actor_id"], student_id)
        self.assertNotIn("password_hash", first["logs"][0])
        self.assertEqual(self.send_request("LIST_ACTIVITY_LOGS", {"date_from": "2020-02-30"}, token=admin_token)["error"]["code"], "BAD_REQUEST")


if __name__ == "__main__":
    unittest.main()
