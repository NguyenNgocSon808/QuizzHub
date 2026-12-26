"""Python application dispatcher for QuizzHub; TCP networking lives in C."""

from __future__ import annotations

import hashlib
import sqlite3
import sys
from contextlib import contextmanager

from .auth import AuthMixin
from .questions import QuestionMixin
from .common import ApiError, fail
from .rooms import RoomMixin

PUBLIC_TYPES = frozenset({"PING", "REGISTER", "LOGIN"})

TYPES = {
    "PING",
    "REGISTER",
    "LOGIN",
    "LOGOUT",
    "LIST_QUESTIONS",
    "CREATE_QUESTION",
    "UPDATE_QUESTION",
    "CREATE_ROOM",
    "LIST_ROOMS",
    "JOIN_ROOM",
    "GET_ROOM_LOBBY",
    "START_ROOM",
    "GET_EXAM",
    "SAVE_ANSWER",
    "SUBMIT_EXAM",
    "END_ROOM",
}


class Application(AuthMixin, QuestionMixin, RoomMixin):
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def one(self, sql: str, args=()):
        return self.db.execute(sql, args).fetchone()

    def rows(self, sql: str, args=()):
        return [dict(row) for row in self.db.execute(sql, args)]

    def room(self, room_id: int) -> dict:
        row = self.one("SELECT * FROM exam_rooms WHERE id=?", (room_id,))
        if row is None:
            fail("NOT_FOUND", "Room not found")
        return dict(row)

    def participant(self, room_id: int, user_id: int) -> dict | None:
        row = self.one(
            "SELECT * FROM room_participants WHERE room_id=? AND user_id=?",
            (room_id, user_id),
        )
        return dict(row) if row else None

    def expire(self):
        rooms = self.rows(
            "SELECT id FROM exam_rooms "
            "WHERE status='RUNNING' AND ended_at<=datetime('now')"
        )

        for room in rooms:
            with self.transaction():
                # Kiểm tra lại sau khi bắt đầu transaction.
                expired = self.one(
                    "SELECT 1 FROM exam_rooms "
                    "WHERE id=? AND status='RUNNING' "
                    "AND ended_at<=datetime('now')",
                    (room["id"],),
                )
                if expired:
                    self.finish_room(room["id"])

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def user(self, token: object) -> dict:
        if not isinstance(token, str) or not token:
            self.audit_denied(None)
            fail("UNAUTHORIZED", "Session token is required")
        row = self.one(
            "SELECT u.id,u.username,u.role,u.display_name,u.created_at "
            "FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>datetime('now')",
            (hashlib.sha256(token.encode()).hexdigest(),),
        )
        if row is None:
            self.audit_denied(None)
            fail("UNAUTHORIZED", "Session is invalid or expired")
        return dict(row)

    def audit_denied(self, user: dict | None) -> None:
        """Central hook invoked on authorization/authentication denials."""
        del user

    def require_roles(self, user: dict, roles: tuple[str, ...], message: str) -> None:
        if user.get("role") not in roles:
            self.audit_denied(user)
            fail("FORBIDDEN", message)

    def admin(self, user: dict) -> None:
        self.require_roles(user, ("ADMIN",), "Administrator access required")

    def require_room_owner(self, room: dict, user: dict) -> None:
        if room["owner_id"] != user["id"]:
            self.audit_denied(user)
            fail("FORBIDDEN", "Only the room owner can perform this action")

    def require_room_participant(self, room_id: int, user: dict) -> dict:
        participant = self.participant(room_id, user["id"])
        if participant is None:
            self.audit_denied(user)
            fail("FORBIDDEN", "You are not a participant")
        return participant

    def require_room_member(self, room: dict, user: dict) -> bool:
        is_owner = room["owner_id"] == user["id"]
        if not is_owner and self.participant(room["id"], user["id"]) is None:
            self.audit_denied(user)
            fail("FORBIDDEN", "Room access denied")
        return is_owner

    def handle_request(self, request: dict, peer_ip: str) -> dict:
        request_id = request.get("request_id") if isinstance(request, dict) else None
        if (
            not isinstance(request_id, str)
            or not request_id
            or len(request_id.encode()) >= 128
        ):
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
            if kind in PUBLIC_TYPES:
                if kind == "PING":
                    data = {"message": "pong"}
                elif kind == "REGISTER":
                    data = self.register(payload)
                else:
                    data = self.login(payload, peer_ip)
            else:
                user = self.user(request.get("token"))
                data = getattr(self, kind.lower())(user, payload, request.get("token"))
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
