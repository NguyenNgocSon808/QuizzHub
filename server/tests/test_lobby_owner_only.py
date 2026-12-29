import hashlib

from server.backend.app import Application
from server.backend.database import init_db


def test_only_room_owner_can_read_lobby(tmp_path):
    db = init_db(tmp_path / "lobby.db")
    try:
        users = [(1, "owner", "HOST"), (2, "student", "STUDENT"),
                 (3, "outsider", "STUDENT"), (4, "admin", "ADMIN")]
        for user_id, name, role in users:
            db.execute("INSERT INTO users(id,username,password_hash,role) VALUES(?,?,?,?)",
                       (user_id, name, "unused", role))
            token_hash = hashlib.sha256(name.encode()).hexdigest()
            db.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,datetime('now','+1 day'))",
                       (token_hash, user_id))
        db.execute("INSERT INTO exam_rooms(id,owner_id,name,duration_seconds) VALUES(1,1,'Room',300)")
        db.execute("INSERT INTO room_participants(room_id,user_id) VALUES(1,2)")
        app = Application(db)

        def request(kind, token):
            return app.handle_request({"type": kind, "request_id": "test", "token": token,
                                       "payload": {"room_id": 1}}, "127.0.0.1")

        for status in ("WAITING", "RUNNING", "ENDED"):
            db.execute("UPDATE exam_rooms SET status=? WHERE id=1", (status,))
            owner = request("GET_ROOM_LOBBY", "owner")
            assert owner["type"] == "OK"
            assert [p["user_id"] for p in owner["data"]["participants"]] == [2]
            for token in ("student", "outsider", "admin"):
                result = request("GET_ROOM_LOBBY", token)
                assert result["type"] == "ERROR"
                assert result["error"]["code"] == "FORBIDDEN"
        rooms = app.handle_request({"type": "LIST_ROOMS", "request_id": "list", "token": "student",
                                    "payload": {}}, "127.0.0.1")
        assert rooms["data"]["rooms"][0]["id"] == 1
    finally:
        db.close()
