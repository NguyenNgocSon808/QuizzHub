"""Python business handlers for rooms."""

from __future__ import annotations

from .common import fail, require_int


class RoomMixin:
    def create_room(self, user, p, token):
        if user["role"] not in ("HOST", "ADMIN"):
            fail("FORBIDDEN", "Only HOST or ADMIN can create rooms")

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

        return {
            "room_id": room_id,
            "status": "WAITING",
            "participant_state": "JOINED",
            "participant_count": count,
        }

    def get_room_lobby(self, user, p, token):
        room_id = require_int(p, "room_id")
        room = self.room(room_id)
        owner = room["owner_id"] == user["id"]

        if not owner and not self.participant(room_id, user["id"]):
            fail("FORBIDDEN", "Room access denied")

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
            "is_owner": owner,
            "participants": participants,
        }
