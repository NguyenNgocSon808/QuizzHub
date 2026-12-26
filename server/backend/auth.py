"""Account registration, login, and session handlers for QuizzHub."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3

from .common import fail, hash_password, verify_password


class AuthMixin:
    def register(self, p: dict) -> dict:
        username = p.get("username")
        password = p.get("password")
        role = p.get("role", "STUDENT")
        if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
            fail("BAD_REQUEST", "Username must be 3-32 characters (letters, digits, _, -, .)")
        if not isinstance(password, str) or not 8 <= len(password.encode()) <= 128:
            fail("BAD_REQUEST", "Password must be at least 8 characters")
        if role not in ("STUDENT", "HOST", "ADMIN"):
            fail("BAD_REQUEST", "Invalid role")
        try:
            row = self.db.execute(
                "INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                (username, hash_password(password), role),
            )
        except sqlite3.IntegrityError:
            fail("CONFLICT", "Username already exists")
        self.log(row.lastrowid, "REGISTER_SUCCESS", "user", row.lastrowid)
        return {"user": {"id": row.lastrowid, "username": username, "role": role}}

    def login(self, p: dict, peer_ip: str) -> dict:
        del peer_ip
        username = p.get("username")
        password = p.get("password")
        if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
            fail("BAD_REQUEST", "username and password are required")
        row = self.one(
            "SELECT id,username,password_hash,role,"
            "COALESCE(NULLIF(display_name,''),username) AS display_name "
            "FROM users WHERE username=?",
            (username,),
        )
        if not row or not verify_password(password, row["password_hash"]):
            self.log(row["id"] if row else None, "LOGIN_FAILED", "user")
            fail("UNAUTHORIZED", "Invalid username or password")
        token = secrets.token_hex(32)
        hashed = hashlib.sha256(token.encode()).hexdigest()
        self.db.execute(
            "INSERT INTO sessions(token_hash,user_id,expires_at) "
            "VALUES(?,?,datetime('now','+24 hours'))",
            (hashed, row["id"]),
        )
        expires = self.one("SELECT expires_at FROM sessions WHERE token_hash=?", (hashed,))[0]
        self.log(row["id"], "LOGIN_SUCCESS", "session", row["id"])
        return {
            "token": token,
            "expires_at": expires,
            "user": {
                "id": row["id"],
                "username": username,
                "display_name": row["display_name"],
                "role": row["role"],
            },
        }

    def logout(self, user: dict, p: dict, token: str) -> dict:
        del p
        self.db.execute(
            "UPDATE sessions SET revoked_at=CURRENT_TIMESTAMP WHERE token_hash=?",
            (hashlib.sha256(token.encode()).hexdigest(),),
        )
        self.log(user["id"], "LOGOUT", "session", user["id"])
        return {"logged_out": True}
