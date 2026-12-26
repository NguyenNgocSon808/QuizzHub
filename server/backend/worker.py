"""Length-prefixed stdin/stdout IPC worker for the QuizzHub C gateway."""

from __future__ import annotations

import json
import os
import struct
import sys
import threading
from pathlib import Path
import time

from .app import Application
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
    initial = init_db(db_path)
    initial.close()

    def expiry_loop():
        while True:
            timer_app = None
            try:
                timer_app = Application(init_db(db_path))
                timer_app.expire()
            except Exception as error:
                print(f"expiry error: {error}", file=sys.stderr)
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
        try:
            incoming = json.loads(body)
            request = incoming.get("request")
            peer_ip = incoming.get("peer_ip", "")
            app = Application(init_db(db_path))
            try:
                response = app.handle_request(request, peer_ip)
            finally:
                app.db.close()
        except (UnicodeDecodeError, ValueError, TypeError, AttributeError) as error:
            print(f"IPC error: {type(error).__name__}", file=sys.stderr)
            response = {
                "type": "ERROR",
                "request_id": None,
                "error": {"code": "BAD_REQUEST", "message": "Invalid request JSON"},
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
        target.write(struct.pack(">I", len(encoded)) + encoded)
        target.flush()


if __name__ == "__main__":
    main()
