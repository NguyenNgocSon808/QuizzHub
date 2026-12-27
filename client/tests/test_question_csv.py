from __future__ import annotations

import csv
from pathlib import Path

import pytest

from client.app.ui.question_bank import QuestionBankPage


def test_csv_question_rows_accepts_letter_or_numeric_correct_answer_and_reports_line(tmp_path: Path) -> None:
    valid_path = tmp_path / "questions.csv"
    valid_path.write_text(
        "content,topic,difficulty,option_a,option_b,option_c,option_d,correct_option_index,explanation\n"
        "TCP uses which transport?,TCP Socket,easy,UDP,TCP,ICMP,ARP,B,Connection oriented\n"
        "Which port is HTTPS?,HTTP/HTTPS,medium,20,21,443,53,2,Well-known port\n",
        encoding="utf-8",
    )

    rows = QuestionBankPage._csv_question_rows(str(valid_path))

    assert [row["correct_option_index"] for row in rows] == [1, 2]
    assert rows[0]["options"] == ["UDP", "TCP", "ICMP", "ARP"]

    invalid_path = tmp_path / "invalid.csv"
    invalid_path.write_text(
        "content,topic,difficulty,option_a,option_b,option_c,option_d,correct_option_index\n"
        "Broken,TCP Socket,unknown,A,B,C,D,0\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Dòng 2"):
        QuestionBankPage._csv_question_rows(str(invalid_path))


def test_csv_active_state(tmp_path: Path):
    file = tmp_path / "questions.csv"
    file.write_text("content,topic,difficulty,option_a,option_b,option_c,option_d,correct_option_index,is_active\n"
                    "Question,TCP,easy,A,B,C,D,0,0\n", encoding="utf-8-sig")
    assert QuestionBankPage._csv_question_rows(str(file))[0]["is_active"] == 0


@pytest.mark.parametrize("delimiter,hint", [(";", True), (";", False), (",", True)])
def test_excel_csv_separators_preserve_question_data(tmp_path, delimiter, hint):
    path = tmp_path / "excel.csv"
    content = 'Câu hỏi có dấu phẩy, chấm phẩy; và dấu "ngoặc"\nDòng tiếp theo'
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        if hint:
            stream.write(f"sep={delimiter}\r\n")
        writer = csv.writer(stream, delimiter=delimiter)
        writer.writerow(["content", "topic", "difficulty", "option_a", "option_b", "option_c", "option_d",
                         "correct_option_index", "explanation", "is_active"])
        writer.writerow([content, "Mạng máy tính", "easy", "A, B", "C; D", "C", "D", "B", "Giải thích", 0])

    question = QuestionBankPage._csv_question_rows(str(path))[0]
    assert question["content"] == content
    assert question["options"] == ["A, B", "C; D", "C", "D"]
    assert question["correct_option_index"] == 1
    assert question["is_active"] == 0
