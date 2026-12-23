from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parents[1]
SERVER_BINARY = SERVER_DIR / "build" / "quizzhub-server"
if os.name == "nt":
    SERVER_BINARY = SERVER_BINARY.with_suffix(".exe")

TRANSPORT_LIB = (
    SERVER_DIR.parent
    / "client"
    / "native"
    / ("quizzhub_transport.dll" if os.name == "nt" else "libquizzhub_transport.so")
)


def receive_json_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Server closed the connection before its response")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


class TcpServerTests(unittest.TestCase):
    server: subprocess.Popen[str]
    port: int
    temp_dir: tempfile.TemporaryDirectory[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(cls.temp_dir.name) / "tcp_server_test.db"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            cls.port = int(probe.getsockname()[1])
        env = os.environ.copy()
        env["QUIZZHUB_DB_PATH"] = str(db_path)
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
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.5) as probe_conn:
                    probe_conn.sendall(b'{"type":"PING","request_id":"ready","payload":{}}\n')
                    if receive_json_line(probe_conn).get("type") == "OK":
                        return
            except (OSError, AssertionError, ValueError):
                time.sleep(0.03)
        cls.tearDownClass()
        raise RuntimeError("TCP gateway server did not start in time")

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

    def connect(self) -> socket.socket:
        connection = socket.create_connection(("127.0.0.1", self.port), timeout=2)
        self.addCleanup(connection.close)
        return connection

    def test_two_concurrent_clients_ping_with_matching_request_ids(self) -> None:
        barrier = threading.Barrier(2)
        responses: dict[str, dict[str, object]] = {}
        errors: list[BaseException] = []

        def worker(req_id: str) -> None:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=2) as conn:
                    barrier.wait(timeout=2)
                    msg = json.dumps({"type": "PING", "request_id": req_id, "payload": {}}) + "\n"
                    conn.sendall(msg.encode("utf-8"))
                    responses[req_id] = receive_json_line(conn)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        t1 = threading.Thread(target=worker, args=("ping-client-1",))
        t2 = threading.Thread(target=worker, args=("ping-client-2",))
        t1.start()
        t2.start()
        t1.join(timeout=3)
        t2.join(timeout=3)

        self.assertEqual(errors, [])
        self.assertEqual(
            responses["ping-client-1"],
            {"type": "OK", "request_id": "ping-client-1", "data": {"message": "pong"}},
        )
        self.assertEqual(
            responses["ping-client-2"],
            {"type": "OK", "request_id": "ping-client-2", "data": {"message": "pong"}},
        )

    def test_invalid_json_gets_standard_error(self) -> None:
        connection = self.connect()
        connection.sendall(b"not-json\n")
        response = receive_json_line(connection)
        self.assertEqual(response["type"], "ERROR")
        self.assertEqual(response["request_id"], None)
        self.assertEqual(response["error"]["code"], "BAD_REQUEST")  # type: ignore[index]

    def test_unsupported_request_type_returns_not_found(self) -> None:
        connection = self.connect()
        connection.sendall(b'{"type":"UNKNOWN_ACTION","request_id":"unk-1","payload":{}}\n')
        response = receive_json_line(connection)
        self.assertEqual(response["type"], "ERROR")
        self.assertEqual(response["request_id"], "unk-1")
        self.assertEqual(response["error"]["code"], "NOT_FOUND")  # type: ignore[index]

    def test_c_transport_library_ping_roundtrip(self) -> None:
        self.assertTrue(TRANSPORT_LIB.exists(), f"Missing C transport library: {TRANSPORT_LIB}")
        lib = ctypes.CDLL(str(TRANSPORT_LIB))
        lib.qh_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        lib.qh_open.restype = ctypes.c_void_p
        lib.qh_exchange.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.qh_exchange.restype = ctypes.c_int
        lib.qh_close.argtypes = [ctypes.c_void_p]
        lib.qh_close.restype = None

        handle = lib.qh_open(b"127.0.0.1", self.port, 2000)
        self.assertTrue(handle)
        try:
            payload = b'{"type":"PING","request_id":"c-lib-ping","payload":{}}\n'
            out_buf = ctypes.create_string_buffer(4096)
            out_size = ctypes.c_size_t()
            rc = lib.qh_exchange(handle, payload, len(payload), out_buf, len(out_buf), ctypes.byref(out_size))
            self.assertEqual(rc, 0)
            parsed = json.loads(out_buf.raw[: out_size.value].decode("utf-8"))
            self.assertEqual(
                parsed,
                {"type": "OK", "request_id": "c-lib-ping", "data": {"message": "pong"}},
            )
        finally:
            lib.qh_close(handle)


if __name__ == "__main__":
    unittest.main()
