"""Write structured activity records without exposing request payloads."""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading

from .common import SERVER, fail, page

_lock = threading.Lock()


def write_log(record):
    path = Path(os.environ.get("QUIZZHUB_LOG_PATH") or SERVER / "logs" / "server.log")
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(), **record}
    line = json.dumps(entry, ensure_ascii=False)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
    except OSError:
        print(line, file=sys.stderr)


def log_system_error(component, error):
    write_log({"action": "SYSTEM_ERROR", "detail": {
        "component": component, "error_type": type(error).__name__,
    }})


ACTION_GROUPS = {
    "account": ("REGISTER_SUCCESS", "LOGIN_SUCCESS", "LOGOUT", "PROFILE_UPDATED"),
    "security": ("LOGIN_FAILED", "LOGIN_RATE_LIMITED", "ACCESS_DENIED"),
    "exam": ("ROOM_CREATED", "ROOM_JOINED", "ROOM_STARTED", "ANSWER_SAVED",
             "EXAM_SUBMITTED", "EXAM_AUTO_SUBMITTED", "ROOM_ENDED"),
    "practice": ("PRACTICE_SUBMITTED",),
    "question": ("QUESTION_CREATED", "QUESTION_UPDATED", "QUESTIONS_IMPORTED"),
    "system": ("SYSTEM_ERROR", "CONNECTION_CLOSED"),
}


class ActivityLogMixin:
    def list_activity_logs(self, user, payload, token):
        self.admin(user)
        limit, offset = page(payload, default=25)
        filters = {}
        for key in ("actor", "action", "group", "target", "date_from", "date_to"):
            value = payload.get(key, "")
            if not isinstance(value, str) or len(value) > 200:
                fail("BAD_REQUEST", f"Invalid {key}")
            filters[key] = value.strip()

        for key in ("date_from", "date_to"):
            if filters[key]:
                try:
                    parsed = date.fromisoformat(filters[key])
                    if parsed.isoformat() != filters[key]:
                        raise ValueError()
                except ValueError:
                    fail("BAD_REQUEST", f"{key} must use YYYY-MM-DD")
        if filters["date_from"] and filters["date_to"] and filters["date_from"] > filters["date_to"]:
            fail("BAD_REQUEST", "date_from must not be after date_to")

        clauses, args = [], []
        if filters["actor"]:
            clauses.append("(instr(lower(COALESCE(u.username,'')), lower(?)) > 0 OR "
                           "instr(lower(COALESCE(u.display_name,'')), lower(?)) > 0)")
            args.extend([filters["actor"], filters["actor"]])
        if filters["action"]:
            clauses.append("l.action = ?")
            args.append(filters["action"])
        if filters["group"]:
            actions = ACTION_GROUPS.get(filters["group"])
            if actions is None:
                fail("BAD_REQUEST", "Invalid activity group")
            clauses.append("l.action IN (" + ",".join("?" for _ in actions) + ")")
            args.extend(actions)
        if filters["target"]:
            clauses.append("instr(lower(l.entity_id), lower(?)) > 0")
            args.append(filters["target"])
        if filters["date_from"]:
            clauses.append("l.created_at >= ?")
            args.append(filters["date_from"])
        if filters["date_to"]:
            clauses.append("substr(l.created_at,1,10) <= ?")
            args.append(filters["date_to"])

        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.rows(
            "SELECT l.id,l.created_at,l.actor_id,u.username,l.action,l.entity_type,"
            "l.entity_id,l.detail_json FROM activity_logs l "
            "LEFT JOIN users u ON u.id=l.actor_id" + where +
            " ORDER BY l.created_at DESC,l.id DESC LIMIT ? OFFSET ?",
            (*args, limit + 1, offset),
        )
        return {"logs": rows[:limit], "limit": limit, "offset": offset,
                "has_more": len(rows) > limit}
