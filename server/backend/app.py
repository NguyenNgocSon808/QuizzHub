"""Python application dispatcher for QuizzHub; TCP networking lives in C."""
from __future__ import annotations

import sqlite3
import sys
from contextlib import contextmanager

from .auth import AuthMixin
from .common import ApiError, fail

TYPES = {"PING", "REGISTER"}


class Application(AuthMixin):
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def one(self, sql: str, args=()):
        return self.db.execute(sql, args).fetchone()

    def rows(self, sql: str, args=()):
        return [dict(row) for row in self.db.execute(sql, args)]

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def handle_request(self, request: dict, peer_ip: str) -> dict:
        del peer_ip
        request_id = request.get("request_id") if isinstance(request, dict) else None
        if not isinstance(request_id, str) or not request_id or len(request_id.encode()) >= 128:
            request_id = None
        try:
            if not isinstance(request, dict):
                fail("BAD_REQUEST", "Message must be a JSON object")
            if request_id is None:
                fail("BAD_REQUEST", "request_id must be a JSON string")
            kind = request.get("type")
            if not isinstance(kind, str) or not kind:
                fail("BAD_REQUEST", "type must be a JSON string")
            if kind not in TYPES:
                fail("NOT_FOUND", "Unsupported request type")
            payload = request.get("payload", {})
            if not isinstance(payload, dict):
                fail("BAD_REQUEST", "payload must be a JSON object")
            if kind == "PING":
                data = {"message": "pong"}
            elif kind == "REGISTER":
                data = self.register(payload)
            else:
                fail("NOT_FOUND", "Unsupported request type")
            return {"type": "OK", "request_id": request_id, "data": data}
        except ApiError as error:
            return {
                "type": "ERROR",
                "request_id": request_id,
                "error": {"code": error.code, "message": str(error)},
            }
        except (sqlite3.Error, ValueError, TypeError) as error:
            print(f"backend error: {type(error).__name__}: {error}", file=sys.stderr)
            return {
                "type": "ERROR",
                "request_id": request_id,
                "error": {"code": "INTERNAL_ERROR", "message": "Internal server error"},
            }
