"""Account registration and authentication handlers for QuizzHub."""
from __future__ import annotations

import re
import sqlite3

from .common import fail, hash_password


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
        return {"user": {"id": row.lastrowid, "username": username, "role": role}}
