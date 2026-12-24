"""Read Turso question data into the existing SQLite database."""
import argparse
import os
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
import requests
from seed_db import DEFAULT_DATABASE, REPOSITORY_ROOT, import_questions


def fetch_questions():
    load_dotenv(REPOSITORY_ROOT / ".env")
    url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not url or not token:
        raise ValueError("Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in .env")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    if not url.startswith("https://"):
        raise ValueError("Turso URL must use libsql:// or https://")
    sql = """SELECT q.*, o.id AS option_id, o.content AS option_content,
                    o.position AS option_position
             FROM questions q LEFT JOIN question_options o ON o.question_id=q.id
             ORDER BY q.id, o.position"""
    try:
        response = requests.post(
            url.rstrip("/") + "/v2/pipeline",
            headers={"Authorization": f"Bearer {token}"},
            json={"requests": [{"type": "execute", "stmt": {"sql": sql}}, {"type": "close"}]},
            timeout=60, allow_redirects=False,
        )
        response.raise_for_status()
        result = response.json()["results"][0]
        if result["type"] != "ok":
            raise ValueError("Turso query failed")
        data = result["response"]["result"]
        columns = [column["name"] for column in data["cols"]]
        rows = [dict(zip(columns, (value.get("value") for value in row))) for row in data["rows"]]
    except (requests.RequestException, KeyError, IndexError, TypeError):
        raise ValueError("Unable to read Turso questions") from None
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["id"]].append(row)
    questions = []
    for group in grouped.values():
        first = group[0]
        if [int(row["option_position"] or 0) for row in group] != [1, 2, 3, 4]:
            raise ValueError("Cloud question has invalid options")
        correct = [i for i, row in enumerate(group) if row["option_id"] == first["correct_option_id"]]
        if len(correct) != 1:
            raise ValueError("Cloud question has invalid correct answer")
        questions.append({
            "content": first["content"], "topic": first["topic"],
            "difficulty": first["difficulty"], "explanation": first.get("explanation") or "",
            "options": [row["option_content"] for row in group],
            "correct_option_index": correct[0], "is_active": int(first["is_active"]),
        })
    return questions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    questions = fetch_questions()
    db = args.db or Path(os.environ.get("QUIZZHUB_DB_PATH") or DEFAULT_DATABASE)
    count = import_questions(db.resolve(), questions)
    print(f"Added {count} cloud questions; skipped {len(questions) - count} existing questions.")


if __name__ == "__main__":
    main()
