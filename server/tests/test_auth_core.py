from __future__ import annotations

import contextlib
import hashlib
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


class AuthCoreTests(unittest.TestCase):
    server: subprocess.Popen[str]
    port: int
    temp_dir: tempfile.TemporaryDirectory[str]
    db_path: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.temp_dir.name) / "auth_core.db"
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
                        return
            except (OSError, AssertionError, ValueError):
                time.sleep(0.03)
        cls.tearDownClass()
        raise RuntimeError("Auth server did not start in time")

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
        request_id: str = "auth-req",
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

    def test_01_register_success_and_duplicate_conflict(self) -> None:
        res = self.send_request(
            "REGISTER",
            {"username": "host_son", "password": "StrongPassword123", "role": "HOST"},
            request_id="reg-host",
        )
        self.assertEqual(res["type"], "OK")
        self.assertEqual(res["request_id"], "reg-host")
        user = res["data"]["user"]  # type: ignore[index]
        self.assertEqual(user["username"], "host_son")
        self.assertEqual(user["role"], "HOST")
        self.assertNotIn("password", json.dumps(res).lower())

        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            row = db.execute(
                "SELECT password_hash FROM users WHERE username = 'host_son'"
            ).fetchone()
            self.assertIsNotNone(row)
            stored_hash = row[0]
            self.assertTrue(stored_hash.startswith("pbkdf2_sha256$100000$"))
            self.assertNotEqual(stored_hash, "StrongPassword123")

        dup = self.send_request(
            "REGISTER",
            {"username": "host_son", "password": "AnotherPassword123"},
            request_id="reg-dup",
        )
        self.assertEqual(dup["type"], "ERROR")
        self.assertEqual(dup["error"]["code"], "CONFLICT")  # type: ignore[index]

    def test_02_register_validation_errors(self) -> None:
        short_user = self.send_request(
            "REGISTER",
            {"username": "ab", "password": "StrongPassword123"},
            request_id="reg-short-user",
        )
        self.assertEqual(short_user["type"], "ERROR")
        self.assertEqual(short_user["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

        bad_chars = self.send_request(
            "REGISTER",
            {"username": "bad user!", "password": "StrongPassword123"},
            request_id="reg-bad-chars",
        )
        self.assertEqual(bad_chars["type"], "ERROR")
        self.assertEqual(bad_chars["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

        short_pass = self.send_request(
            "REGISTER",
            {"username": "valid_user", "password": "123"},
            request_id="reg-short-pass",
        )
        self.assertEqual(short_pass["type"], "ERROR")
        self.assertEqual(short_pass["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

        bad_role = self.send_request(
            "REGISTER",
            {"username": "valid_user_2", "password": "StrongPassword123", "role": "SUPERUSER"},
            request_id="reg-bad-role",
        )
        self.assertEqual(bad_role["type"], "ERROR")
        self.assertEqual(bad_role["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

        admin_self_reg = self.send_request(
            "REGISTER",
            {"username": "self_admin", "password": "StrongPassword123", "role": "ADMIN"},
            request_id="reg-admin-blocked",
        )
        self.assertEqual(admin_self_reg["type"], "ERROR")
        self.assertEqual(admin_self_reg["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

    def test_03_login_pbkdf2_token_hash_and_wrong_password(self) -> None:
        reg = self.send_request(
            "REGISTER",
            {"username": "student_login", "password": "SecretPass999"},
            request_id="reg-login-user",
        )
        self.assertEqual(reg["type"], "OK")

        missing = self.send_request("LOGIN", {"username": "student_login"}, request_id="login-missing")
        self.assertEqual(missing["type"], "ERROR")
        self.assertEqual(missing["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

        wrong = self.send_request(
            "LOGIN",
            {"username": "student_login", "password": "WrongPassword999"},
            request_id="login-wrong",
        )
        self.assertEqual(wrong["type"], "ERROR")
        self.assertEqual(wrong["error"]["code"], "UNAUTHORIZED")  # type: ignore[index]

        ok = self.send_request(
            "LOGIN",
            {"username": "student_login", "password": "SecretPass999"},
            request_id="login-ok",
        )
        self.assertEqual(ok["type"], "OK")
        self.assertEqual(ok["request_id"], "login-ok")
        data = ok["data"]  # type: ignore[index]
        token = data["token"]  # type: ignore[index]
        self.assertIsInstance(token, str)
        self.assertEqual(len(token), 64)
        self.assertIn("expires_at", data)  # type: ignore[arg-type]
        self.assertEqual(data["user"]["username"], "student_login")  # type: ignore[index]
        self.assertEqual(data["user"]["display_name"], "student_login")  # type: ignore[index]
        self.assertNotIn("password", json.dumps(ok).lower())

        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            hashed_row = db.execute(
                "SELECT token_hash FROM sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            self.assertIsNotNone(hashed_row)
            raw_row = db.execute(
                "SELECT token_hash FROM sessions WHERE token_hash = ?",
                (token,),
            ).fetchone()
            self.assertIsNone(raw_row)

    def test_04_protected_requests_logout_and_expired_session(self) -> None:
        reg = self.send_request(
            "REGISTER",
            {"username": "student_session", "password": "SessionPass999"},
            request_id="reg-session-user",
        )
        self.assertEqual(reg["type"], "OK")

        # Missing or invalid token rejected on protected request
        no_tok = self.send_request("LOGOUT", {}, request_id="logout-no-tok")
        self.assertEqual(no_tok["type"], "ERROR")
        self.assertEqual(no_tok["error"]["code"], "UNAUTHORIZED")  # type: ignore[index]

        bad_tok = self.send_request("LOGOUT", {}, request_id="logout-bad-tok", token="0" * 64)
        self.assertEqual(bad_tok["type"], "ERROR")
        self.assertEqual(bad_tok["error"]["code"], "UNAUTHORIZED")  # type: ignore[index]

        # Valid login + logout revokes session
        login_res = self.send_request(
            "LOGIN",
            {"username": "student_session", "password": "SessionPass999"},
            request_id="login-session",
        )
        self.assertEqual(login_res["type"], "OK")
        token = login_res["data"]["token"]  # type: ignore[index]

        logout_res = self.send_request("LOGOUT", {}, request_id="logout-ok", token=token)
        self.assertEqual(logout_res["type"], "OK")
        self.assertEqual(logout_res["data"], {"logged_out": True})

        # Reusing revoked token fails with UNAUTHORIZED
        after_logout = self.send_request("LOGOUT", {}, request_id="logout-revoked", token=token)
        self.assertEqual(after_logout["type"], "ERROR")
        self.assertEqual(after_logout["error"]["code"], "UNAUTHORIZED")  # type: ignore[index]

        # Expired session fails with UNAUTHORIZED
        login_exp = self.send_request(
            "LOGIN",
            {"username": "student_session", "password": "SessionPass999"},
            request_id="login-exp",
        )
        self.assertEqual(login_exp["type"], "OK")
        exp_token = login_exp["data"]["token"]  # type: ignore[index]
        exp_hash = hashlib.sha256(exp_token.encode("utf-8")).hexdigest()
        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            db.execute(
                "UPDATE sessions SET expires_at = datetime('now', '-1 hour') WHERE token_hash = ?",
                (exp_hash,),
            )
            db.commit()

        expired_res = self.send_request("LOGOUT", {}, request_id="logout-exp", token=exp_token)
        self.assertEqual(expired_res["type"], "ERROR")
        self.assertEqual(expired_res["error"]["code"], "UNAUTHORIZED")  # type: ignore[index]

    def test_05_room_owner_access_control(self) -> None:
        host_reg = self.send_request(
            "REGISTER",
            {"username": "acl_host_owner", "password": "HostPassword123", "role": "HOST"},
            request_id="acl-reg-host",
        )
        self.assertEqual(host_reg["type"], "OK")
        host_login = self.send_request(
            "LOGIN",
            {"username": "acl_host_owner", "password": "HostPassword123"},
            request_id="acl-login-host",
        )
        host_token = host_login["data"]["token"]  # type: ignore[index]
        host_id = host_login["data"]["user"]["id"]  # type: ignore[index]

        student_reg = self.send_request(
            "REGISTER",
            {"username": "acl_student_nonowner", "password": "StudentPassword123", "role": "STUDENT"},
            request_id="acl-reg-student",
        )
        self.assertEqual(student_reg["type"], "OK")
        student_login = self.send_request(
            "LOGIN",
            {"username": "acl_student_nonowner", "password": "StudentPassword123"},
            request_id="acl-login-student",
        )
        student_token = student_login["data"]["token"]  # type: ignore[index]

        with contextlib.closing(sqlite3.connect(self.db_path)) as db:
            question_id = db.execute(
                "INSERT INTO questions(content, topic, difficulty, is_active) "
                "VALUES ('Owner start question', 'TCP Socket', 'easy', 1)"
            ).lastrowid
            option_ids = []
            for position, label in enumerate("ABCD", start=1):
                option_ids.append(
                    db.execute(
                        "INSERT INTO question_options(question_id, label, content, position) "
                        "VALUES (?, ?, ?, ?)",
                        (question_id, label, f"Option {label}", position),
                    ).lastrowid
                )
            db.execute(
                "UPDATE questions SET correct_option_id = ? WHERE id = ?",
                (option_ids[0], question_id),
            )
            room_id = db.execute(
                "INSERT INTO exam_rooms(owner_id, name, status, duration_seconds) "
                "VALUES (?, 'Owner ACL Room', 'WAITING', 600)",
                (host_id,),
            ).lastrowid
            db.execute(
                "INSERT INTO room_question_rules(room_id, topic, difficulty, quantity) "
                "VALUES (?, 'TCP Socket', 'easy', 1)",
                (room_id,),
            )
            db.commit()

        # Student attempts START_ROOM -> FORBIDDEN
        forbidden = self.send_request(
            "START_ROOM",
            {"room_id": room_id},
            request_id="start-forbidden",
            token=student_token,
        )
        self.assertEqual(forbidden["type"], "ERROR")
        self.assertEqual(forbidden["error"]["code"], "FORBIDDEN")  # type: ignore[index]

        # Owner calls START_ROOM -> OK
        allowed = self.send_request(
            "START_ROOM",
            {"room_id": room_id},
            request_id="start-allowed",
            token=host_token,
        )
        self.assertEqual(allowed["type"], "OK")
        self.assertEqual(allowed["data"]["status"], "RUNNING")  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
