from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from client.app.services.network_client import NetworkClient, NetworkClientError


def _read_line(connection: socket.socket) -> dict[str, object]:
    received = bytearray()
    while b"\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            raise AssertionError("Client closed connection before sending a full request")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


def test_network_client_reuses_connection_and_handles_split_and_large_responses() -> None:
    accepted_connections: list[int] = []
    large_data = {"content": "q" * (70 * 1024)}
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    host, port = listener.getsockname()

    def fake_server() -> None:
        try:
            connection, _ = listener.accept()
            accepted_connections.append(1)
            with connection:
                first = _read_line(connection)
                first_response = (
                    json.dumps(
                        {"type": "OK", "request_id": first["request_id"], "data": {"sequence": 1}}
                    ).encode("utf-8")
                    + b"\n"
                )
                connection.sendall(first_response[:9])
                time.sleep(0.02)
                connection.sendall(first_response[9:])

                second = _read_line(connection)
                second_response = (
                    json.dumps(
                        {"type": "OK", "request_id": second["request_id"], "data": large_data}
                    ).encode("utf-8")
                    + b"\n"
                )
                connection.sendall(second_response)
        finally:
            listener.close()

    server_thread = threading.Thread(target=fake_server, daemon=True)
    server_thread.start()
    client = NetworkClient(str(host), int(port), timeout=2.0)
    try:
        assert client.request("PING", request_id="first")["data"] == {"sequence": 1}
        assert client.request("PING", request_id="second")["data"] == large_data
    finally:
        client.close()
    server_thread.join(timeout=2.0)

    assert not server_thread.is_alive()
    assert accepted_connections == [1]


def test_network_client_rejects_oversized_request_and_mismatched_request_id() -> None:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    host, port = listener.getsockname()

    def fake_server() -> None:
        try:
            connection, _ = listener.accept()
            with connection:
                _ = _read_line(connection)
                wrong = json.dumps({"type": "OK", "request_id": "wrong-id", "data": {}}) + "\n"
                connection.sendall(wrong.encode("utf-8"))
        finally:
            listener.close()

    thread = threading.Thread(target=fake_server, daemon=True)
    thread.start()
    client = NetworkClient(str(host), int(port), timeout=2.0)
    try:
        with pytest.raises(NetworkClientError, match="64 KiB"):
            client.request("PING", {"pad": "x" * (65 * 1024)}, request_id="too-big")

        with pytest.raises(NetworkClientError, match="request_id"):
            client.ping(request_id="expected-id")
    finally:
        client.close()
    thread.join(timeout=2.0)


def test_network_client_ping_against_live_gateway() -> None:
    server_dir = Path(__file__).resolve().parents[2] / "server"
    binary = server_dir / "build" / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")
    assert binary.exists(), f"Missing server binary: {binary}; run make first"

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "client_ping.db"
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
                    with NetworkClient("127.0.0.1", port, timeout=2.0) as client:
                        res = client.ping(request_id="live-ping-1")
                        assert res == {"type": "OK", "request_id": "live-ping-1", "data": {"message": "pong"}}
                        res2 = client.ping(request_id="live-ping-2")
                        assert res2 == {"type": "OK", "request_id": "live-ping-2", "data": {"message": "pong"}}
                        return
                except NetworkClientError:
                    time.sleep(0.05)
            raise AssertionError("Gateway did not respond to NetworkClient.ping() in time")
        finally:
            server.terminate()
            server.wait(timeout=3)
            if server.stderr:
                server.stderr.close()
            if os.name == "nt":
                time.sleep(0.2)


def test_event_during_request_is_dispatched_before_response():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    def serve():
        peer, _ = listener.accept()
        with peer:
            request = _read_line(peer)
            event = {"type": "EVENT_ROOM_STARTED", "data": {"room_id": 1}}
            response = {"type": "OK", "request_id": request["request_id"], "data": {"message": "pong"}}
            peer.sendall((json.dumps(event) + "\n" + json.dumps(response) + "\n").encode())
        listener.close()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = NetworkClient("127.0.0.1", listener.getsockname()[1], timeout=2)
    events = []
    client.on_event = events.append
    try:
        assert client.ping(request_id="ping")["data"]["message"] == "pong"
        assert events == [{"type": "EVENT_ROOM_STARTED", "data": {"room_id": 1}}]
    finally:
        client.close()
        thread.join(timeout=2)
