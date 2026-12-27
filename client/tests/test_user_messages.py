"""User-facing errors explain the problem without leaking protocol diagnostics."""
import pytest

from client.app.user_messages import api_error_message, transport_error_message


@pytest.mark.parametrize("code,message,request_type,expected", [
    ("UNAUTHORIZED", "Invalid username or password", "LOGIN", "Tên đăng nhập hoặc mật khẩu chưa đúng"),
    ("CONFLICT", "Username already exists", "REGISTER", "Vui lòng chọn tên khác"),
    ("UNAUTHORIZED", "Too many failed login attempts. Try again later", "LOGIN", "Vui lòng chờ"),
    ("UNAUTHORIZED", "Session is invalid or expired", "LIST_ROOMS", "đăng nhập lại"),
    ("BAD_REQUEST", "Question 3: Exactly four non-empty options are required", "IMPORT_QUESTIONS", "Câu hỏi thứ 3: Câu hỏi cần có đủ bốn đáp án"),
    ("INTERNAL_ERROR", "database private/path failed", "LOGIN", "Hệ thống đang gặp sự cố"),
])
def test_actionable_vietnamese_error(code, message, request_type, expected):
    result = api_error_message(code, message, request_type)
    assert expected in result
    assert code not in result
    assert message not in result


def test_insufficient_questions_preserves_topic_and_counts():
    result = api_error_message(
        "CONFLICT", "Not enough active questions for topic TCP Socket, difficulty easy: need 10, available 8"
    )
    assert "TCP Socket" in result
    assert "mức Dễ" in result
    assert "8 câu" in result and "10 câu" in result
    assert "giảm số câu" in result
    practice = api_error_message("CONFLICT", "Not enough active questions: need 15, available 0")
    assert "0 câu" in practice and "15 câu" in practice


@pytest.mark.parametrize("diagnostic,expected", [
    ("Cannot reach 127.0.0.1:5050", "địa chỉ máy chủ"),
    ("Server response timed out", "phản hồi chậm"),
    ("C transport send failed (code -3)", "kiểm tra mạng"),
    ("No active session", "đăng nhập"),
])
def test_connection_errors_offer_recovery(diagnostic, expected):
    assert expected in transport_error_message(diagnostic)
