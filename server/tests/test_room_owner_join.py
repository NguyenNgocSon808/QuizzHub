import hashlib

from server.backend.app import Application
from server.backend.database import init_db


def test_owner_cannot_join_own_room_but_other_users_can(tmp_path):
    db = init_db(tmp_path / "rooms.db")
    try:
        for user_id, name, role in ((1, "owner", "HOST"), (2, "student", "STUDENT"),
                                    (3, "other_host", "HOST")):
            db.execute("INSERT INTO users(id,username,password_hash,role) VALUES(?,?,?,?)",
                       (user_id, name, "unused", role))
            digest = hashlib.sha256(name.encode()).hexdigest()
            db.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,datetime('now','+1 day'))",
                       (digest, user_id))
        db.execute("INSERT INTO exam_rooms(id,owner_id,name,duration_seconds) VALUES(1,1,'Room',300)")
        events = []
        app = Application(db, events.append)
        app.log = lambda *args, **kwargs: None

        def join(token):
            return app.handle_request({"type": "JOIN_ROOM", "request_id": "test", "token": token,
                                       "payload": {"room_id": 1}}, "127.0.0.1")

        denied = join("owner")
        assert denied["type"] == "ERROR"
        assert denied["error"]["code"] == "FORBIDDEN"
        assert db.execute("SELECT COUNT(*) FROM room_participants").fetchone()[0] == 0
        assert events == []

        assert join("student")["type"] == "OK"
        assert join("other_host")["type"] == "OK"
        assert db.execute("SELECT COUNT(*) FROM room_participants").fetchone()[0] == 2
        assert join("student")["error"]["code"] == "CONFLICT"
    finally:
        db.close()
