# QuizzHub — Cơ sở dữ liệu SQLite

Backend Python tại `server/backend/database.py` áp dụng tuần tự các file migration `001`–`005` khi khởi động và giữ nguyên dữ liệu hiện có. C gateway không mở trực tiếp SQLite.

Database SQLite runtime mặc định nằm tại `server/data/exam.db` (được đưa vào `.gitignore`). Có thể cấu hình đường dẫn khác thông qua biến môi trường `QUIZZHUB_DB_PATH`.

## Danh sách migration

- `server/migrations/001_initial.sql`: schema lõi (tài khoản, phiên, ngân hàng câu hỏi, phòng thi, thí sinh, đáp án, luyện tập, nhật ký hoạt động).
- `server/migrations/002_question_explanation.sql`: bổ sung cột `questions.explanation`.
- `server/migrations/003_practice_sessions.sql`: bổ sung phiên luyện tập, snapshot câu hỏi/lựa chọn và đáp án luyện tập.
- `server/migrations/004_room_question_options.sql`: bổ sung snapshot bốn lựa chọn cho đề phòng thi.
- `server/migrations/005_profile_analytics.sql`: bổ sung `users.display_name`, snapshot chủ đề/độ khó cho thống kê và các index truy vấn lịch sử.

## Các bảng chính

| Bảng | Vai trò |
|---|---|
| `users`, `sessions` | Tài khoản người dùng (gồm `display_name`) và phiên đăng nhập lưu dạng hash token. |
| `questions`, `question_options` | Ngân hàng câu hỏi và 4 lựa chọn A/B/C/D. |
| `exam_rooms`, `room_question_rules`, `room_questions`, `room_question_options` | Phòng thi, luật chọn đề và snapshot đề/lựa chọn khi bắt đầu thi. |
| `room_participants`, `attempt_answers` | Trạng thái thí sinh, điểm số và đáp án đã lưu theo từng câu. |
| `practice_sessions`, `practice_session_questions`, `practice_session_options`, `practice_answers` | Phiên luyện tập cá nhân, snapshot đề/lựa chọn và đáp án. |
| `practice_attempts` | Tóm tắt kết quả các lượt luyện tập đã hoàn thành. |
| `activity_logs` | Nhật ký hoạt động hệ thống và kiểm soát truy cập. |
| `schema_migrations` | Ghi nhận các file migration đã áp dụng. |

## Quy ước dữ liệu

- SQLite luôn bật `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` và `PRAGMA busy_timeout = 5000`.
- `questions.correct_option_id` được cập nhật sau khi tạo đủ 4 bản ghi trong `question_options`.
- Mọi thay đổi schema mới phải được thêm thành file migration tiếp theo, không sửa ngược các file migration đã phát hành.

## Question bank seed and Turso

Run from the repository root:

- `python scripts/seed_db.py` adds bundled demo questions to SQLite.
- `python -m pip install -r scripts/requirements-turso.txt` installs the optional cloud import dependencies.
- Configure `.env` using `.env.example`, then run `python scripts/turso_sync.py` to read questions from Turso into SQLite.

Both commands accept `--db PATH` and preserve existing records. Questions matching content, topic and difficulty are skipped. Turso import reads the cloud only and does not synchronize accounts, rooms or attempts. The database used by the running server remains SQLite.

## Activity logs

T06 records registration, login/logout, access denials, question changes, room lifecycle, answer saves and exam submissions in activity_logs and server/logs/server.log (JSON lines with UTC timestamps). Set QUIZZHUB_LOG_PATH to choose a separate log file. System failures record the component and exception type; if SQLite is unavailable, file logging remains available. Request payloads, passwords and session tokens are excluded.
