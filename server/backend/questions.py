"""Python business handlers for questions."""
from __future__ import annotations
from .common import ApiError, fail, page, require_int

class QuestionMixin:

    def validate_question(self, p):
        if not isinstance(p, dict):
            fail("BAD_REQUEST", "question must be an object")
        for key, maximum in (("content", 1200), ("topic", 64)):
            value = p.get(key)
            if not isinstance(value, str) or not value.strip() or len(value.encode()) > maximum:
                fail("BAD_REQUEST", f"Invalid {key}")
        if p.get("difficulty") not in ("easy", "medium", "hard"):
            fail("BAD_REQUEST", "Invalid difficulty")
        opts = p.get("options")
        if not isinstance(opts, list) or len(opts) != 4 or any(not isinstance(x, str) or not x.strip() or len(x.encode()) > 400 for x in opts):
            fail("BAD_REQUEST", "Exactly four non-empty options are required")
        require_int(p, "correct_option_index", 0, 3)
        explanation = p.get("explanation", "")
        if not isinstance(explanation, str) or len(explanation.encode()) > 1200:
            fail("BAD_REQUEST", "Invalid explanation")

    def insert_question(self, p):
        cursor = self.db.execute("INSERT INTO questions(content,topic,difficulty,explanation) VALUES(?,?,?,?)", (p["content"].strip(), p["topic"].strip(), p["difficulty"], p.get("explanation", "").strip()))
        qid = cursor.lastrowid
        ids = []
        for i, content in enumerate(p["options"]):
            option = self.db.execute("INSERT INTO question_options(question_id,label,content,position) VALUES(?,?,?,?)", (qid, "ABCD"[i], content.strip(), i + 1))
            ids.append(option.lastrowid)
        self.db.execute("UPDATE questions SET correct_option_id=? WHERE id=?", (ids[p["correct_option_index"]], qid))
        return qid

    def question_object(self, q):
        item = dict(q)
        item["options"] = self.rows("SELECT id,label,content,position FROM question_options WHERE question_id=? ORDER BY position", (q["id"],))
        item["correct_option_index"] = next((i for i, o in enumerate(item["options"]) if o["id"] == q["correct_option_id"]), -1)
        return item

    def list_questions(self, user, p, token):
        self.admin(user)
        limit, offset = page(p, 20)
        where, args = [], []
        for key in ("topic", "difficulty"):
            if p.get(key):
                if not isinstance(p[key], str):
                    fail("BAD_REQUEST", f"Invalid {key}")
                where.append(f"{key}=?")
                args.append(p[key])
        if p.get("query"):
            if not isinstance(p["query"], str):
                fail("BAD_REQUEST", "Invalid query")
            where.append("content LIKE ?")
            args.append("%" + p["query"] + "%")
        if p.get("include_inactive", 1) in (0, False):
            where.append("is_active=1")
        clause = " WHERE " + " AND ".join(where) if where else ""
        found = self.rows("SELECT id,content,topic,difficulty,correct_option_id,is_active,explanation FROM questions" + clause + " ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit + 1, offset))
        return {"questions": [self.question_object(q) for q in found[:limit]], "limit": limit, "offset": offset, "has_more": len(found) > limit}

    def create_question(self, user, p, token):
        self.admin(user)
        self.validate_question(p)
        with self.transaction():
            qid = self.insert_question(p)
            self.log(user["id"], "QUESTION_CREATED", "question", qid)
        return {"question_id": qid, "created": True}

    def update_question(self, user, p, token):
        self.admin(user)
        qid = require_int(p, "id")
        if not self.one("SELECT 1 FROM questions WHERE id=?", (qid,)):
            fail("NOT_FOUND", "Question not found")
        question = p.get("question")
        active = p.get("is_active")
        if question is None and active is None:
            fail("BAD_REQUEST", "No question change supplied")
        if active is not None and (type(active) is not int or active not in (0, 1)):
            fail("BAD_REQUEST", "is_active must be 0 or 1")
        if question is not None:
            self.validate_question(question)
        with self.transaction():
            if question is not None:
                self.db.execute("UPDATE questions SET content=?,topic=?,difficulty=?,explanation=? WHERE id=?", (question["content"].strip(), question["topic"].strip(), question["difficulty"], question.get("explanation", "").strip(), qid))
                ids = []
                for i, content in enumerate(question["options"]):
                    clean_content = content.strip()
                    row = self.one("SELECT id FROM question_options WHERE question_id=? AND position=?", (qid, i + 1))
                    if row:
                        self.db.execute("UPDATE question_options SET content=? WHERE id=?", (clean_content, row[0]))
                        ids.append(row[0])
                    else:
                        ids.append(self.db.execute("INSERT INTO question_options(question_id,label,content,position) VALUES(?,?,?,?)", (qid, "ABCD"[i], clean_content, i + 1)).lastrowid)
                self.db.execute("UPDATE questions SET correct_option_id=? WHERE id=?", (ids[question["correct_option_index"]], qid))
            if active is not None:
                self.db.execute("UPDATE questions SET is_active=? WHERE id=?", (active, qid))
            self.log(user["id"], "QUESTION_UPDATED", "question", qid)
        return {"question_id": qid, "updated": True}

    def import_questions(self, user, p, token):
        self.admin(user)
        items = p.get("questions")
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            fail("BAD_REQUEST", "questions must be a non-empty array of at most 100 questions")
        for index, item in enumerate(items, start=1):
            try:
                self.validate_question(item)
                active = item.get("is_active", 1)
                if type(active) is not int or active not in (0, 1):
                    fail("BAD_REQUEST", "is_active must be 0 or 1")
            except ApiError as error:
                fail(error.code, f"Question {index}: {error}")
        with self.transaction():
            for item in items:
                qid = self.insert_question(item)
                if item.get("is_active", 1) == 0:
                    self.db.execute("UPDATE questions SET is_active=0 WHERE id=?", (qid,))
            self.log(user["id"], "QUESTIONS_IMPORTED", "question", "batch", {"count": len(items)})
        return {"imported": len(items)}
