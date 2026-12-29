"""Python business handlers for rooms."""

from __future__ import annotations

from .common import fail, page, require_int


class RoomMixin:
    def create_room(self, user, p, token):
        self.require_roles(user, ("HOST", "ADMIN"), "Only HOST or ADMIN can create rooms")

        name = p.get("name")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name.strip().encode()) > 100
        ):
            fail("BAD_REQUEST", "Invalid room name")

        name = name.strip()
        duration = require_int(p, "duration_seconds", 60, 7200)
        rules = p.get("rules")

        if not isinstance(rules, list) or not 1 <= len(rules) <= 16:
            fail("BAD_REQUEST", "rules must contain 1 to 16 items")

        normalized_rules = []
        seen = set()

        for rule in rules:
            if (
                not isinstance(rule, dict)
                or not isinstance(rule.get("topic"), str)
                or not rule["topic"].strip()
                or rule.get("difficulty") not in ("easy", "medium", "hard")
            ):
                fail("BAD_REQUEST", "Invalid room rule")

            topic = rule["topic"].strip()
            quantity = require_int(rule, "quantity", 1, 50)
            key = (topic, rule["difficulty"])

            if key in seen:
                fail("BAD_REQUEST", "Duplicate room rule")

            seen.add(key)
            normalized_rules.append(
                {
                    "topic": topic,
                    "difficulty": rule["difficulty"],
                    "quantity": quantity,
                }
            )

        with self.transaction():
            for rule in normalized_rules:
                key = (rule["topic"], rule["difficulty"])
                count = self.one(
                    "SELECT COUNT(*) FROM questions "
                    "WHERE is_active=1 AND topic=? AND difficulty=?",
                    key,
                )[0]

                if count < rule["quantity"]:
                    fail(
                        "CONFLICT",
                        f"Not enough active questions for topic {key[0]}, "
                        f"difficulty {key[1]}: need {rule['quantity']}, "
                        f"available {count}",
                    )

            room_id = self.db.execute(
                "INSERT INTO exam_rooms(owner_id,name,duration_seconds) VALUES(?,?,?)",
                (user["id"], name, duration),
            ).lastrowid

            for rule in normalized_rules:
                self.db.execute(
                    "INSERT INTO room_question_rules"
                    "(room_id,topic,difficulty,quantity) VALUES(?,?,?,?)",
                    (
                        room_id,
                        rule["topic"],
                        rule["difficulty"],
                        rule["quantity"],
                    ),
                )
            self.log(user["id"], "ROOM_CREATED", "exam_room", room_id)

        return {
            "room_id": room_id,
            "name": name,
            "status": "WAITING",
            "duration_seconds": duration,
        }

    def list_rooms(self, user, p, token):
        rooms = self.rows(
            "SELECT r.id,r.name,r.owner_id,u.username AS owner_name,"
            "r.status,r.duration_seconds,r.started_at,r.ended_at,"
            "(SELECT COUNT(*) FROM room_participants "
            "WHERE room_id=r.id) AS participant_count,"
            "(SELECT state FROM room_participants "
            "WHERE room_id=r.id AND user_id=?) AS participant_state "
            "FROM exam_rooms r JOIN users u ON u.id=r.owner_id "
            "ORDER BY r.id DESC",
            (user["id"],),
        )
        return {"rooms": rooms}

    def join_room(self, user, p, token):
        room_id = require_int(p, "room_id")

        with self.transaction():
            room = self.room(room_id)

            if room["status"] != "WAITING":
                fail("CONFLICT", "Room is not waiting")

            if room["owner_id"] == user["id"]:
                fail("FORBIDDEN", "Room owners cannot join their own room")

            if self.participant(room_id, user["id"]):
                fail("CONFLICT", "Already joined this room")

            self.db.execute(
                "INSERT INTO room_participants(room_id,user_id) VALUES(?,?)",
                (room_id, user["id"]),
            )

            count = self.one(
                "SELECT COUNT(*) FROM room_participants WHERE room_id=?",
                (room_id,),
            )[0]
            self.queue_room_event("EVENT_PARTICIPANT_JOINED", room_id, {"user_id": user["id"], "participant_count": count})
            self.log(user["id"], "ROOM_JOINED", "exam_room", room_id)

        return {
            "room_id": room_id,
            "status": "WAITING",
            "participant_state": "JOINED",
            "participant_count": count,
        }

    def get_room_lobby(self, user, p, token):
        room_id = require_int(p, "room_id")
        room = self.room(room_id)
        self.require_room_owner(room, user)

        participants = self.rows(
            "SELECT p.user_id,"
            "COALESCE(NULLIF(u.display_name,''),u.username) AS display_name,"
            "p.state "
            "FROM room_participants p "
            "JOIN users u ON u.id=p.user_id "
            "WHERE p.room_id=? ORDER BY u.username",
            (room_id,),
        )

        return {
            "room": {
                key: room[key]
                for key in (
                    "id",
                    "name",
                    "owner_id",
                    "status",
                    "duration_seconds",
                    "started_at",
                    "ended_at",
                )
            },
            "is_owner": True,
            "participants": participants,
        }

    def start_room(self, user, p, token):
        room_id = require_int(p, "room_id")
        with self.transaction():
            room = self.room(room_id)
            self.require_room_owner(room, user)
            if room["status"] != "WAITING":
                fail("CONFLICT", "Room has already started")
            selected = []
            for rule in self.rows(
                "SELECT topic,difficulty,quantity FROM room_question_rules WHERE room_id=?",
                (room_id,),
            ):
                choices = self.rows(
                    "SELECT q.id,q.content,q.correct_option_id,q.topic,q.difficulty FROM questions q WHERE q.is_active=1 AND q.topic=? AND q.difficulty=? ORDER BY RANDOM() LIMIT ?",
                    (rule["topic"], rule["difficulty"], rule["quantity"]),
                )
                if len(choices) != rule["quantity"]:
                    fail("CONFLICT", "Not enough active questions to start room")
                for q in choices:
                    options = self.rows(
                        "SELECT id,position,label,content FROM question_options WHERE question_id=? ORDER BY position",
                        (q["id"],),
                    )
                    if len(options) != 4:
                        fail("CONFLICT", "Question has incomplete options")
                    selected.append((q, options))
            for position, (q, options) in enumerate(selected, 1):
                self.db.execute(
                    "INSERT INTO room_questions(room_id,question_id,position,content_snapshot,correct_option_snapshot,topic_snapshot,difficulty_snapshot) VALUES(?,?,?,?,?,?,?)",
                    (
                        room_id,
                        q["id"],
                        position,
                        q["content"],
                        q["correct_option_id"],
                        q["topic"],
                        q["difficulty"],
                    ),
                )
                for option in options:
                    self.db.execute(
                        "INSERT INTO room_question_options(room_id,question_id,option_id_snapshot,position,label,content_snapshot) VALUES(?,?,?,?,?,?)",
                        (
                            room_id,
                            q["id"],
                            option["id"],
                            option["position"],
                            option["label"],
                            option["content"],
                        ),
                    )
            self.db.execute(
                "UPDATE exam_rooms SET status='RUNNING',started_at=datetime('now'),ended_at=datetime('now', '+' || ? || ' seconds') WHERE id=?",
                (room["duration_seconds"], room_id),
            )
            count = self.db.execute(
                "UPDATE room_participants SET state='IN_PROGRESS' WHERE room_id=? AND state='JOINED'",
                (room_id,),
            ).rowcount
            ended_at = self.one("SELECT ended_at FROM exam_rooms WHERE id=?", (room_id,))[0]
            self.queue_room_event("EVENT_ROOM_STARTED", room_id, {"ended_at": ended_at})
            self.log(user["id"], "ROOM_STARTED", "exam_room", room_id)

        return {
            "room_id": room_id,
            "status": "RUNNING",
            "question_count": len(selected),
            "participants_started": count,
        }

    def exam_questions(self, room_id, user_id):
        questions = self.rows(
            "SELECT q.question_id AS id,q.position,q.content_snapshot AS content,a.selected_option_id FROM room_questions q LEFT JOIN attempt_answers a ON a.room_id=q.room_id AND a.question_id=q.question_id AND a.user_id=? WHERE q.room_id=? ORDER BY q.position",
            (user_id, room_id),
        )
        for q in questions:
            q["options"] = self.rows(
                "SELECT option_id_snapshot AS id,position,label,content_snapshot AS content FROM room_question_options WHERE room_id=? AND question_id=? ORDER BY position",
                (room_id, q["id"]),
            )
            if not q["options"]:
                q["options"] = self.rows(
                    "SELECT id,position,label,content FROM question_options WHERE question_id=? ORDER BY position",
                    (q["id"],),
                )
        return questions

    def get_exam(self, user, p, token):
        room_id = require_int(p, "room_id")
        room = self.room(room_id)
        self.require_room_participant(room_id, user)
        if room["status"] != "RUNNING":
            fail("CONFLICT", "Room is not running")
        remaining = max(
            0,
            self.one(
                "SELECT CAST(strftime('%s',ended_at)-strftime('%s','now') AS INTEGER) FROM exam_rooms WHERE id=?",
                (room_id,),
            )[0],
        )
        return {
            "room_id": room_id,
            "status": "RUNNING",
            "ended_at": room["ended_at"],
            "remaining_seconds": remaining,
            "questions": self.exam_questions(room_id, user["id"]),
        }

    def get_my_active_exam(self, user, p, token):
        del p, token
        row = self.one(
            "SELECT r.* FROM exam_rooms r "
            "JOIN room_participants p ON p.room_id=r.id "
            "WHERE p.user_id=? AND p.state='IN_PROGRESS' "
            "AND r.status='RUNNING' AND r.ended_at>datetime('now') "
            "ORDER BY r.id DESC LIMIT 1",
            (user["id"],),
        )
        if row is None:
            return {"active_exam": None}
        room = dict(row)
        remaining = max(
            0,
            self.one(
                "SELECT CAST(strftime('%s',ended_at)-strftime('%s','now') AS INTEGER) "
                "FROM exam_rooms WHERE id=?",
                (room["id"],),
            )[0],
        )
        questions = self.exam_questions(room["id"], user["id"])
        for q in questions:
            q["question_id"] = q.pop("id")
            q.pop("selected_option_id", None)
        answers = self.rows(
            "SELECT question_id,selected_option_id FROM attempt_answers "
            "WHERE room_id=? AND user_id=?",
            (room["id"], user["id"]),
        )
        return {
            "active_exam": {
                "room_id": room["id"],
                "room_name": room["name"],
                "started_at": room["started_at"],
                "ended_at": room["ended_at"],
                "duration_seconds": room["duration_seconds"],
                "remaining_seconds": remaining,
                "state": "IN_PROGRESS",
                "questions": questions,
                "saved_answers": answers,
            }
        }

    def save_answer(self, user, p, token):
        room_id, question_id, option_id = (
            require_int(p, key) for key in ("room_id", "question_id", "option_id")
        )

        with self.transaction():
            room = self.room(room_id)
            participant = self.require_room_participant(room_id, user)

            expired = self.one(
                "SELECT ended_at <= datetime('now') FROM exam_rooms WHERE id=?",
                (room_id,),
            )[0]

            if (
                room["status"] != "RUNNING"
                or expired
                or participant["state"] != "IN_PROGRESS"
            ):
                fail("CONFLICT", "Exam is no longer active")

            option_exists = self.one(
                "SELECT 1 FROM room_question_options "
                "WHERE room_id=? AND question_id=? AND option_id_snapshot=?",
                (room_id, question_id, option_id),
            )

            if not option_exists:
                fail("BAD_REQUEST", "Question or option is not in this exam")

            self.db.execute(
                "INSERT INTO attempt_answers"
                "(room_id,user_id,question_id,selected_option_id) "
                "VALUES(?,?,?,?) "
                "ON CONFLICT(room_id,user_id,question_id) DO UPDATE SET "
                "selected_option_id=excluded.selected_option_id,"
                "updated_at=CURRENT_TIMESTAMP",
                (room_id, user["id"], question_id, option_id),
            )
            self.log(user["id"], "ANSWER_SAVED", "exam_room", room_id)

        return {"saved": True}

    def finish_exam(self, room_id, user_id, auto=False):
        participant = self.participant(room_id, user_id)
        if not participant or participant["state"] in ("SUBMITTED", "AUTO_SUBMITTED"):
            return
        total = self.one(
            "SELECT COUNT(*) FROM room_questions WHERE room_id=?", (room_id,)
        )[0]
        correct = self.one(
            "SELECT COUNT(*) FROM room_questions q JOIN attempt_answers a ON a.room_id=q.room_id AND a.question_id=q.question_id AND a.user_id=? WHERE q.room_id=? AND a.selected_option_id=q.correct_option_snapshot",
            (user_id, room_id),
        )[0]
        score = 10.0 * correct / total if total else 0.0
        self.db.execute(
            "UPDATE room_participants SET state=?,submitted_at=datetime('now'),score=?,correct_count=? WHERE room_id=? AND user_id=?",
            (
                "AUTO_SUBMITTED" if auto else "SUBMITTED",
                score,
                correct,
                room_id,
                user_id,
            ),
        )

        if auto:
            self.queue_room_event("EVENT_EXAM_AUTO_SUBMITTED", room_id, recipients=[user_id])
        self.log(user_id, "EXAM_AUTO_SUBMITTED" if auto else "EXAM_SUBMITTED", "exam_room", room_id)

    def submit_exam(self, user, p, token):
        room_id = require_int(p, "room_id")
        with self.transaction():
            room = self.room(room_id)
            participant = self.require_room_participant(room_id, user)
            if participant["state"] not in ("SUBMITTED", "AUTO_SUBMITTED"):
                if room["status"] not in ("RUNNING", "ENDED"):
                    fail("CONFLICT", "Exam has not started")
                expired = (
                    room["status"] == "ENDED"
                    or self.one(
                        "SELECT ended_at<=datetime('now') FROM exam_rooms WHERE id=?",
                        (room_id,),
                    )[0]
                )
                self.finish_exam(room_id, user["id"], bool(expired))
            participant = self.participant(room_id, user["id"])
            total = self.one(
                "SELECT COUNT(*) FROM room_questions WHERE room_id=?", (room_id,)
            )[0]
        return {
            "room_id": room_id,
            "state": participant["state"],
            "correct_count": participant["correct_count"],
            "total": total,
            "score": round(participant["score"], 2),
        }

    def finish_room(self, room_id, actor=None):
        room = self.room(room_id)
        if room["status"] != "RUNNING":
            fail("CONFLICT", "Room is not running")
        for part in self.rows(
            "SELECT user_id FROM room_participants WHERE room_id=? AND state IN ('JOINED','IN_PROGRESS')",
            (room_id,),
        ):
            self.finish_exam(room_id, part["user_id"], True)
        self.db.execute(
            "UPDATE exam_rooms SET status='ENDED', ended_at=CASE WHEN ended_at IS NULL OR ended_at>datetime('now') THEN datetime('now') ELSE ended_at END WHERE id=?",
            (room_id,),
        )

        self.queue_room_event("EVENT_ROOM_ENDED", room_id)
        self.log(actor, "ROOM_ENDED", "exam_room", room_id)

    def end_room(self, user, p, token):
        room_id = require_int(p, "room_id")
        with self.transaction():
            room = self.room(room_id)
            self.require_room_owner(room, user)
            self.finish_room(room_id, user["id"])
        return {"room_id": room_id, "status": "ENDED"}

    def get_room_results(self, user, p, token):
        room_id = require_int(p, "room_id")
        room = self.room(room_id)
        owner = self.require_room_member(room, user)
        if room["status"] != "ENDED":
            fail("CONFLICT", "Results are available only after the room has ended")

        participant = self.participant(room_id, user["id"])
        total = self.one(
            "SELECT COUNT(*) FROM room_questions WHERE room_id=?", (room_id,)
        )[0]
        results = self.rows(
            "SELECT p.user_id,u.username,p.state,p.submitted_at,p.correct_count,p.score "
            "FROM room_participants p JOIN users u ON u.id=p.user_id WHERE p.room_id=? "
            + ("" if owner else "AND p.user_id=? ")
            + "ORDER BY p.score DESC,p.submitted_at ASC,p.user_id",
            (room_id,) if owner else (room_id, user["id"]),
        )
        for result in results:
            result["total"] = total
            result["score"] = round(result["score"] or 0, 2)

        data = {
            "room": {"id": room_id, "name": room["name"], "status": "ENDED", "question_count": total},
            "scope": "owner" if owner else "participant",
            "results": results,
            "results_truncated": False,
            "review_truncated": False,
        }
        if participant:
            review = self.rows(
                "SELECT q.question_id,q.position,q.content_snapshot AS content,"
                "q.correct_option_snapshot AS correct_option_id,a.selected_option_id "
                "FROM room_questions q LEFT JOIN attempt_answers a "
                "ON a.room_id=q.room_id AND a.question_id=q.question_id AND a.user_id=? "
                "WHERE q.room_id=? ORDER BY q.position",
                (user["id"], room_id),
            )
            for question in review:
                question["is_correct"] = (
                    question["selected_option_id"] is not None
                    and question["selected_option_id"] == question["correct_option_id"]
                )
                question["options"] = self.rows(
                    "SELECT option_id_snapshot AS id,position,label,content_snapshot AS content "
                    "FROM room_question_options WHERE room_id=? AND question_id=? ORDER BY position",
                    (room_id, question["question_id"]),
                )
                if not question["options"]:
                    question["options"] = self.rows(
                        "SELECT id,position,label,content FROM question_options WHERE question_id=? ORDER BY position",
                        (question["question_id"],),
                    )
            data["review"] = review
        return data

    def get_leaderboard(self, user, p, token):
        room_id = require_int(p, "room_id")
        limit, offset = page(p)
        room = self.room(room_id)
        if room["status"] != "ENDED":
            fail("CONFLICT", "Leaderboard is available only after the room has ended")
        total = self.one("SELECT COUNT(*) FROM room_questions WHERE room_id=?", (room_id,))[0]
        entries = self.rows("SELECT p.user_id,u.username,p.state,p.score,p.correct_count,p.submitted_at FROM room_participants p JOIN users u ON u.id=p.user_id WHERE p.room_id=? AND p.state IN ('SUBMITTED','AUTO_SUBMITTED') ORDER BY p.score DESC,p.submitted_at ASC,p.user_id ASC LIMIT ? OFFSET ?", (room_id, limit + 1, offset))
        for rank, entry in enumerate(entries[:limit], offset + 1):
            entry["rank"] = rank
            entry["total"] = total
            entry["score"] = round(entry["score"], 2)
        return {"room_id": room_id, "room_name": room["name"], "entries": entries[:limit], "limit": limit, "offset": offset, "has_more": len(entries) > limit}
