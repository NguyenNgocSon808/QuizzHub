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


if __name__ == "__main__":
    unittest.main()
