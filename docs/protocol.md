# QuizzHub — Hợp đồng giao thức TCP NDJSON

## Lớp truyền tải (Transport)

- Server mặc định lắng nghe trên `0.0.0.0:5050`.
- TCP là dòng byte (byte stream), không bảo toàn ranh giới bản tin (`recv()` có thể trả về một phần của bản tin hoặc nhiều bản tin dính liền).
- Mỗi bản tin là **một JSON object UTF-8 kết thúc bằng đúng một ký tự xuống dòng `\n` (NDJSON)**, không dùng header nhị phân trên TCP.
- Giới hạn kích thước request tối đa: **64 KiB**. Giới hạn response tối đa: **8 MiB**.

### Quy tắc xử lý byte stream ở cả Server và Client

1. Mỗi kết nối TCP sở hữu một bộ đệm nhận riêng (`per-connection buffer`), không dùng buffer toàn cục.
2. Đọc dữ liệu theo khối (`chunk`) vào bộ đệm, quét ký tự phân tách `\n`, xử lý từng dòng hoàn chỉnh theo đúng thứ tự nhận và giữ lại phần byte dư sau `\n` cho lần đọc kế tiếp.
3. Một bản tin JSON bị phân mảnh qua nhiều lần `recv()` phải được ghép lại đủ trước khi phân tích.
4. Nhiều bản tin NDJSON đến gộp trong cùng một lần `recv()` (dính gói) phải được tách và phản hồi đầy đủ theo thứ tự.
5. Nếu một dòng request vượt quá **64 KiB**, server bỏ qua phần thừa cho đến hết `\n`, trả lỗi chuẩn `BAD_REQUEST` (`request_id: null`), đặt lại trạng thái bộ đệm và tiếp tục phục vụ các bản tin hợp lệ tiếp theo trên cùng kết nối cũng như các client khác.
6. Chiều gửi luôn lặp qua `send()` (`send_all`) cho đến khi truyền đủ toàn bộ byte (xử lý partial send và `EINTR`).

## Giao tiếp IPC nội bộ (C Gateway ↔ Python Worker)

- C gateway khởi động `python3 -m backend.worker` (Linux) hoặc `python -m backend.worker` (Windows) làm tiến trình con qua `stdin`/`stdout` pipe.
- Request IPC: **4 byte big-endian (uint32) + JSON UTF-8**. Response IPC follows the packet format in TCP push events below.
- Khung 4 byte chỉ dùng nội bộ giữa C gateway và Python worker, không xuất hiện trên đường truyền TCP.
- Mọi phiên làm việc từ các luồng client được đồng bộ tuần tự qua `ipc_mutex` để đảm bảo thứ tự request/response trên pipe.

## Định dạng Envelope chuẩn

### Request

```json
{"type":"REQUEST_TYPE","request_id":"req-001","token":"optional-session-token","payload":{}}
```

- `type`: chuỗi tên yêu cầu.
- `request_id`: chuỗi định danh do client sinh; response tương ứng phải trả lại đúng `request_id` này.
- `token`: session token (bắt buộc cho các yêu cầu cần xác thực).
- `payload`: JSON object chứa tham số của yêu cầu.

### Response thành công

```json
{"type":"OK","request_id":"req-001","data":{}}
```

### Response lỗi

```json
{"type":"ERROR","request_id":"req-001","error":{"code":"BAD_REQUEST","message":"Mô tả lỗi"}}
```

Nếu không đọc được `request_id` (ví dụ JSON sai cú pháp), trường `request_id` trả về `null`.

## Bảng mã lỗi chuẩn

| Mã lỗi | Ý nghĩa |
|---|---|
| `BAD_REQUEST` | JSON sai định dạng, thiếu/sai kiểu trường hoặc vượt quá giới hạn 64 KiB. |
| `UNAUTHORIZED` | Thiếu token, phiên không hợp lệ/hết hạn/đã đăng xuất hoặc sai thông tin đăng nhập. |
| `FORBIDDEN` | Đã xác thực nhưng không có quyền thực hiện thao tác. |
| `NOT_FOUND` | Tài nguyên không tồn tại hoặc `type` chưa được hỗ trợ. |
| `CONFLICT` | Xung đột trạng thái hoặc dữ liệu (ví dụ trùng `username`, phòng không ở trạng thái cho phép). |
| `INTERNAL_ERROR` | Lỗi nội bộ phía server. |

---

## Danh sách Request đã triển khai

### `PING`

Kiểm tra kết nối TCP end-to-end từ client qua C gateway tới Python worker. Không yêu cầu `token`.

Request:

```json
{"type":"PING","request_id":"ping-001","payload":{}}
```

Response:

```json
{"type":"OK","request_id":"ping-001","data":{"message":"pong"}}
```

### `REGISTER`

Đăng ký tài khoản mới và lưu mật khẩu dạng băm PBKDF2-HMAC-SHA256 kèm salt ngẫu nhiên vào bảng `users`. Không yêu cầu `token`.

- `username`: chuỗi 3–32 ký tự (`[A-Za-z0-9_.-]`), duy nhất (`UNIQUE`).
- `password`: chuỗi độ dài 8–128 byte UTF-8.
- `role`: `"STUDENT"` (mặc định), `"HOST"` hoặc `"ADMIN"`.

Request:

```json
{"type":"REGISTER","request_id":"reg-001","payload":{"username":"student_01","password":"StrongPassword123","role":"STUDENT"}}
```

Response (`OK`):

```json
{"type":"OK","request_id":"reg-001","data":{"user":{"id":1,"username":"student_01","role":"STUDENT"}}}
```

Lỗi thường gặp: `BAD_REQUEST` (dữ liệu không hợp lệ), `CONFLICT` (trùng `username`). Không bao giờ trả về `password_hash`.

### `LOGIN`

Xác thực tài khoản bằng PBKDF2-HMAC-SHA256, sinh session token ngẫu nhiên (64 ký tự hex), lưu bản băm **SHA-256** của token vào bảng `sessions` với thời hạn mặc định 24 giờ. Không yêu cầu `token`.

Request:

```json
{"type":"LOGIN","request_id":"login-001","payload":{"username":"student_01","password":"StrongPassword123"}}
```

Response (`OK`):

```json
{"type":"OK","request_id":"login-001","data":{"token":"<64-hex-token>","expires_at":"2026-12-24 10:00:00","user":{"id":1,"username":"student_01","display_name":"student_01","role":"STUDENT"}}}
```

Lỗi thường gặp: `BAD_REQUEST` (thiếu `username`/`password`), `UNAUTHORIZED` (sai thông tin đăng nhập). Server không bao giờ lưu token dạng rõ trong cơ sở dữ liệu.

### `LOGOUT`

Thu hồi phiên hiện tại (`revoked_at = CURRENT_TIMESTAMP`). Yêu cầu `token` hợp lệ.

Request:

```json
{"type":"LOGOUT","request_id":"logout-001","token":"<64-hex-token>","payload":{}}
```

Response (`OK`):

```json
{"type":"OK","request_id":"logout-001","data":{"logged_out":true}}
```

Mọi request được bảo vệ gửi thiếu `token`, dùng `token` sai, `token` đã bị thu hồi hoặc `token` hết hạn đều nhận lỗi `UNAUTHORIZED`.

### Question bank (ADMIN)

All three requests require a valid ADMIN session. Other roles receive FORBIDDEN.

- LIST_QUESTIONS: optional query, topic, difficulty, include_inactive (0/1), limit (1?20), offset. Returns questions, limit, offset, has_more. Each question includes four options, correct_option_index, explanation and is_active.
- CREATE_QUESTION: payload includes content, topic, difficulty (easy/medium/hard), options (four strings), correct_option_index (0?3), optional explanation. Returns question_id and created.
- UPDATE_QUESTION: payload includes id, optional question (same structure as CREATE_QUESTION) and/or is_active (0/1). Returns question_id and updated.

---

## Kiểm soát quyền truy cập (Access Control)

Mọi kiểm tra xác thực và phân quyền được thực thi bắt buộc ở backend phía server (`server/backend/app.py`); giao diện client chỉ ẩn/hiện thao tác cho tiện sử dụng và không được xem là hàng rào bảo mật.

- **`UNAUTHORIZED`**: thiếu `token`, `token` không hợp lệ, phiên đã `LOGOUT` hoặc đã quá hạn `expires_at`.
- **`FORBIDDEN`**: `token` hợp lệ nhưng người dùng không đủ vai trò (`role`), không phải chủ phòng (`owner_id`), hoặc không phải thí sinh của phòng (`room_participants`).

| Request | Yêu cầu token | Chính sách quyền |
|---|---|---|
| `PING`, `REGISTER`, `LOGIN` | Không | Công khai |
| `LOGOUT`, `LIST_ROOMS`, `JOIN_ROOM` | Bắt buộc | Mọi tài khoản đã đăng nhập hợp lệ |
| `LIST_QUESTIONS`, `CREATE_QUESTION`, `UPDATE_QUESTION` | Bắt buộc | Chỉ vai trò `ADMIN` (`STUDENT`/`HOST` nhận `FORBIDDEN`) |
| `CREATE_ROOM` | Bắt buộc | Chỉ vai trò `HOST` hoặc `ADMIN` (`STUDENT` nhận `FORBIDDEN`) |
| `GET_ROOM_LOBBY` | Bắt buộc | Chỉ chủ phòng (`owner_id`) hoặc thí sinh đã tham gia phòng |
| `START_ROOM`, `END_ROOM` | Bắt buộc | Chỉ đúng chủ phòng (`owner_id`); mọi tài khoản khác nhận `FORBIDDEN` |
| `GET_EXAM`, `SAVE_ANSWER`, `SUBMIT_EXAM` | Bắt buộc | Chỉ thí sinh đã tham gia phòng (`room_participants`); kiểm tra tư cách trước khi trả lỗi trạng thái phòng |

### GET_ROOM_RESULTS

Requires a valid session and room membership. Payload: `{"room_id": 1}`.
Owner and participants can read results only after the room is ENDED.
The owner receives all participant scores, while participants receive only their own result and answer review.
The response data contains room, scope, results, results_truncated, review_truncated and, for participants, review with snapshot choices and correct answers.
Outsiders receive FORBIDDEN, and authorized users requesting results before ENDED receive CONFLICT.

### GET_MY_HISTORY and GET_MY_STATS

Both require an authenticated session and use the current user's ID.
GET_MY_HISTORY accepts limit (1-50, default 20) and offset (default 0).
Returns attempts, limit, offset, has_more. Each attempt includes kind, title, score, correct_count, total, state and completed_at.
GET_MY_STATS returns attempts, average_score, correct_count, total_questions, accuracy_percent, streak_days and by_topic (topic, difficulty, correct_count, total, accuracy_percent).
Only submitted or auto-submitted exams and practice sessions are included. Topic and difficulty statistics use question snapshots.

### IMPORT_QUESTIONS, GET_MY_PROFILE, UPDATE_MY_PROFILE, GET_LEADERBOARD

IMPORT_QUESTIONS (ADMIN) accepts {"questions": [...]} using the CREATE_QUESTION fields plus optional is_active (0/1, default 1). The batch is atomic, at most 100 questions and within the 64 KiB request limit.
CSV columns: content,topic,difficulty,option_a,option_b,option_c,option_d,correct_option_index,explanation,is_active. Import accepts A-D or 0-3; explanation and is_active are optional. Export uses UTF-8 BOM and the selected filters.
GET_MY_PROFILE returns the current user without password hashes. UPDATE_MY_PROFILE accepts display_name and/or both current_password and new_password.
GET_LEADERBOARD accepts room_id, limit, offset and is available to authenticated users after ENDED. Returns entries ordered by score descending, submission time ascending, user ID ascending, with rank and pagination.

## TCP push events

Events are NDJSON objects with type and data, without request_id.
The gateway polls the worker queue every 200 ms and routes by connection ID.
Only currently authorized owner/participant sessions receive room events, and events are queued after the database transaction commits.
Event types: EVENT_PARTICIPANT_JOINED, EVENT_ROOM_STARTED, EVENT_EXAM_AUTO_SUBMITTED (affected participant only), EVENT_ROOM_ENDED.
Each data object includes room_id. Clients distinguish events from responses using type/request_id and refresh the matching room. Events are not replayed after disconnect.

Internal IPC: the gateway adds connection_id and internal to the request envelope. Worker replies use a 4-byte total length, then 4-byte response length + response JSON, followed by zero or more 4-byte connection ID + 4-byte event length + NDJSON event. Internal __POLL_EVENTS and __CONNECTION_CLOSED are unavailable to public TCP callers.
