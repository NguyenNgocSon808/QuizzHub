from __future__ import annotations

import contextlib
import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parents[1]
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
        self.assertEqual(self.send_request("JOIN_ROOM", {"room_id": room_id}, token=participant_token)["type"], "OK")

        # While WAITING: outsider gets FORBIDDEN on lobby AND on GET_EXAM (must not leak CONFLICT)
        for tok in (outsider_token, other_host_token):
            lobby_denied = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=tok)
            self.assertEqual(lobby_denied["type"], "ERROR")
            self.assertEqual(lobby_denied["error"]["code"], "FORBIDDEN")  # type: ignore[index]

            exam_waiting_denied = self.send_request("GET_EXAM", {"room_id": room_id}, token=tok)
            self.assertEqual(exam_waiting_denied["type"], "ERROR")
            self.assertEqual(exam_waiting_denied["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        # Owner and participant can access lobby
        owner_lobby = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=owner_token)
        self.assertEqual(owner_lobby["type"], "OK")
        self.assertTrue(owner_lobby["data"]["is_owner"])  # type: ignore[index]

        part_lobby = self.send_request("GET_ROOM_LOBBY", {"room_id": room_id}, token=participant_token)
        self.assertEqual(part_lobby["type"], "OK")
        self.assertFalse(part_lobby["data"]["is_owner"])  # type: ignore[index]

        # Start room
        self.assertEqual(self.send_request("START_ROOM", {"room_id": room_id}, token=owner_token)["type"], "OK")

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


if __name__ == "__main__":
    unittest.main()
