import sqlite3
import unittest

from backend.app import Application


class RoomEventTransactionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE exam_rooms(id INTEGER PRIMARY KEY, owner_id INTEGER, status TEXT);
            CREATE TABLE room_participants(room_id INTEGER, user_id INTEGER, state TEXT DEFAULT 'JOINED');
            INSERT INTO exam_rooms VALUES(1, 10, 'WAITING');
        """)
        self.events = []
        self.app = Application(self.db, self.events.append)
        self.app.log = lambda *args, **kwargs: None

    def tearDown(self):
        self.db.close()

    def test_join_event_goes_to_owner_and_participant_after_commit(self):
        self.app.join_room({"id": 20}, {"room_id": 1}, None)
        self.assertEqual(self.events, [{"recipients": [10, 20], "event": {
            "type": "EVENT_PARTICIPANT_JOINED",
            "data": {"room_id": 1, "user_id": 20, "participant_count": 1},
        }}])

    def test_rollback_does_not_emit(self):
        with self.assertRaises(RuntimeError):
            with self.app.transaction():
                self.app.queue_room_event("EVENT_ROOM_ENDED", 1)
                raise RuntimeError("rollback")
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
