"""Persistent NDJSON client with TCP byte-stream I/O in the C transport library."""

from __future__ import annotations

import ctypes
import json
import os
import uuid
from time import monotonic
from pathlib import Path
from typing import Any


class NetworkClientError(RuntimeError):
    """Raised when the C transport or remote server cannot complete an exchange."""


_LIBRARY = None


def _transport():
    global _LIBRARY
    if _LIBRARY is None:
        native = Path(__file__).resolve().parents[2] / "native"
        name = "quizzhub_transport.dll" if os.name == "nt" else "libquizzhub_transport.so"
        path = native / name
        if not path.exists():
            raise NetworkClientError(f"C transport library is missing: {path}; run make first")
        lib = ctypes.CDLL(str(path))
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
        lib.qh_send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        lib.qh_send.restype = ctypes.c_int
        lib.qh_receive.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t), ctypes.c_int,
        ]
        lib.qh_receive.restype = ctypes.c_int
        lib.qh_close.argtypes = [ctypes.c_void_p]
        lib.qh_close.restype = None
        _LIBRARY = lib
    return _LIBRARY


class NetworkClient:
    """Single persistent TCP/NDJSON connection backed by client/native/transport.c."""

    max_line_bytes = 64 * 1024
    max_response_line_bytes = 8 * 1024 * 1024
    _IDEMPOTENT_TYPES = frozenset({
        "PING",
        "LOGIN",
        "LOGOUT",
        "GET_MY_PROFILE",
        "GET_MY_ACTIVE_EXAM",
        "LIST_ROOMS",
        "LIST_QUESTIONS",
        "GET_ROOM_LOBBY",
        "GET_EXAM",
        "SAVE_ANSWER",
        "SUBMIT_EXAM",
        "GET_ROOM_RESULTS",
        "GET_LEADERBOARD",
        "SAVE_PRACTICE_ANSWER",
        "SUBMIT_PRACTICE",
        "GET_MY_HISTORY",
        "GET_MY_STATS",
    })

    def __init__(self, host: str = "127.0.0.1", port: int = 5050, timeout: float = 3.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._connection: int | None = None
        self._receive_buffer = None
        self.on_event = None

    def set_endpoint(self, host: str, port: int) -> None:
        clean_host = host.strip()
        if not clean_host or not (1 <= port <= 65535):
            raise ValueError("Invalid host or port")
        if clean_host != self.host or port != self.port:
            self.close()
            self.host = clean_host
            self.port = port

    def __enter__(self) -> "NetworkClient":
        return self

    def __exit__(self, _exc_type: object, _exc_value: object, _traceback: object) -> None:
        self.close()

    @property
    def connected(self) -> bool:
        return self._connection is not None

    def close(self) -> None:
        handle, self._connection = self._connection, None
        if handle is not None:
            _transport().qh_close(handle)

    def _ensure_connection(self) -> int:
        if self._connection is None:
            handle = _transport().qh_open(
                self.host.encode("utf-8"),
                self.port,
                max(1, int(self.timeout * 1000)),
            )
            if not handle:
                raise NetworkClientError(f"Cannot reach {self.host}:{self.port}")
            self._connection = handle
        return self._connection

    def request(
        self,
        message_type: str,
        payload: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        identifier = request_id or str(uuid.uuid4())
        request: dict[str, Any] = {
            "type": message_type,
            "request_id": identifier,
            "payload": payload or {},
        }
        if token is not None:
            request["token"] = token
        encoded = (json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(encoded) > self.max_line_bytes:
            raise NetworkClientError("Request exceeds the 64 KiB NDJSON limit")

        input_buffer = ctypes.create_string_buffer(encoded)
        for attempt in range(2):
            reused = self._connection is not None
            try:
                handle = self._ensure_connection()
                rc = _transport().qh_send(handle, input_buffer, len(encoded))
                if rc:
                    raise NetworkClientError(f"C transport send failed (code {rc})")
                deadline = monotonic() + self.timeout
                while monotonic() < deadline:
                    response = self.receive(max(1, int((deadline - monotonic()) * 1000)))
                    if response is None:
                        continue
                    if self.is_event(response):
                        if self.on_event is not None:
                            self.on_event(response)
                        continue
                    if response.get("request_id") != identifier:
                        raise NetworkClientError("Server response request_id does not match")
                    return response
                raise NetworkClientError("Server response timed out")
            except NetworkClientError as error:
                self.close()
                message = str(error)
                is_transport_error = (
                    "send failed" in message or "receive failed" in message
                )
                # Transparently reconnect once if a previously idle persistent
                # socket was closed by the server, without replaying non-idempotent
                # writes when the server outcome is uncertain.
                can_retry = (
                    attempt == 0
                    and reused
                    and is_transport_error
                    and ("send failed" in message or message_type in self._IDEMPOTENT_TYPES)
                )
                if not can_retry:
                    raise
        raise NetworkClientError("Server response timed out")

    @staticmethod
    def is_event(message):
        kind = message.get("type")
        return isinstance(kind, str) and kind.startswith("EVENT_") and "request_id" not in message

    def receive(self, timeout_ms=0):
        if not self.connected:
            return None
        if self._receive_buffer is None:
            self._receive_buffer = ctypes.create_string_buffer(self.max_response_line_bytes)
        size = ctypes.c_size_t()
        rc = _transport().qh_receive(
            self._connection, self._receive_buffer, len(self._receive_buffer),
            ctypes.byref(size), timeout_ms,
        )
        if rc == 1:
            return None
        if rc:
            self.close()
            raise NetworkClientError(f"C transport receive failed (code {rc})")
        try:
            message = json.loads(self._receive_buffer.raw[:size.value].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            self.close()
            raise NetworkClientError("Server returned invalid JSON") from error
        if not isinstance(message, dict):
            self.close()
            raise NetworkClientError("Server returned invalid JSON object")
        return message

    def ping(self, *, request_id: str | None = None) -> dict[str, Any]:
        return self.request("PING", {}, request_id=request_id)
