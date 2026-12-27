"""Length-prefixed stdin/stdout IPC worker for the QuizzHub C gateway."""

from __future__ import annotations

import json
import hashlib
import queue
import os
import struct
import sqlite3
import sys
import threading
from pathlib import Path
import time

from .app import Application
from .activity_log import log_system_error
from .common import SERVER
from .database import init_db

MAX_IPC = 8 * 1024 * 1024 + 65536


def read_exact(stream, count: int) -> bytes | None:
    chunks = bytearray()
    while len(chunks) < count:
        piece = stream.read(count - len(chunks))
        if not piece:
            return None
        chunks.extend(piece)
    return bytes(chunks)


def main() -> None:
    if os.name == "nt" and os.environ.get("QUIZZHUB_GATEWAY_PID"):
        import ctypes

        parent_pid = int(os.environ["QUIZZHUB_GATEWAY_PID"])
        kernel = ctypes.windll.kernel32
        parent = kernel.OpenProcess(0x00100000, False, parent_pid)
        if parent:

            def watch_parent() -> None:
                kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
                os._exit(0)

            threading.Thread(target=watch_parent, daemon=True).start()

    db_path = Path(
        os.environ.get("QUIZZHUB_DB_PATH") or SERVER / "data" / "exam.db"
    ).resolve()
    try:
        initial = init_db(db_path)
        initial.close()
    except (OSError, sqlite3.Error) as error:
        log_system_error("startup", error)
        raise SystemExit(1) from None

    failures: dict[str, tuple[int, float]] = {}
    events = queue.SimpleQueue()
    connections = {}

    def expiry_loop():
        while True:
            timer_app = None
            try:
                timer_app = Application(init_db(db_path), events.put)
                timer_app.expire()
            except Exception as error:
                log_system_error("expiry", error)
            finally:
                if timer_app is not None:
                    timer_app.db.close()

            time.sleep(1)

    threading.Thread(target=expiry_loop, daemon=True).start()
    source, target = sys.stdin.buffer, sys.stdout.buffer
    while True:
        header = read_exact(source, 4)
        if header is None:
            break
        size = struct.unpack(">I", header)[0]
        if size > MAX_IPC:
            break
        body = read_exact(source, size)
        if body is None:
            break
        request = None
        pending = []
        try:
            incoming = json.loads(body)
            request = incoming.get("request")
            peer_ip = incoming.get("peer_ip", "")
            app = Application(init_db(db_path), events.put)
            app.failures = failures
            try:
                cid = incoming.get("connection_id", 0)
                internal = incoming.get("internal") is True
                kind = request.get("type") if isinstance(request, dict) else None
                if internal and kind == "__CONNECTION_CLOSED":
                    connections.pop(cid, None)
                    app.log(None, "CONNECTION_CLOSED", "connection", cid)
                    response = {"type": "OK", "request_id": None, "data": {}}
                elif internal and kind == "__POLL_EVENTS":
                    response = {"type": "OK", "request_id": None, "data": {}}
                    for _ in range(128):
                        try:
                            item = events.get_nowait()
                        except queue.Empty:
                            break
                        message = json.dumps(item["event"], ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
                        for target_id, (uid, digest) in list(connections.items()):
                            if not app.one("SELECT 1 FROM sessions WHERE token_hash=? AND revoked_at IS NULL AND expires_at>datetime('now')", (digest,)):
                                connections.pop(target_id, None)
                            elif uid in item["recipients"]:
                                pending.append((target_id, message))
                else:
                    if kind == "LOGIN":
                        connections.pop(cid, None)
                    token = request.get("token") if isinstance(request, dict) else None
                    if isinstance(token, str):
                        digest = hashlib.sha256(token.encode()).hexdigest()
                        session = app.one("SELECT user_id FROM sessions WHERE token_hash=? AND revoked_at IS NULL AND expires_at>datetime('now')", (digest,))
                        if session:
                            connections[cid] = (session[0], digest)
                        else:
                            connections.pop(cid, None)
                    elif kind not in ("PING", "REGISTER", "LOGIN"):
                        connections.pop(cid, None)
                    response = app.handle_request(request, peer_ip)
                    if response.get("type") == "OK" and kind == "LOGIN":
                        data = response["data"]
                        connections[cid] = (data["user"]["id"], hashlib.sha256(data["token"].encode()).hexdigest())
                    elif response.get("type") == "OK" and kind == "LOGOUT":
                        connections.pop(cid, None)
            finally:
                app.db.close()
        except (UnicodeDecodeError, ValueError, TypeError, AttributeError) as error:
            log_system_error("ipc", error)
            response = {
                "type": "ERROR",
                "request_id": None,
                "error": {"code": "BAD_REQUEST", "message": "Invalid request JSON"},
            }

        except (OSError, sqlite3.Error) as error:
            log_system_error("worker", error)
            response = {
                "type": "ERROR", "request_id": request.get("request_id") if isinstance(request, dict) else None,
                "error": {"code": "INTERNAL_ERROR", "message": "Internal server error"},
            }

        encoded = json.dumps(
            response, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(encoded) + 1 > 8 * 1024 * 1024:
            encoded = json.dumps(
                {
                    "type": "ERROR",
                    "request_id": response.get("request_id"),
                    "error": {
                        "code": "INTERNAL_ERROR",
                        "message": "Response exceeds 8 MiB",
                    },
                }
            ).encode("utf-8")
        packet = bytearray(struct.pack(">I", len(encoded)) + encoded)
        for cid, message in pending:
            if len(packet) + 8 + len(message) > MAX_IPC:
                log_system_error("event_delivery", ValueError())
                break
            packet.extend(struct.pack(">II", cid, len(message)))
            packet.extend(message)
        target.write(struct.pack(">I", len(packet)) + packet)
        target.flush()


if __name__ == "__main__":
    main()
