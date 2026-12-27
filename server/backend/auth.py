"""Account registration, login, and session handlers for QuizzHub."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time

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
        username = p.get("username")
        password = p.get("password")
        if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
            fail("BAD_REQUEST", "username and password are required")
        now = time.monotonic()
        for key, limit in (("ip:" + peer_ip, 20), ("user:" + username, 5)):
            count, start = self.failures.get(key, (0, now))
            if now - start < 60 and count >= limit:
                self.log(None, "LOGIN_RATE_LIMITED", "user", username)
                fail("UNAUTHORIZED", "Too many failed login attempts. Try again later")
        row = self.one(
            "SELECT id,username,password_hash,role,"
            "COALESCE(NULLIF(display_name,''),username) AS display_name "
            "FROM users WHERE username=?",
            (username,),
        )
        if not row or not verify_password(password, row["password_hash"]):
            for key in ("ip:" + peer_ip, "user:" + username):
                count, start = self.failures.get(key, (0, now))
                self.failures[key] = (count + 1, start) if now - start < 60 else (1, now)
            self.log(row["id"] if row else None, "LOGIN_FAILED", "user", username)
            fail("UNAUTHORIZED", "Invalid username or password")
        self.failures.pop("user:" + username, None)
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

    def get_my_profile(self, user, p, token):
        return {"user": {**user, "display_name": user.get("display_name") or user["username"]}}

    def update_my_profile(self, user, p, token):
        name = p.get("display_name")
        changing_password = "current_password" in p or "new_password" in p
        if name is None and not changing_password:
            fail("BAD_REQUEST", "At least one profile change is required")
        if name is not None:
            if not isinstance(name, str) or not name.strip() or len(name.strip().encode()) > 96:
                fail("BAD_REQUEST", "display_name must contain 1 to 96 non-blank characters")
            name = name.strip()
        if changing_password:
            current, new = p.get("current_password"), p.get("new_password")
            if not isinstance(current, str) or not isinstance(new, str) or not 8 <= len(new.encode()) <= 128:
                fail("BAD_REQUEST", "current_password and new_password are both required")
            stored = self.one("SELECT password_hash FROM users WHERE id=?", (user["id"],))[0]
            if not verify_password(current, stored):
                fail("UNAUTHORIZED", "Current password is incorrect")
        with self.transaction():
            if name is not None:
                self.db.execute("UPDATE users SET display_name=? WHERE id=?", (name, user["id"]))
            if changing_password:
                self.db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new), user["id"]))
            self.log(user["id"], "PROFILE_UPDATED", "user", user["id"], {"display_name_changed": name is not None, "password_changed": changing_password})
        return {"user": {"id": user["id"], "username": user["username"], "display_name": name if name is not None else (user["display_name"] or user["username"]), "role": user["role"]}}
