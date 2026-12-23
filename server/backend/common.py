"""Shared validation and error helpers for the QuizzHub Python backend."""
from __future__ import annotations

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
