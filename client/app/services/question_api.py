"""Question API methods for the desktop request service."""
from __future__ import annotations
from typing import Any


class QuestionApiMixin:
    def list_questions(
        self,
        *,
        query: str = "",
        topic: str = "",
        difficulty: str = "",
        include_inactive: bool = True,
        limit: int = 20,
        offset: int = 0,
    ) -> str:
        return self.request(
            "LIST_QUESTIONS",
            {
                "query": query,
                "topic": topic,
                "difficulty": difficulty,
                "include_inactive": 1 if include_inactive else 0,
                "limit": limit,
                "offset": offset,
            },
            authenticated=True,
        )

    def create_question(self, question: dict[str, Any]) -> str:
        return self.request("CREATE_QUESTION", question, authenticated=True)

    def update_question(
        self,
        question_id: int,
        *,
        question: dict[str, Any] | None = None,
        is_active: bool | None = None,
    ) -> str:
        payload: dict[str, Any] = {"id": question_id}
        if question is not None:
            payload["question"] = question
        if is_active is not None:
            payload["is_active"] = 1 if is_active else 0
        return self.request("UPDATE_QUESTION", payload, authenticated=True)
