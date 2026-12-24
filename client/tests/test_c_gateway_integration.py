from __future__ import annotations

import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from client.app.services.network_client import NetworkClient, NetworkClientError


def test_c_client_to_c_gateway_to_python_backend_auth_flow() -> None:
    server_dir = Path(__file__).resolve().parents[2] / "server"
    binary = server_dir / "build" / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")
    assert binary.exists(), f"Missing server binary: {binary}; run make first"

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "c_gateway_auth.db"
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
                    with NetworkClient("127.0.0.1", port, timeout=2.0) as probe_client:
                        if probe_client.ping(request_id="ping-ready")["data"] == {"message": "pong"}:
                            break
                except NetworkClientError:
                    time.sleep(0.05)
            else:
                raise AssertionError("C gateway did not answer PING in time")

            with NetworkClient("127.0.0.1", port, timeout=2.0) as client:
                reg = client.request(
                    "REGISTER",
                    {"username": "c_transport_user", "password": "Password123", "role": "STUDENT"},
                    request_id="c-reg",
                )
                assert reg["type"] == "OK"
                assert reg["request_id"] == "c-reg"

                login = client.request(
                    "LOGIN",
                    {"username": "c_transport_user", "password": "Password123"},
                    request_id="c-login",
                )
                assert login["type"] == "OK"
                token = login["data"]["token"]

                logout = client.request("LOGOUT", {}, token=token, request_id="c-logout")
                assert logout["type"] == "OK"
                assert logout["data"] == {"logged_out": True}

                revoked = client.request("LOGOUT", {}, token=token, request_id="c-revoked")
                assert revoked["type"] == "ERROR"
                assert revoked["error"]["code"] == "UNAUTHORIZED"
        finally:
            server.terminate()
            server.wait(timeout=3)
            if server.stderr:
                server.stderr.close()
            if os.name == "nt":
                time.sleep(0.2)
