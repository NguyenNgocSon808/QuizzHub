"""Vietnamese presentation text; protocol codes and stored values stay unchanged."""
from __future__ import annotations

import re


VALUE_LABELS = {
    "ADMIN": "Quản trị viên", "HOST": "Chủ phòng", "STUDENT": "Thí sinh",
    "easy": "Dễ", "medium": "Trung bình", "hard": "Khó",
    "WAITING": "Chờ bắt đầu", "RUNNING": "Đang diễn ra", "ENDED": "Đã kết thúc",
    "JOINED": "Đã tham gia", "IN_PROGRESS": "Đang làm bài", "LEFT": "Đã rời phòng",
    "SUBMITTED": "Đã nộp bài", "AUTO_SUBMITTED": "Đã tự động nộp", "COMPLETED": "Đã hoàn thành",
    "EXAM": "Thi theo phòng", "PRACTICE": "Luyện tập",
}


def value_label(value: object) -> str:
    text = str(value or "")
    return VALUE_LABELS.get(text, text or "—")


_MESSAGES = {
    "Username must be 3-32 characters (letters, digits, _, -, .)":
        "Tên đăng nhập cần có 3–32 ký tự, chỉ gồm chữ không dấu, chữ số hoặc các dấu _, -, .",
    "Password must be at least 8 characters": "Mật khẩu cần có ít nhất 8 ký tự.",
    "Invalid role": "Vui lòng chọn một vai trò tài khoản hợp lệ.",
    "Username already exists": "Tên đăng nhập này đã được sử dụng. Vui lòng chọn tên khác.",
    "username and password are required": "Vui lòng nhập tên đăng nhập và mật khẩu.",
    "Too many failed login attempts. Try again later":
        "Bạn đã đăng nhập sai nhiều lần. Vui lòng chờ một lúc rồi thử lại.",
    "Invalid username or password": "Tên đăng nhập hoặc mật khẩu chưa đúng. Vui lòng kiểm tra lại.",
    "At least one profile change is required": "Bạn chưa thay đổi thông tin nào để lưu.",
    "display_name must contain 1 to 96 non-blank characters": "Tên hiển thị cần có từ 1 đến 96 ký tự và không được để trống.",
    "current_password and new_password are both required": "Vui lòng nhập cả mật khẩu hiện tại và mật khẩu mới.",
    "Current password is incorrect": "Mật khẩu hiện tại chưa đúng. Vui lòng kiểm tra lại.",
    "Session token is required": "Vui lòng đăng nhập để tiếp tục.",
    "Session is invalid or expired": "Phiên đăng nhập đã hết hạn. Vui lòng đăng xuất rồi đăng nhập lại.",
    "Administrator access required": "Chỉ quản trị viên mới có thể sử dụng chức năng này.",
    "Only HOST or ADMIN can create rooms": "Chỉ chủ phòng hoặc quản trị viên mới có thể tạo phòng thi.",
    "Only the room owner can perform this action": "Chỉ người tạo phòng mới có thể thực hiện thao tác này.",
    "You are not a participant": "Bạn cần tham gia phòng trước khi thực hiện thao tác này.",
    "Room access denied": "Bạn không có quyền truy cập phòng thi này.",
    "Room not found": "Không tìm thấy phòng thi. Vui lòng tải lại danh sách phòng.",
    "Invalid room name": "Vui lòng nhập tên phòng hợp lệ, ngắn gọn hơn.",
    "rules must contain 1 to 16 items": "Phòng thi cần từ 1 đến 16 nhóm câu hỏi.",
    "Invalid room rule": "Vui lòng kiểm tra chủ đề, độ khó và số câu trong từng nhóm câu hỏi.",
    "Duplicate room rule": "Có nhóm câu hỏi bị trùng chủ đề và độ khó. Vui lòng gộp lại thành một nhóm.",
    "Room is not waiting": "Phòng đã bắt đầu hoặc kết thúc. Vui lòng chọn phòng đang chờ.",
    "Room owners cannot join their own room": "Bạn không thể tham gia phòng do chính mình tạo.",
    "Already joined this room": "Bạn đã tham gia phòng này. Hãy mở sảnh chờ để tiếp tục.",
    "Room has already started": "Phòng thi đã bắt đầu. Vui lòng tải lại danh sách phòng.",
    "Not enough active questions to start room": "Chưa đủ câu hỏi đang sử dụng để bắt đầu thi. Hãy bổ sung câu hỏi hoặc tạo phòng với số câu ít hơn.",
    "Not enough active questions": "Chưa đủ câu hỏi phù hợp. Hãy giảm số câu hoặc chọn chủ đề, độ khó khác.",
    "Question has incomplete options": "Có câu hỏi chưa đủ bốn đáp án. Vui lòng nhờ quản trị viên kiểm tra ngân hàng câu hỏi.",
    "Room is not running": "Phòng thi chưa bắt đầu hoặc đã kết thúc. Vui lòng tải lại để xem trạng thái mới nhất.",
    "Exam is no longer active": "Bài thi đã kết thúc hoặc đã được nộp. Bạn không thể thay đổi đáp án nữa.",
    "Exam has not started": "Bài thi chưa bắt đầu. Vui lòng chờ chủ phòng bắt đầu thi.",
    "Question or option is not in this exam": "Câu hỏi hoặc đáp án không thuộc bài thi này. Vui lòng mở lại bài thi.",
    "Results are available only after the room has ended": "Kết quả sẽ được công bố sau khi phòng thi kết thúc.",
    "Leaderboard is available only after the room has ended": "Bảng xếp hạng sẽ được công bố sau khi phòng thi kết thúc.",
    "Invalid practice topic or difficulty": "Vui lòng chọn chủ đề và độ khó hợp lệ cho bài luyện tập.",
    "Practice attempt not found": "Không tìm thấy bài luyện tập. Vui lòng quay lại danh sách và thử lại.",
    "Practice attempt is no longer active": "Bài luyện tập đã kết thúc hoặc đã được nộp. Bạn không thể thay đổi đáp án nữa.",
    "Question or option is not in this practice attempt": "Câu hỏi hoặc đáp án không thuộc bài luyện tập này. Vui lòng mở lại bài.",
    "Question not found": "Không tìm thấy câu hỏi. Vui lòng tải lại ngân hàng câu hỏi.",
    "No question change supplied": "Bạn chưa thay đổi nội dung câu hỏi để lưu.",
    "Invalid difficulty": "Vui lòng chọn độ khó: Dễ, Trung bình hoặc Khó.",
    "Exactly four non-empty options are required": "Câu hỏi cần có đủ bốn đáp án và không được để trống.",
    "Invalid explanation": "Phần giải thích chưa hợp lệ. Vui lòng kiểm tra và rút ngắn nội dung.",
    "is_active must be 0 or 1": "Trạng thái câu hỏi chỉ nhận 1 (đang sử dụng) hoặc 0 (ngừng sử dụng).",
    "questions must be a non-empty array of at most 100 questions": "Mỗi lần nhập cần có từ 1 đến 100 câu hỏi.",
    "Invalid query": "Từ khóa tìm kiếm chưa hợp lệ. Vui lòng rút ngắn từ khóa.",
    "date_from must not be after date_to": "Ngày bắt đầu phải trước hoặc trùng ngày kết thúc.",
    "Invalid activity group": "Vui lòng chọn nhóm hoạt động hợp lệ.",
    "Unsupported request type": "Phiên bản ứng dụng chưa hỗ trợ thao tác này. Vui lòng kiểm tra phiên bản đang sử dụng.",
    "Message exceeds 64 KiB": "Dữ liệu gửi quá lớn. Vui lòng rút ngắn nội dung hoặc chia nhỏ số câu hỏi.",
    "Internal server error": "Hệ thống đang gặp sự cố. Vui lòng thử lại sau.",
    "Python worker unavailable": "Máy chủ đang tạm gián đoạn. Vui lòng thử lại sau.",
}

_FIELDS = {
    "content": "Nội dung câu hỏi", "topic": "Chủ đề", "difficulty": "Độ khó",
    "question_count": "Số câu hỏi", "quantity": "Số câu trong nhóm", "duration_seconds": "Thời lượng (giây)",
    "correct_option_index": "Vị trí đáp án đúng", "limit": "Số dòng mỗi trang", "offset": "Vị trí trang",
    "room_id": "Phòng thi", "question_id": "Câu hỏi", "attempt_id": "Bài luyện tập",
    "selected_option_id": "Đáp án đã chọn", "selected_option_position": "Vị trí đáp án đã chọn",
    "date_from": "Ngày bắt đầu", "date_to": "Ngày kết thúc", "actor": "Tài khoản",
    "action": "Hoạt động", "entity_type": "Đối tượng",
}


def api_error_message(code: object, message: object, request_type: str = "") -> str:
    """Translate known errors and give a safe, useful fallback for unknown ones."""
    text = message if isinstance(message, str) else ""
    if text in _MESSAGES:
        return _MESSAGES[text]
    match = re.fullmatch(
        r"Not enough active questions for topic (.+), difficulty (easy|medium|hard): need (\d+), available (\d+)", text
    )
    if match:
        topic, difficulty, needed, available = match.groups()
        return (f'Chủ đề “{topic}”, mức {value_label(difficulty)} hiện chỉ có {available} câu hỏi đang sử dụng; '
                f"bạn đang chọn {needed} câu. Hãy giảm số câu, chọn chủ đề hoặc độ khó khác, hoặc bổ sung câu hỏi.")
    match = re.fullmatch(r"Not enough active questions: need (\d+), available (\d+)", text)
    if match:
        needed, available = match.groups()
        return (f"Hiện chỉ có {available} câu hỏi phù hợp; bạn đang chọn {needed} câu. "
                "Hãy giảm số câu hoặc chọn chủ đề, độ khó khác.")
    match = re.fullmatch(r"Question (\d+): (.+)", text)
    if match:
        return f"Câu hỏi thứ {match[1]}: {api_error_message(code, match[2], request_type)}"
    match = re.fullmatch(r"(\w+) must be an integer from (-?\d+) to (\d+)", text)
    if match and match[1] in _FIELDS:
        return f"{_FIELDS[match[1]]} phải là số nguyên từ {match[2]} đến {match[3]}."
    match = re.fullmatch(r"Invalid (\w+)", text)
    if match and match[1] in _FIELDS:
        return f"{_FIELDS[match[1]]} chưa hợp lệ. Vui lòng kiểm tra lại."
    match = re.fullmatch(r"(date_from|date_to) must use YYYY-MM-DD", text)
    if match:
        return f"{_FIELDS[match[1]]} cần nhập theo định dạng năm-tháng-ngày."
    if code == "UNAUTHORIZED":
        if request_type == "LOGIN":
            return "Không thể đăng nhập. Vui lòng kiểm tra tài khoản và mật khẩu rồi thử lại."
        return "Vui lòng đăng xuất rồi đăng nhập lại để tiếp tục."
    return {
        "BAD_REQUEST": "Thông tin gửi lên chưa hợp lệ. Vui lòng kiểm tra các trường đã nhập rồi thử lại.",
        "FORBIDDEN": "Tài khoản của bạn không có quyền thực hiện thao tác này.",
        "NOT_FOUND": "Không tìm thấy dữ liệu yêu cầu. Vui lòng tải lại và thử lại.",
        "CONFLICT": "Thao tác chưa thể thực hiện do dữ liệu đã thay đổi. Vui lòng tải lại rồi thử lại.",
        "INTERNAL_ERROR": "Hệ thống đang gặp sự cố. Vui lòng thử lại sau.",
    }.get(str(code), "Không thể hoàn tất yêu cầu. Vui lòng thử lại sau.")


def transport_error_message(message: str) -> str:
    if message == "No active session":
        return "Vui lòng đăng nhập để tiếp tục."
    if "timed out" in message:
        return "Máy chủ phản hồi chậm. Vui lòng kiểm tra kết nối mạng rồi thử lại."
    if message.startswith("Cannot reach"):
        return "Không kết nối được máy chủ. Vui lòng kiểm tra mạng, địa chỉ máy chủ và cổng kết nối."
    if "64 KiB" in message:
        return _MESSAGES["Message exceeds 64 KiB"]
    if "library is missing" in message:
        return "Ứng dụng còn thiếu thành phần kết nối. Vui lòng cài đặt đầy đủ theo hướng dẫn hoặc liên hệ người quản lý."
    if "send failed" in message:
        return "Kết nối bị gián đoạn khi gửi yêu cầu. Vui lòng kiểm tra mạng rồi thử lại."
    if "receive failed" in message:
        return "Kết nối với máy chủ bị gián đoạn. Vui lòng thử lại."
    return "Không đọc được phản hồi từ máy chủ. Vui lòng thử lại sau."
