"""Python application dispatcher for QuizzHub; TCP networking lives in C."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager

from .auth import AuthMixin
from .questions import QuestionMixin
from .common import ApiError, fail
from .activity_log import ActivityLogMixin, log_system_error, write_log
from .rooms import RoomMixin
from .practice import PracticeMixin
from .history import HistoryMixin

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
    "GET_MY_ACTIVE_EXAM",
    "END_ROOM",
    "GET_ROOM_RESULTS",
    "START_PRACTICE",
    "SAVE_PRACTICE_ANSWER",
    "SUBMIT_PRACTICE",
    "GET_MY_HISTORY",
    "GET_MY_STATS",
    "IMPORT_QUESTIONS",
    "GET_MY_PROFILE",
    "UPDATE_MY_PROFILE",
    "GET_LEADERBOARD",
    "LIST_ACTIVITY_LOGS",
}


class Application(AuthMixin, QuestionMixin, RoomMixin, PracticeMixin, HistoryMixin, ActivityLogMixin):
    def __init__(self, db: sqlite3.Connection, event_sink=None):
        self.db = db
        self.failures: dict[str, tuple[int, float]] = {}
        self._transaction_logs = None
        self._denied = []
        self.event_sink = event_sink
        self._pending_events = None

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

        attempts = self.rows(
            "SELECT id, user_id FROM practice_sessions "
            "WHERE state='IN_PROGRESS' AND ended_at<=datetime('now')"
        )

        for attempt in attempts:
            with self.transaction():
                # Kiểm tra lại vì bài có thể vừa được nộp.
                expired = self.one(
                    "SELECT 1 FROM practice_sessions "
                    "WHERE id=? AND state='IN_PROGRESS' "
                    "AND ended_at<=datetime('now')",
                    (attempt["id"],),
                )
                if expired:
                    self.finish_practice(attempt["id"], attempt["user_id"])

    def log(self, actor, action, entity_type="user", entity_id="self", detail=None):
        detail = detail or {}
        record = {
            "actor_id": actor,
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "detail": detail,
        }
        try:
            self.db.execute(
                "INSERT INTO activity_logs(actor_id,action,entity_type,entity_id,detail_json) "
                "VALUES(?,?,?,?,?)",
                (actor, action, entity_type, str(entity_id), json.dumps(detail)),
            )
        except sqlite3.Error as error:
            write_log(
                {
                    "action": "SYSTEM_ERROR",
                    "detail": {
                        "component": "activity_logs",
                        "error_type": type(error).__name__,
                    },
                }
            )
        if self._transaction_logs is None:
            write_log(record)
        else:
            self._transaction_logs.append(record)

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        self._transaction_logs = []
        self._pending_events = []
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            self._transaction_logs = None
            # Denied attempts remain auditable even when the operation rolled back.
            for actor in self._denied:
                self.log(actor, "ACCESS_DENIED")
            raise
        else:
            for record in self._transaction_logs:
                write_log(record)
            if self.event_sink is not None:
                for event in self._pending_events:
                    try:
                        self.event_sink(event)
                    except Exception as error:
                        log_system_error("event_delivery", error)
        finally:
            self._transaction_logs = None
            self._denied.clear()
            self._pending_events = None

    def queue_room_event(self, kind, room_id, data=None, recipients=None):
        if self._pending_events is None:
            raise RuntimeError("Room events must be queued within a transaction")
        if recipients is None:
            recipients = [row[0] for row in self.db.execute(
                "SELECT owner_id FROM exam_rooms WHERE id=? UNION "
                "SELECT user_id FROM room_participants WHERE room_id=?",
                (room_id, room_id),
            )]
        self._pending_events.append({
            "recipients": recipients,
            "event": {"type": kind, "data": {"room_id": room_id, **(data or {})}},
        })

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
        actor = user["id"] if user else None
        if self._transaction_logs is not None:
            self._denied.append(actor)
        else:
            self.log(actor, "ACCESS_DENIED")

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
            self.log(
                None,
                "SYSTEM_ERROR",
                "backend",
                "request",
                {"error_type": type(error).__name__},
            )
            return {
                "type": "ERROR",
                "request_id": request_id,
                "error": {"code": "INTERNAL_ERROR", "message": "Internal server error"},
            }
