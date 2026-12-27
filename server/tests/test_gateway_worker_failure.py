"""The C gateway must answer promptly if its Python worker cannot start."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


SERVER = Path(__file__).resolve().parents[1]
BINARY = SERVER / "build" / ("quizzhub-server.exe" if os.name == "nt" else "quizzhub-server")


class GatewayWorkerFailureTests(unittest.TestCase):
    def test_unavailable_worker_returns_internal_error(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with tempfile.TemporaryDirectory() as temporary:
            # SQLite cannot open a directory as a database file.
            env = dict(os.environ, QUIZZHUB_DB_PATH=temporary)
            server = subprocess.Popen(
                [str(BINARY), str(port)],
                cwd=SERVER,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                deadline = time.monotonic() + 5
                while True:
                    try:
                        client = socket.create_connection(("127.0.0.1", port), timeout=0.2)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.03)
                with client:
                    client.settimeout(3)
                    client.sendall(
                        b'{"type":"PING","request_id":"worker-down","payload":{}}\n'
                    )
                    response = json.loads(client.makefile("rb").readline())
                self.assertEqual(response["type"], "ERROR")
                self.assertEqual(response["error"]["code"], "INTERNAL_ERROR")

                # Gateway remains alive and answers subsequent callers cleanly.
                with socket.create_connection(("127.0.0.1", port), timeout=3) as second:
                    second.settimeout(3)
                    second.sendall(
                        b'{"type":"PING","request_id":"worker-down-2","payload":{}}\n'
                    )
                    response2 = json.loads(second.makefile("rb").readline())
                self.assertEqual(response2["type"], "ERROR")
                self.assertEqual(response2["error"]["code"], "INTERNAL_ERROR")
            finally:
                server.terminate()
                server.wait(timeout=3)
                if os.name == "nt":
                    time.sleep(0.2)


if __name__ == "__main__":
    unittest.main()
