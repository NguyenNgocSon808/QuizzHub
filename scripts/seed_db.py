"""Add demo questions without replacing the existing database."""
import argparse
import json
import os
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "server"))
from backend.app import Application
from backend.common import hash_password
from backend.database import init_db

DEFAULT_DATABASE = REPOSITORY_ROOT / "server" / "data" / "exam.db"
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "Admin123456"
SEED_PATH = REPOSITORY_ROOT / "server" / "seed" / "questions.json"
REQUIRED_DIFFICULTIES = {"easy", "medium", "hard"}


def load_and_validate_questions() -> list[dict[str, object]]:
    questions = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    if not isinstance(questions, list) or len(questions) < 30:
        raise ValueError("Seed must contain at least 30 questions.")

    difficulties_by_topic: dict[str, set[str]] = defaultdict(set)
    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            raise ValueError(f"Question {index} must be an object.")
        content, topic, difficulty = (question.get(key) for key in ("content", "topic", "difficulty"))
        options = question.get("options")
        correct = question.get("correct_option_index")
        if not all(isinstance(value, str) and value.strip() for value in (content, topic, difficulty)):
            raise ValueError(f"Question {index} needs non-empty content, topic and difficulty.")
        if difficulty not in REQUIRED_DIFFICULTIES:
            raise ValueError(f"Question {index} has unsupported difficulty {difficulty!r}.")
        if not isinstance(options, list) or len(options) != 4 or not all(isinstance(item, str) and item.strip() for item in options):
            raise ValueError(f"Question {index} must have exactly four non-empty options.")
        if not isinstance(correct, int) or correct not in range(4):
            raise ValueError(f"Question {index} has an invalid correct_option_index.")
        difficulties_by_topic[topic].add(difficulty)

    if len(difficulties_by_topic) < 3:
        raise ValueError("Seed must contain at least three topics.")
    incomplete = sorted(topic for topic, values in difficulties_by_topic.items() if values != REQUIRED_DIFFICULTIES)
    if incomplete:
        raise ValueError(f"Every topic must contain easy, medium and hard questions: {', '.join(incomplete)}")
    return questions


def import_questions(database_path, questions):
    with closing(init_db(database_path)) as db:
        app = Application(db)
        for question in questions:
            app.validate_question(question)
            if question.get("is_active", 1) not in (0, 1):
                raise ValueError("Invalid active status")
        inserted = 0
        with app.transaction():
            for question in questions:
                if app.one(
                    "SELECT id FROM questions WHERE content=? AND topic=? AND difficulty=?",
                    (question["content"].strip(), question["topic"].strip(), question["difficulty"]),
                ):
                    continue
                qid = app.insert_question(question)
                if question.get("is_active", 1) == 0:
                    db.execute("UPDATE questions SET is_active=0 WHERE id=?", (qid,))
                inserted += 1
        return inserted


def ensure_admin_account(database_path: Path, username: str, password: str) -> bool:
    clean_username = username.strip()
    if not clean_username or len(password.encode("utf-8")) < 8:
        raise ValueError("Admin username must be non-empty and password must be at least 8 bytes.")
    with closing(init_db(database_path)) as db:
        existing_admin = db.execute(
            "SELECT username FROM users WHERE role='ADMIN' LIMIT 1"
        ).fetchone()
        if existing_admin is not None:
            return False
        existing_user = db.execute(
            "SELECT id FROM users WHERE username=?",
            (clean_username,),
        ).fetchone()
        if existing_user is not None:
            return False
        db.execute(
            "INSERT INTO users(username, password_hash, role, display_name) VALUES(?, ?, 'ADMIN', ?)",
            (clean_username, hash_password(password), "Quản trị viên"),
        )
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("QUIZZHUB_DB_PATH") or DEFAULT_DATABASE))
    parser.add_argument(
        "--admin-username",
        default=os.environ.get("QUIZZHUB_ADMIN_USER") or DEFAULT_ADMIN_USERNAME,
    )
    parser.add_argument(
        "--admin-password",
        default=os.environ.get("QUIZZHUB_ADMIN_PASSWORD") or DEFAULT_ADMIN_PASSWORD,
    )
    parser.add_argument("--skip-admin", action="store_true")
    args = parser.parse_args()
    db_path = args.db.resolve()
    questions = load_and_validate_questions()
    count = import_questions(db_path, questions)
    print(f"Added {count} questions; skipped {len(questions) - count} existing questions.")
    if not args.skip_admin:
        created = ensure_admin_account(db_path, args.admin_username, args.admin_password)
        if created:
            print(f"Created default ADMIN account: {args.admin_username}")
        else:
            print("ADMIN account already exists; skipped.")


if __name__ == "__main__":
    main()
