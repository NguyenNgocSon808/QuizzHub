"""Python business handlers for practice."""

from __future__ import annotations

from .common import fail, require_int


class PracticeMixin:
    def practice_questions(self, attempt_id):
        questions = self.rows(
            "SELECT q.question_id AS id,q.position,q.content_snapshot AS content,"
            "a.selected_option_position FROM practice_session_questions q "
            "LEFT JOIN practice_answers a ON a.session_id=q.session_id "
            "AND a.question_id=q.question_id WHERE q.session_id=? ORDER BY q.position",
            (attempt_id,),
        )
        for q in questions:
            q["options"] = self.rows(
                "SELECT position,label,content_snapshot AS content "
                "FROM practice_session_options WHERE session_id=? "
                "AND question_id=? ORDER BY position",
                (attempt_id, q["id"]),
            )
        return questions

    def start_practice(self, user, p, token):
        topic, difficulty = p.get("topic"), p.get("difficulty")
        if (
            not isinstance(topic, str)
            or not topic.strip()
            or difficulty not in ("easy", "medium", "hard")
        ):
            fail("BAD_REQUEST", "Invalid practice topic or difficulty")
        topic = topic.strip()
        count = require_int(p, "question_count", 1, 20)
        duration = require_int(p, "duration_seconds", 60, 7200)
        available = self.one(
            "SELECT COUNT(*) FROM questions WHERE is_active=1 AND topic=? AND difficulty=?",
            (topic, difficulty),
        )[0]
        if available < count:
            fail(
                "CONFLICT",
                f"Not enough active questions: need {count}, available {available}",
            )
        with self.transaction():
            attempt_id = self.db.execute(
                "INSERT INTO practice_sessions"
                "(user_id,topic,difficulty,question_count,duration_seconds,ended_at) "
                "VALUES(?,?,?,?,?,datetime('now','+' || ? || ' seconds'))",
                (user["id"], topic, difficulty, count, duration, duration),
            ).lastrowid
            questions = self.rows(
                "SELECT q.id,q.content,q.correct_option_id,q.topic,q.difficulty,"
                "o.position AS correct_position FROM questions q "
                "JOIN question_options o ON o.id=q.correct_option_id "
                "WHERE q.is_active=1 AND q.topic=? AND q.difficulty=? "
                "ORDER BY RANDOM() LIMIT ?",
                (topic, difficulty, count),
            )
            if len(questions) != count:
                fail("CONFLICT", "Not enough active questions")
            for position, q in enumerate(questions, 1):
                options = self.rows(
                    "SELECT position,label,content FROM question_options WHERE question_id=? ORDER BY position",
                    (q["id"],),
                )
                if len(options) != 4:
                    fail("CONFLICT", "Question has incomplete options")
                self.db.execute(
                    "INSERT INTO practice_session_questions"
                    "(session_id,question_id,position,content_snapshot,"
                    "correct_option_position,topic_snapshot,difficulty_snapshot) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (
                        attempt_id,
                        q["id"],
                        position,
                        q["content"],
                        q["correct_position"],
                        q["topic"],
                        q["difficulty"],
                    ),
                )
                for option in options:
                    self.db.execute(
                        "INSERT INTO practice_session_options"
                        "(session_id,question_id,position,label,content_snapshot) "
                        "VALUES(?,?,?,?,?)",
                        (
                            attempt_id,
                            q["id"],
                            option["position"],
                            option["label"],
                            option["content"],
                        ),
                    )
        row = self.one(
            "SELECT ended_at,MAX(0,CAST(strftime('%s',ended_at)-"
            "strftime('%s','now') AS INTEGER)) AS remaining_seconds "
            "FROM practice_sessions WHERE id=?",
            (attempt_id,),
        )
        return {
            "attempt_id": attempt_id,
            "ended_at": row["ended_at"],
            "remaining_seconds": row["remaining_seconds"],
            "questions": self.practice_questions(attempt_id),
        }

    def practice_owner(self, user, attempt_id):
        row = self.one(
            "SELECT * FROM practice_sessions WHERE id=? AND user_id=?",
            (attempt_id, user["id"]),
        )
        if row is None:
            fail("NOT_FOUND", "Practice attempt not found")
        return dict(row)

    def save_practice_answer(self, user, p, token):
        attempt_id, question_id, selected = (
            require_int(
                p, key, 1, 4 if key == "selected_option_position" else 2**31 - 1
            )
            for key in ("attempt_id", "question_id", "selected_option_position")
        )
        with self.transaction():
            attempt = self.practice_owner(user, attempt_id)
            if (
                attempt["state"] != "IN_PROGRESS"
                or self.one(
                    "SELECT ended_at<=datetime('now') FROM practice_sessions WHERE id=?",
                    (attempt_id,),
                )[0]
            ):
                fail("CONFLICT", "Practice attempt is no longer active")
            if not self.one(
                "SELECT 1 FROM practice_session_options "
                "WHERE session_id=? AND question_id=? AND position=?",
                (attempt_id, question_id, selected),
            ):
                fail(
                    "BAD_REQUEST", "Question or option is not in this practice attempt"
                )
            self.db.execute(
                "INSERT INTO practice_answers"
                "(session_id,question_id,selected_option_position) VALUES(?,?,?) "
                "ON CONFLICT(session_id,question_id) DO UPDATE SET "
                "selected_option_position=excluded.selected_option_position,"
                "updated_at=CURRENT_TIMESTAMP",
                (attempt_id, question_id, selected),
            )
        return {"saved": True}

    def finish_practice(self, attempt_id, user_id):
        attempt = self.one(
            "SELECT state,question_count,ended_at,duration_seconds "
            "FROM practice_sessions WHERE id=?",
            (attempt_id,),
        )
        if not attempt or attempt["state"] != "IN_PROGRESS":
            return
        correct = self.one(
            "SELECT COUNT(*) FROM practice_session_questions q "
            "JOIN practice_answers a ON a.session_id=q.session_id "
            "AND a.question_id=q.question_id WHERE q.session_id=? "
            "AND a.selected_option_position=q.correct_option_position",
            (attempt_id,),
        )[0]
        auto = self.one(
            "SELECT ended_at<=datetime('now') FROM practice_sessions WHERE id=?",
            (attempt_id,),
        )[0]
        score = 10.0 * correct / attempt["question_count"]
        self.db.execute(
            "UPDATE practice_sessions SET state=?,submitted_at=datetime('now'),"
            "correct_count=?,score=? WHERE id=?",
            ("AUTO_SUBMITTED" if auto else "SUBMITTED", correct, score, attempt_id),
        )
        self.db.execute(
            "INSERT INTO practice_attempts"
            "(user_id,score,correct_count,total,duration_seconds,configuration_json) "
            "VALUES(?,?,?,?,?,?)",
            (
                user_id,
                score,
                correct,
                attempt["question_count"],
                attempt["duration_seconds"],
                '{"source":"practice_session"}',
            ),
        )
        self.log(user_id, "PRACTICE_SUBMITTED", "practice_session", attempt_id)

    def practice_review(self, attempt_id):
        review = self.rows(
            "SELECT q.position,q.content_snapshot AS content,a.selected_option_position,"
            "q.correct_option_position,selected.label AS selected_label,"
            "selected.content_snapshot AS selected_content,correct.label AS correct_label,"
            "correct.content_snapshot AS correct_content "
            "FROM practice_session_questions q "
            "LEFT JOIN practice_answers a ON a.session_id=q.session_id AND a.question_id=q.question_id "
            "LEFT JOIN practice_session_options selected ON selected.session_id=q.session_id "
            "AND selected.question_id=q.question_id AND selected.position=a.selected_option_position "
            "JOIN practice_session_options correct ON correct.session_id=q.session_id "
            "AND correct.question_id=q.question_id AND correct.position=q.correct_option_position "
            "WHERE q.session_id=? ORDER BY q.position",
            (attempt_id,),
        )
        for item in review:
            selected = item["selected_option_position"]
            item["selected_answer"] = (
                f"{item['selected_label']}. {item['selected_content']}"
                if selected is not None
                else None
            )
            item["correct_answer"] = (
                f"{item['correct_label']}. {item['correct_content']}"
            )
            item["is_correct"] = selected == item["correct_option_position"]
            for key in (
                "selected_label",
                "selected_content",
                "correct_label",
                "correct_content",
            ):
                item.pop(key, None)
        return review

    def submit_practice(self, user, p, token):
        attempt_id = require_int(p, "attempt_id")
        with self.transaction():
            attempt = self.practice_owner(user, attempt_id)
            if attempt["state"] == "IN_PROGRESS":
                self.finish_practice(attempt_id, user["id"])
            attempt = self.practice_owner(user, attempt_id)
            review = self.practice_review(attempt_id)
        return {
            "attempt_id": attempt_id,
            "state": attempt["state"],
            "correct_count": attempt["correct_count"],
            "total": attempt["question_count"],
            "score": round(attempt["score"], 2),
            "username": user["username"],
            "submitted_at": attempt["submitted_at"],
            "review": review,
        }
