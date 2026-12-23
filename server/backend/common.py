"""Shared validation, password hashing, and error helpers for QuizzHub."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]


class ApiError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def fail(code: str, message: str):
    raise ApiError(code, message)


def require_int(obj: dict, key: str, low: int = 1, high: int = 2**31 - 1) -> int:
    value = obj.get(key)
    if type(value) is not int or not low <= value <= high:
        fail("BAD_REQUEST", f"{key} must be an integer from {low} to {high}")
    return value


def page(payload: dict, max_limit: int = 50, default: int = 20):
    return (
        require_int({"value": payload.get("limit", default)}, "value", 1, max_limit),
        require_int({"value": payload.get("offset", 0)}, "value", 0),
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100000)
    return f"pbkdf2_sha256$100000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, digest = stored.split("$")
        count = int(iterations)
        if scheme != "pbkdf2_sha256" or not 1000 <= count <= 10000000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), count)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False
