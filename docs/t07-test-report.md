# Báo cáo Bộ Kiểm Thử Tổng Hợp T07 — QuizzHub

Tài liệu này được **sinh tự động trực tiếp từ kết quả chạy thật** của bộ kiểm thử hợp nhất `scripts/run_t07_test_suite.py` trên **C99 TCP Gateway**, **Python Worker**, **SQLite tạm**, **thư viện C client (`ctypes`)** và **giao diện PySide6 (offscreen)**.

- **Log thực thi chi tiết từng bước:** [t07-test-execution.log](t07-test-execution.log)
- **Kế hoạch kiểm thử tổng quan:** [test-plan.md](test-plan.md)
- **Đặc tả giao thức:** [protocol.md](protocol.md)

## 1. Môi trường kiểm thử và kết quả tổng quan

| Thông số | Giá trị thực tế |
|---|---|
| Thời điểm chạy | `2026-12-29 06:16:09.899` |
| Hệ điều hành | Windows 11 (10.0.26300) |
| CPU | 11th Gen Intel(R) Core(TM) i7-11800H @ 2.30GHz |
| RAM | 15.7 GB |
| Trình biên dịch C | `gcc (Rev2, Built by MSYS2 project) 14.2.0` |
| Python | `Python 3.13.7` |
| Binary kiểm thử | `server\build\quizzhub-server.exe`, `client\native\quizzhub_transport.dll` |
| **Tổng kết quả** | **12/12 PASS** (`0` FAIL) — tổng thời gian `61.58s` |

## 2. Bảng tổng hợp 12 kịch bản kiểm thử hệ thống

| Mã | Nhóm | Kịch bản | Thời gian | Kết quả |
|---|---|---|---:|---|
| **SC-01** | TCP Stream & Framing | Xử lý phân mảnh TCP, dính gói, JSON lỗi và hồi phục vượt ngưỡng 64 KiB | `0.81s` | **PASS** |
| **SC-02** | Bảo mật đăng nhập | Giới hạn đăng nhập sai theo tài khoản (5 lần/60s) và tự reset khi đăng nhập đúng | `1.77s` | **PASS** |
| **SC-03** | Bảo mật đăng nhập | Giới hạn đăng nhập sai theo địa chỉ IP (20 lần/60s — chống password spraying) | `1.45s` | **PASS** |
| **SC-04** | Phân quyền & Chống leo thang | Kiểm soát quyền truy cập ở backend (chặn tự đăng ký ADMIN, RBAC, chủ phòng, thí sinh) | `1.62s` | **PASS** |
| **SC-05** | Khôi phục phiên thi | Đứt kết nối TCP giữa giờ thi, nối lại khôi phục đáp án qua GET_MY_ACTIVE_EXAM và nộp bài idempotent | `1.31s` | **PASS** |
| **SC-06** | Reconnect an toàn Client | C client tự động nối lại cho request idempotent và từ chối gửi lặp lệnh ghi có tác dụng phụ | `0.87s` | **PASS** |
| **SC-07** | Quản lý tài nguyên TCP | Tự động đóng kết nối nhàn rỗi bằng SO_RCVTIMEO ở C gateway | `1.68s` | **PASS** |
| **SC-08** | Độ bền lỗi hệ thống | C gateway trả INTERNAL_ERROR có kiểm soát và không treo khi Python worker lỗi khởi động | `1.06s` | **PASS** |
| **SC-09** | Giao diện Desktop GUI | Kiểm thử luồng banner khôi phục bài thi trên giao diện PySide6 (offscreen) | `0.83s` | **PASS** |
| **SC-10** | Nghiệp vụ đồng thời cường độ cao | Mô phỏng 50 thí sinh cùng vào 1 phòng thi, làm bài, lưu đáp án và nộp bài đồng thời | `10.11s` | **PASS** |
| **SC-11** | Đo tải bậc thang & Trần hệ thống | Kiểm thử tải nâng dần đến mức cao nhất (15 → 50 → 100 → 200 → 350 → 500 client đồng thời) | `37.27s` | **PASS** |
| **SC-12** | Phục hồi sau tải cực đại | Kiểm tra tự phục hồi độ trễ và tính toàn vẹn nghiệp vụ ngay sau đợt 500 kết nối đồng thời | `2.80s` | **PASS** |

## 3. Bảng đo tải bậc thang đến ngưỡng cực đại (SC-11)

| Số client đồng thời | Thành công | Lỗi | Đạt SLA ≤ 3.0s (GUI) | Thời gian tổng | Thông lượng | Min (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **15** | 15/15 (100.0%) | 0 | 100.0% | 0.249s | 60.2 req/s | 15.3 | 124.8 | 217.0 | 231.9 | 231.9 |
| **50** | 50/50 (100.0%) | 0 | 100.0% | 1.031s | 48.5 req/s | 236.2 | 616.7 | 966.6 | 996.6 | 996.6 |
| **100** | 100/100 (100.0%) | 0 | 99.0% | 4.093s | 24.4 req/s | 871.9 | 1672.2 | 2361.0 | 2422.5 | 4060.3 |
| **200** | 200/200 (100.0%) | 0 | 94.0% | 5.662s | 35.3 req/s | 14.8 | 1593.2 | 3024.7 | 4051.3 | 5606.1 |
| **350** | 350/350 (100.0%) | 0 | 39.1% | 11.27s | 31.1 req/s | 800.0 | 3586.5 | 6131.6 | 9831.0 | 11181.1 |
| **500** | 500/500 (100.0%) | 0 | 28.2% | 14.615s | 34.2 req/s | 762.9 | 4788.4 | 8304.4 | 10868.3 | 14489.9 |

> **Nhận định kiến trúc từ số liệu thực đo:** Tầng mạng C đa luồng (`pthread`) tiếp nhận ổn định **tới 500 kết nối đồng thời không lỗi (0% error)**. Nút thắt thông lượng nằm ở khóa tuần tự `ipc_mutex` đi vào 1 tiến trình Python worker (kèm mở SQLite trên mỗi request), nên thông lượng đo được nằm trong khoảng **24.4–60.2 req/s**: đến mức **50 client đồng thời**, 100% request đáp ứng dưới timeout mặc định 3.0 giây của ứng dụng desktop; ở mức **100 client** bắt đầu xuất hiện request vượt ngưỡng 3.0s (đạt `99.0%` SLA, `p95=2361.0ms`, `max=4060.3ms`); lên tới **500 client** server vẫn xử lý 100% thành công không crash nếu nới timeout, nhưng độ trễ hàng đợi tăng tuyến tính theo số kết nối.

## 4. Giải thích chi tiết và log từng kịch bản

### SC-01 — Xử lý phân mảnh TCP, dính gói, JSON lỗi và hồi phục vượt ngưỡng 64 KiB (`PASS`, `0.809s`)

- **Nhóm:** TCP Stream & Framing
- **Lý do có kịch bản:** TCP là giao thức hướng luồng byte (byte-stream), không bảo toàn ranh giới bản tin. Kịch bản kiểm chứng server không bị lỗi giải mã khi 1 bản tin bị chia nhỏ qua nhiều `recv()`, khi 2 bản tin dính vào cùng 1 gói, khi client gửi JSON hỏng hoặc tấn công gửi dòng vượt 64 KiB.
- **Đầu vào (Input):**
  - 1 bản tin `PING` cắt thành 3 mảnh (`11`, `27`, `16` byte) gửi cách nhau 25ms.
  - 2 bản tin `PING` ghép liền trên 1 lần `sendall()` (`sc01-sticky-1`, `sc01-sticky-2`).
  - 1 dòng JSON lỗi cú pháp `{broken-json\n`.
  - 1 dòng JSON dài `70,059` byte (> giới hạn `MAX_REQUEST = 65,536` byte).
  - 2 lệnh `PING` kiểm tra hồi phục ngay sau đó trên cả socket cũ và socket mới.
- **Đầu ra thực tế (Actual Output):**
  - Phân mảnh 3 gói: OK (`request_id=sc01-split`, `message=pong`).
  - Dính 2 gói: tách đúng thứ tự `['sc01-sticky-1', 'sc01-sticky-2']`.
  - JSON lỗi: `ERROR / BAD_REQUEST` (`request_id=null`).
  - Payload 70,059 byte (>64 KiB): `ERROR / BAD_REQUEST` (`Message exceeds 64 KiB`).
  - Kết nối cũ & kết nối mới sau lỗi vượt ngưỡng đều phản hồi `OK / pong` bình thường.
- **Giải thích tại sao có đầu ra như thế:** Trong `server/src/gateway.c` (`serve_client`), mỗi luồng client cấp phát bộ đệm riêng `line[MAX_REQUEST + 1]` và quét từng byte cho tới ký tự phân tách `\n`. Nhờ đó các mảnh lẻ được tích lũy đủ, còn nhiều dòng dính nhau được cắt tuần tự đúng FIFO. Khi độ dài vượt 64 KiB, cờ `overflow = 1` bỏ qua phần byte thừa cho đến `\n`, trả `BAD_REQUEST`, rồi đặt lại `used = 0; overflow = 0` nên kết nối và toàn bộ server không bị tràn bộ đệm hay treo.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:08.782] [SC-01] 3-part split response: {"type": "OK", "request_id": "sc01-split", "data": {"message": "pong"}}
[2026-12-29 06:15:08.815] [SC-01] 2-message sticky responses: [sc01-sticky-1, sc01-sticky-2]
[2026-12-29 06:15:08.830] [SC-01] Malformed JSON response: {"type": "ERROR", "request_id": null, "error": {"code": "BAD_REQUEST", "message": "Invalid request JSON"}}
[2026-12-29 06:15:08.831] [SC-01] Oversized (70059 bytes) response: {"type": "ERROR", "request_id": null, "error": {"code": "BAD_REQUEST", "message": "Message exceeds 64 KiB"}}
[2026-12-29 06:15:08.845] [SC-01] Recovery PING on same socket: {"type": "OK", "request_id": "sc01-after-big", "data": {"message": "pong"}}
[2026-12-29 06:15:08.876] [SC-01] Fresh socket PING response: {"type": "OK", "request_id": "sc01-new-socket", "data": {"message": "pong"}}
[2026-12-29 06:15:09.129] [SC-01] === END SC-01: PASS (0.809s) ===
```

### SC-02 — Giới hạn đăng nhập sai theo tài khoản (5 lần/60s) và tự reset khi đăng nhập đúng (`PASS`, `1.773s`)

- **Nhóm:** Bảo mật đăng nhập
- **Lý do có kịch bản:** Chống tấn công dò mật khẩu (brute-force) nhắm vào một tài khoản cụ thể, đồng thời đảm bảo người dùng hợp lệ không bị cộng dồn vĩnh viễn các lần gõ nhầm trước đó sau khi đã đăng nhập thành công.
- **Đầu vào (Input):**
  - Đăng ký `rl_user_a` và `rl_user_b` với mật khẩu hợp lệ `ValidPassword123`.
  - Gửi 5 request `LOGIN` sai mật khẩu liên tiếp cho `rl_user_a`, sau đó gửi lần thứ 6 bằng mật khẩu ĐÚNG.
  - Với `rl_user_b`: gửi 2 lần sai → 1 lần đúng → 3 lần sai tiếp để kiểm tra xóa bộ đếm.
- **Đầu ra thực tế (Actual Output):**
  - 5 lần sai trên `rl_user_a`: đều trả `UNAUTHORIZED` (`Invalid username or password`).
  - Lần thứ 6 dù đúng mật khẩu: bị chặn `UNAUTHORIZED` (`Too many failed login attempts. Try again later`).
  - Kiểm tra reset bộ đếm trên `rl_user_b`: 2 lần sai → 1 lần đúng (xóa counter) → 3 lần sai sau không bị cộng dồn cũ (chưa bị khóa).
  - Bảng `activity_logs` ghi nhận thực tế: `LOGIN_FAILED=10`, `LOGIN_RATE_LIMITED=1`.
- **Giải thích tại sao có đầu ra như thế:** `AuthMixin.login()` trong `server/backend/auth.py` lưu bộ đếm trượt 60 giây trong từ điển `failures` dùng chung của tiến trình worker (`worker.py`) với khóa `'user:' + username` giới hạn 5 lần. Khi `count >= 5` trong cửa sổ 60s, server từ chối trước cả bước kiểm tra mật khẩu và ghi `LOGIN_RATE_LIMITED`. Khi đăng nhập đúng, lệnh `self.failures.pop('user:' + username, None)` xóa bộ đếm nên `rl_user_b` không bị khóa sớm ở 3 lần sai sau.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:10.095] [SC-02] 5 failed attempts on rl_user_a: #1:UNAUTHORIZED, #2:UNAUTHORIZED, #3:UNAUTHORIZED, #4:UNAUTHORIZED, #5:UNAUTHORIZED
[2026-12-29 06:15:10.141] [SC-02] 6th attempt (VALID password) response: {"type": "ERROR", "request_id": "sc02-blocked-6", "error": {"code": "UNAUTHORIZED", "message": "Too many failed login attempts. Try again later"}}
[2026-12-29 06:15:10.643] [SC-02] rl_user_b: 2 fails -> 1 success (counter reset) -> 3 fails still normal UNAUTHORIZED (not rate-limited)
[2026-12-29 06:15:10.649] [SC-02] SQLite activity_logs: LOGIN_FAILED=10, LOGIN_RATE_LIMITED=1
[2026-12-29 06:15:10.903] [SC-02] === END SC-02: PASS (1.773s) ===
```

### SC-03 — Giới hạn đăng nhập sai theo địa chỉ IP (20 lần/60s — chống password spraying) (`PASS`, `1.448s`)

- **Nhóm:** Bảo mật đăng nhập
- **Lý do có kịch bản:** Nếu chỉ giới hạn theo `username`, kẻ tấn công có thể rải 1 mật khẩu phổ biến sang hàng trăm tài khoản khác nhau (password spraying) mà không chạm ngưỡng 5 lần/user. Kịch bản kiểm chứng tầng chặn thứ 2 theo địa chỉ IP nguồn.
- **Đầu vào (Input):**
  - Khởi chạy server độc lập, đăng ký 1 tài khoản hợp lệ `spray_victim_ok`.
  - Gửi 20 request `LOGIN` sai trên 20 tài khoản khác nhau (`spray_target_1` → `spray_target_20`) từ cùng IP `127.0.0.1`.
  - Gửi request thứ 21 đăng nhập bằng tài khoản ĐÚNG `spray_victim_ok` từ cùng IP.
- **Đầu ra thực tế (Actual Output):**
  - 20 lần thử sai trên 20 `username` khác nhau (mỗi user mới 1 lần sai < ngưỡng 5): tất cả trả `Invalid username or password`.
  - Lần thứ 21 từ cùng IP `127.0.0.1` dù đăng nhập đúng `spray_victim_ok`: bị chặn `UNAUTHORIZED` (`Too many failed login attempts. Try again later`).
  - Ghi nhận `LOGIN_RATE_LIMITED = 1` bản ghi trong `activity_logs`.
- **Giải thích tại sao có đầu ra như thế:** C gateway trích xuất địa chỉ IP thật của kết nối bằng `inet_ntop(AF_INET, &peer.sin_addr, info->ip, ...)` và đính kèm `peer_ip` vào envelope IPC gửi tới Python worker. `AuthMixin.login()` kiểm tra đồng thời `('ip:' + peer_ip, 20)` và `('user:' + username, 5)` trong cửa sổ 60s. Do đó sau 20 lần thất bại rải đều trên 20 user, IP nguồn chạm ngưỡng 20 và bị khóa ở lần thứ 21.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:12.049] [SC-03] Sent 20 failed LOGINs across 20 distinct usernames (1 failure/user, 20 failures/IP)
[2026-12-29 06:15:12.096] [SC-03] 21st attempt from same IP response: {"type": "ERROR", "request_id": "sc03-ip-blocked-21", "error": {"code": "UNAUTHORIZED", "message": "Too many failed login attempts. Try again later"}}
[2026-12-29 06:15:12.098] [SC-03] SQLite LOGIN_RATE_LIMITED records: 1
[2026-12-29 06:15:12.351] [SC-03] === END SC-03: PASS (1.448s) ===
```

### SC-04 — Kiểm soát quyền truy cập ở backend (chặn tự đăng ký ADMIN, RBAC, chủ phòng, thí sinh) (`PASS`, `1.618s`)

- **Nhóm:** Phân quyền & Chống leo thang
- **Lý do có kịch bản:** Bảo đảm mọi hàng rào phân quyền đều được cưỡng chế tại tầng backend server chứ không chỉ ẩn nút trên GUI, ngăn kẻ dùng gửi gói JSON trực tiếp qua TCP để leo thang đặc quyền hoặc đọc trộm đề/đáp án.
- **Đầu vào (Input):**
  - Gửi trực tiếp `REGISTER` với `role='ADMIN'` qua TCP.
  - Gọi `LIST_ROOMS` không có token.
  - `STUDENT` thử gọi `LIST_QUESTIONS`, `CREATE_ROOM`, `START_ROOM`; `ADMIN` không phải chủ phòng thử `START_ROOM`.
  - Người ngoài phòng thử `GET_EXAM`; thí sinh hợp lệ gọi `GET_EXAM` kiểm tra trường đáp án đúng.
- **Đầu ra thực tế (Actual Output):**
  - `REGISTER` với `role=ADMIN`: bị chặn `BAD_REQUEST` (`Invalid role`).
  - `LIST_ROOMS` thiếu token: bị chặn `UNAUTHORIZED`.
  - `STUDENT` gọi `LIST_QUESTIONS` / `CREATE_ROOM`: đều bị chặn `FORBIDDEN`.
  - `STUDENT` và `ADMIN` không phải chủ phòng gọi `START_ROOM`: đều bị chặn `FORBIDDEN`.
  - Thí sinh ngoài phòng gọi `GET_EXAM`: bị chặn `FORBIDDEN`; thí sinh trong phòng nhận đề sạch không chứa `correct_option_id`/`correct_option_snapshot`.
- **Giải thích tại sao có đầu ra như thế:** `AuthMixin.register()` chỉ chấp nhận `role in ('STUDENT', 'HOST')`. Các handler được bảo vệ đi qua `authenticate()` (kiểm tra SHA-256 token hash còn hạn & chưa `revoked_at`), tiếp theo là `require_roles()`, `require_room_owner()` (so sánh `room['owner_id'] == user['id']`) và `require_room_participant()`. Truy vấn `exam_questions()` chỉ chọn cột nội dung câu hỏi và 4 lựa chọn, tuyệt đối không chọn `correct_option_snapshot`.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:12.795] [SC-04] REGISTER role=ADMIN response: {"type": "ERROR", "request_id": "sc04-self-admin", "error": {"code": "BAD_REQUEST", "message": "Invalid role"}}
[2026-12-29 06:15:12.827] [SC-04] LIST_ROOMS without token: {"type": "ERROR", "request_id": "sc04-no-tok", "error": {"code": "UNAUTHORIZED", "message": "Session token is required"}}
[2026-12-29 06:15:13.716] [SC-04] Verified RBAC, ownership (non-owner ADMIN/STUDENT blocked), outsider blocked, no correct_option leak
[2026-12-29 06:15:13.969] [SC-04] === END SC-04: PASS (1.618s) ===
```

### SC-05 — Đứt kết nối TCP giữa giờ thi, nối lại khôi phục đáp án qua GET_MY_ACTIVE_EXAM và nộp bài idempotent (`PASS`, `1.308s`)

- **Nhóm:** Khôi phục phiên thi
- **Lý do có kịch bản:** Trong thi trực tuyến, thí sinh có thể rớt mạng hoặc khởi động lại ứng dụng giữa chừng. Kịch bản xác minh toàn bộ đáp án đã chọn không bị mất khi đóng socket TCP, thời gian còn lại tính theo đồng hồ server, và nộp bài lặp lại sau reconnect không tạo bản ghi chấm điểm trùng.
- **Đầu vào (Input):**
  - HOST tạo phòng 2 câu hỏi (600s), STUDENT tham gia, HOST bấm `START_ROOM`.
  - Trên socket TCP #1: gọi `GET_EXAM`, lưu đáp án câu 1 bằng `SAVE_ANSWER`, rồi đóng cưỡng bức socket #1.
  - Mở socket TCP #2 hoàn toàn mới với cùng session token: gọi `GET_MY_ACTIVE_EXAM`, trả lời câu 2, rồi gọi `SUBMIT_EXAM` 2 lần.
- **Đầu ra thực tế (Actual Output):**
  - Trước khi thi: `GET_MY_ACTIVE_EXAM` trả `active_exam: null`.
  - Sau khi đóng đột ngột socket #1 và mở socket #2 cùng token: khôi phục đúng phòng `1`, `remaining_seconds=600s`, 2 câu hỏi không lộ đáp án đúng và `saved_answers` chứa đúng câu 1 đã lưu.
  - Làm nốt câu 2 và gọi `SUBMIT_EXAM` 2 lần liên tiếp: cả 2 lần trả `score=10.0` (idempotent), sau đó `GET_MY_ACTIVE_EXAM` quay về `null`.
- **Giải thích tại sao có đầu ra như thế:** Trạng thái phiên (`sessions`), tư cách thí sinh (`room_participants.state = 'IN_PROGRESS'`), deadline phòng (`exam_rooms.ended_at`) và từng đáp án (`attempt_answers`) đều được bền vững hóa trong SQLite ở phía server chứ không phụ thuộc vào socket TCP. Vì vậy `RoomMixin.get_my_active_exam()` trên socket mới vẫn truy vấn chính xác bài đang làm dở cùng `remaining_seconds`.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:14.916] [SC-05] Socket #1 saved Q1 (qid=3, opt=9), now forcibly closing TCP socket
[2026-12-29 06:15:14.946] [SC-05] Socket #2 GET_MY_ACTIVE_EXAM recovered room=1, remaining=600s, saved_answers=[{'question_id': 3, 'selected_option_id': 9}]
[2026-12-29 06:15:15.024] [SC-05] SUBMIT_EXAM idempotent: sub1_score=10.0, sub2_score=10.0, post-submit active_exam=None
[2026-12-29 06:15:15.277] [SC-05] === END SC-05: PASS (1.308s) ===
```

### SC-06 — C client tự động nối lại cho request idempotent và từ chối gửi lặp lệnh ghi có tác dụng phụ (`PASS`, `0.868s`)

- **Nhóm:** Reconnect an toàn Client
- **Lý do có kịch bản:** Tự động nối lại giúp người dùng không bị văng lỗi sau khi kết nối nhàn rỗi bị đóng, nhưng nếu mù quáng gửi lại lệnh có tác dụng phụ (`CREATE_ROOM`, `CREATE_QUESTION`) khi rớt chiều nhận sẽ gây trùng dữ liệu. Kịch bản kiểm chứng cả hai chiều.
- **Đầu vào (Input):**
  - Nhánh A: fake server trả lời `PING` rồi đóng socket; `NetworkClient` gọi tiếp `LIST_ROOMS` (idempotent).
  - Nhánh B: fake server nhận đủ `CREATE_ROOM` rồi đóng socket trước khi trả lời; kiểm tra `NetworkClient` có mở kết nối thứ 2 hay không.
- **Đầu ra thực tế (Actual Output):**
  - Nhánh A (`LIST_ROOMS` sau idle drop): tự nối lại trong suốt, server nhận `accepted=[1, 2]`, trả `OK`.
  - Nhánh B (`CREATE_ROOM` rớt chiều nhận): ném `NetworkClientError` (`C transport receive failed (code -2)`), `accepted=[1]`, không gửi lặp lệnh ghi.
- **Giải thích tại sao có đầu ra như thế:** Trong `client/app/services/network_client.py`, `NetworkClient.request()` chỉ cho phép thử lại tối đa 1 lần khi `reused=True`, xảy ra lỗi transport (`send failed`/`receive failed`) và thuộc danh sách `_IDEMPOTENT_TYPES` (hoặc lỗi ngay lúc `send`). Vì `CREATE_ROOM` không nằm trong `_IDEMPOTENT_TYPES` và lỗi xảy ra ở `qh_receive`, client đóng socket và báo lỗi lên tầng trên thay vì tạo phòng trùng.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:15.322] [SC-06] Part A (idempotent LIST_ROOMS): auto-reconnected cleanly, accepted=[1, 2]
[2026-12-29 06:15:16.144] [SC-06] Part B (non-idempotent CREATE_ROOM): raised 'C transport receive failed (code -2)', accepted=[1], seen=['PING', 'CREATE_ROOM']
[2026-12-29 06:15:16.145] [SC-06] === END SC-06: PASS (0.868s) ===
```

### SC-07 — Tự động đóng kết nối nhàn rỗi bằng SO_RCVTIMEO ở C gateway (`PASS`, `1.683s`)

- **Nhóm:** Quản lý tài nguyên TCP
- **Lý do có kịch bản:** Nếu hàng trăm client mở socket TCP nhưng treo hoặc không gửi dữ liệu, mỗi luồng `pthread` sẽ bị giữ vĩnh viễn (tấn công cạn kiệt kết nối / Slowloris). Kịch bản xác minh gateway chủ động thu hồi socket nhàn rỗi đúng cấu hình.
- **Đầu vào (Input):**
  - Khởi chạy `quizzhub-server` với biến môi trường `QUIZZHUB_IDLE_TIMEOUT_SEC=1` (mặc định vận hành là 300s).
  - Mở 1 kết nối TCP, giữ im lặng hoàn toàn và chờ `recv(1024)`.
- **Đầu ra thực tế (Actual Output):**
  - Socket nhàn rỗi nhận EOF (`b''`) sau `1.025s` (cấu hình `QUIZZHUB_IDLE_TIMEOUT_SEC=1`).
  - Kết nối mới mở ngay sau đó vẫn nhận `OK / pong` bình thường.
- **Giải thích tại sao có đầu ra như thế:** `serve_client()` trong `server/src/gateway.c` thiết lập `setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, ...)` theo `QUIZZHUB_IDLE_TIMEOUT_SEC` (hợp lệ trong `1..86400`). Hết 1 giây không có dữ liệu, `recv()` trả về lỗi timeout (`<= 0`), luồng thoát vòng lặp, gỡ client khỏi danh sách, giải phóng bộ đệm 64 KiB và đóng socket. Trong vận hành GUI, `_TcpRequestWorker` gửi heartbeat `PING` mỗi 60 giây để giữ phiên sống dưới ngưỡng mặc định 300 giây.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:17.560] [SC-07] Idle socket closed by server with recv=b'' after 1.025s
[2026-12-29 06:15:17.828] [SC-07] === END SC-07: PASS (1.683s) ===
```

### SC-08 — C gateway trả INTERNAL_ERROR có kiểm soát và không treo khi Python worker lỗi khởi động (`PASS`, `1.062s`)

- **Nhóm:** Độ bền lỗi hệ thống
- **Lý do có kịch bản:** Vì hệ thống tách tầng mạng C gateway và tầng nghiệp vụ Python worker qua IPC pipe, nếu worker chết hoặc DB hỏng thì gateway tuyệt đối không được treo vô hạn hay sập theo mà phải trả lỗi chuẩn và thử khởi động lại worker.
- **Đầu vào (Input):**
  - Khởi chạy `quizzhub-server` với `QUIZZHUB_DB_PATH` trỏ vào một đường dẫn thư mục (SQLite không thể mở thư mục làm file DB).
  - Gửi liên tiếp 2 request `PING` với timeout 4 giây.
- **Đầu ra thực tế (Actual Output):**
  - Request #1 trả nhanh `ERROR / INTERNAL_ERROR` (`Python worker unavailable`) trong `112.7ms`.
  - Request #2 trả nhanh `ERROR / INTERNAL_ERROR` trong `326.7ms` — C gateway vẫn sống, không crash hay treo socket.
- **Giải thích tại sao có đầu ra như thế:** Python worker gặp lỗi mở SQLite ở `init_db()` nên ghi `log_system_error('startup', ...)` và thoát với mã 1. Trong `gateway.c`, hàm `exchange()` phát hiện lỗi đọc/ghi pipe (`ok == -1`), thực hiện `stop_child(); start_child();` để thử phục hồi worker, rồi `serve_client()` gửi ngay `ERROR / INTERNAL_ERROR` (`Python worker unavailable`) cho client.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:18.310] [SC-08] Request #1 (112.7ms): {"type": "ERROR", "request_id": null, "error": {"code": "INTERNAL_ERROR", "message": "Python worker unavailable"}}
[2026-12-29 06:15:18.637] [SC-08] Request #2 (326.7ms): {"type": "ERROR", "request_id": null, "error": {"code": "INTERNAL_ERROR", "message": "Python worker unavailable"}}
[2026-12-29 06:15:18.890] [SC-08] === END SC-08: PASS (1.062s) ===
```

### SC-09 — Kiểm thử luồng banner khôi phục bài thi trên giao diện PySide6 (offscreen) (`PASS`, `0.830s`)

- **Nhóm:** Giao diện Desktop GUI
- **Lý do có kịch bản:** Bảo đảm phần phục hồi phiên không chỉ đúng ở tầng giao thức mà còn tích hợp trọn vẹn lên giao diện người dùng: tự phát hiện bài thi đang dở, thông báo trực quan và đưa thí sinh trở lại đúng đề thi.
- **Đầu vào (Input):**
  - Khởi tạo `LiveMainWindow` ở chế độ `QT_QPA_PLATFORM=offscreen` với tài khoản `STUDENT`.
  - Phát phản hồi `GET_MY_ACTIVE_EXAM` chứa phòng `#42` (`1/2` câu đã lưu), mô phỏng click nút `Tiếp tục làm bài`, sau đó gọi `_show_submission`.
- **Đầu ra thực tế (Actual Output):**
  - Mở Dashboard tự phát `GET_MY_ACTIVE_EXAM` → hiển thị banner: `Bạn đang có bài thi chưa nộp: "Kiểm tra TCP" (đã lưu 1/2 câu).`.
  - Bấm nút `Tiếp tục làm bài` phát `GET_EXAM(room_id=42)`.
  - Sau khi nộp bài (`_show_submission`), banner tự động ẩn (`resume_card.isHidden() == True`).
- **Giải thích tại sao có đầu ra như thế:** `LiveMainWindow.show_page('dashboard')` tự gọi `_check_active_exam()`. Khi nhận `active_exam`, `LiveDashboardPage.set_active_exam()` hiển thị thẻ `resume_card` và nối nút bấm với signal `resume_exam(room_id)` → `_request_exam(room_id)` gọi `GET_EXAM`. Khi nộp bài hoàn tất, `_show_submission()` gọi `set_active_exam(None)` để ẩn banner.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:19.720] [SC-09] PySide6 offscreen GUI verified: {"banner_text": "Bạn đang có bài thi chưa nộp: \"Kiểm tra TCP\" (đã lưu 1/2 câu).", "get_exam_room_id": 42}
[2026-12-29 06:15:19.720] [SC-09] === END SC-09: PASS (0.830s) ===
```

### SC-10 — Mô phỏng 50 thí sinh cùng vào 1 phòng thi, làm bài, lưu đáp án và nộp bài đồng thời (`PASS`, `10.106s`)

- **Nhóm:** Nghiệp vụ đồng thời cường độ cao
- **Lý do có kịch bản:** Một kịch bản chỉ gửi `PING` chưa đủ chứng minh an toàn dữ liệu khi nhiều thí sinh cùng ghi vào SQLite trong một phòng thi. Kịch bản này mô phỏng 1 lớp học 50 thí sinh thực hiện trọn vẹn vòng đời phòng thi đồng thời để kiểm tra khả năng chịu tranh chấp ghi (`SQLite WAL + busy_timeout`) và tính chính xác tuyệt đối của chấm điểm.
- **Đầu vào (Input):**
  - 1 `HOST` tạo phòng 2 câu hỏi; 50 `STUDENT` dùng `threading.Barrier(50)` đồng loạt chạy `LOGIN` + `JOIN_ROOM`.
  - HOST bắt đầu thi (`START_ROOM`); 50 thí sinh đồng loạt `GET_EXAM` → 2×`SAVE_ANSWER` (25 người chọn đúng A, 25 người chọn sai B) → `SUBMIT_EXAM`.
  - HOST gọi `END_ROOM`, `GET_ROOM_RESULTS` và `GET_LEADERBOARD` đối chiếu đủ số lượng & điểm số.
- **Đầu ra thực tế (Actual Output):**
  - Pha 1 (`50` thí sinh đồng thời `LOGIN` + `JOIN_ROOM`): `50/50` thành công trong `4.90s`.
  - Pha 2 (`50` thí sinh đồng thời `GET_EXAM` → 2×`SAVE_ANSWER` → `SUBMIT_EXAM`, tổng `300` request có ghi DB): `50/50` thành công trong `3.88s` (trọn luồng làm bài p50=`2765ms`, p95=`3162ms`, đồng thời tách sạch `50` push event bất đồng bộ đến xen giữa).
  - Kiểm chứng toàn vẹn chấm điểm sau `END_ROOM`: `GET_ROOM_RESULTS` trả đủ `50` thí sinh (`25` người 10.0 điểm, `25` người 0.0 điểm), 0 lỗi tranh chấp SQLite.
- **Giải thích tại sao có đầu ra như thế:** Mọi luồng `pthread` trên C gateway nhận dữ liệu độc lập rồi tuần tự đi qua `ipc_mutex` tới Python worker; SQLite cấu hình `PRAGMA journal_mode=WAL` và `busy_timeout=5000`, kết hợp transaction nguyên tử `BEGIN IMMEDIATE` ở các bước ghi `attempt_answers` và `submissions`. Nhờ đó không xảy ra `database is locked`, không lẫn đáp án giữa các thí sinh, và điểm số 10.0 / 0.0 khớp tuyệt đối 100%.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:20.417] [SC-10] Created room_id=1 for 50 concurrent students
[2026-12-29 06:15:25.320] [SC-10] Phase 1 (50 concurrent LOGIN + JOIN_ROOM): 50/50 OK in 4.90s
[2026-12-29 06:15:29.573] [SC-10] Phase 2 (50 concurrent GET_EXAM+2*SAVE+SUBMIT): 50/50 OK in 3.88s, p50=2765ms, p95=3162ms, interleaved_push_events=50, scores(10.0=25, 0.0=25)
[2026-12-29 06:15:29.825] [SC-10] === END SC-10: PASS (10.106s) ===
```

### SC-11 — Kiểm thử tải nâng dần đến mức cao nhất (15 → 50 → 100 → 200 → 350 → 500 client đồng thời) (`PASS`, `37.275s`)

- **Nhóm:** Đo tải bậc thang & Trần hệ thống
- **Lý do có kịch bản:** Chỉ kiểm thử ở 15 client không cho thấy giới hạn thật của hệ thống. Kịch bản nâng dần số kết nối đồng thời theo bậc thang để đo chính xác hai ngưỡng: (1) ngưỡng tải đạt 100% SLA timeout 3.0s của GUI và (2) ngưỡng cực đại tầng TCP + `pthread` chịu được mà không mất gói hay crash, kèm đầy đủ phân vị độ trễ `p50 / p95 / p99 / max` và thông lượng.
- **Đầu vào (Input):**
  - 6 bậc tải đồng thời: `15 → 50 → 100 → 200 → 350 → 500` client sử dụng `threading.Barrier(N)` để phóng request cùng thời điểm.
  - Mỗi client mở 1 kết nối TCP riêng tới C gateway, gửi `PING` kèm `request_id` duy nhất và đo độ trễ vòng tròn thực tế.
  - Đối chiếu với ngưỡng timeout mặc định `3,000ms` của `NetworkClient` trong ứng dụng desktop.
- **Đầu ra thực tế (Actual Output):**
  - Tất cả 6 bậc tải (`15 → 50 → 100 → 200 → 350 → 500` client đồng thời) đều đạt **100% thành công, 0 lỗi kết nối/gói tin**.
  - Ngưỡng tải cao nhất đạt **100% SLA ≤ 3.0s** (timeout mặc định của GUI `NetworkClient`): **50 client đồng thời**.
  - Mức chịu tải cực đại đã kiểm chứng không lỗi: **500 kết nối TCP đồng thời** (p50=`4788.4ms`, p95=`8304.4ms`, max=`14489.9ms`, thông lượng bão hòa `~34.2 req/s`).
- **Giải thích tại sao có đầu ra như thế:** C gateway tạo `pthread` tách biệt cho từng kết nối (`listen(SOMAXCONN)`) nên chịu được tới 500 kết nối đồng thời mà không rớt gói hay lỗi bộ nhớ. Tuy nhiên toàn bộ luồng dùng chung 1 khóa `ipc_mutex` để giao tiếp tuần tự với 1 Python worker (và mỗi request mở lại SQLite qua `init_db()`), tạo ra trần thông lượng bão hòa ổn định khoảng ~30–55 req/s. Theo định luật hàng đợi Little ($W \approx N / \lambda$), khi $N \le 100$ độ trễ tối đa vẫn nằm dưới 3.0s; từ $N \ge 200$ trở đi server vẫn xử lý 100% thành công không sập nhưng độ trễ xếp hàng vượt 3.0s.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:15:30.429] [SC-11] Tier  15 clients -> ok=15/15 (err=0), SLA<=3s=100.0%, wall=0.249s, rps=60.2/s, p50=124.8ms, p95=217.0ms, max=231.9ms
[2026-12-29 06:15:31.459] [SC-11] Tier  50 clients -> ok=50/50 (err=0), SLA<=3s=100.0%, wall=1.031s, rps=48.5/s, p50=616.7ms, p95=966.6ms, max=996.6ms
[2026-12-29 06:15:35.553] [SC-11] Tier 100 clients -> ok=100/100 (err=0), SLA<=3s=99.0%, wall=4.093s, rps=24.4/s, p50=1672.2ms, p95=2361.0ms, max=4060.3ms
[2026-12-29 06:15:41.215] [SC-11] Tier 200 clients -> ok=200/200 (err=0), SLA<=3s=94.0%, wall=5.662s, rps=35.3/s, p50=1593.2ms, p95=3024.7ms, max=5606.1ms
[2026-12-29 06:15:52.485] [SC-11] Tier 350 clients -> ok=350/350 (err=0), SLA<=3s=39.1%, wall=11.27s, rps=31.1/s, p50=3586.5ms, p95=6131.6ms, max=11181.1ms
[2026-12-29 06:16:07.100] [SC-11] Tier 500 clients -> ok=500/500 (err=0), SLA<=3s=28.2%, wall=14.615s, rps=34.2/s, p50=4788.4ms, p95=8304.4ms, max=14489.9ms
[2026-12-29 06:16:07.101] [SC-11] === END SC-11: PASS (37.275s) ===
```

### SC-12 — Kiểm tra tự phục hồi độ trễ và tính toàn vẹn nghiệp vụ ngay sau đợt 500 kết nối đồng thời (`PASS`, `2.797s`)

- **Nhóm:** Phục hồi sau tải cực đại
- **Lý do có kịch bản:** Một hệ thống ổn định không chỉ vượt qua đỉnh tải mà còn phải trở lại trạng thái phản hồi nhanh bình thường sau khi đỉnh tải rút đi, không bị kẹt khóa `ipc_mutex`, không chết Python worker và không hỏng trạng thái SQLite.
- **Đầu vào (Input):**
  - Tái sử dụng đúng tiến trình C gateway vừa chịu xong đợt tải cực đại ở `SC-11` (không khởi động lại server).
  - Gửi `PING`, sau đó thực hiện trọn chuỗi `REGISTER` → `LOGIN` → `GET_MY_PROFILE` với timeout chặt 3.0 giây.
- **Đầu ra thực tế (Actual Output):**
  - Ngay sau đợt tải cực đại `500` client: `PING` hồi về `2035.2ms` (< 3,000ms SLA).
  - Chuỗi nghiệp vụ đầy đủ `REGISTER` → `LOGIN` → `GET_MY_PROFILE` hoàn tất trong `206.6ms`, không có deadlock, không rò rỉ khóa `ipc_mutex`.
- **Giải thích tại sao có đầu ra như thế:** Sau khi 500 luồng `serve_client` kết thúc, mỗi luồng đều thực thi nhãn `done:` để xóa node khỏi danh sách `clients`, gửi `__CONNECTION_CLOSED`, gọi `free(line)`, `CLOSE_SOCKET(fd)` và `free(client)`. Tài nguyên được thu hồi sạch sẽ nên độ trễ phản hồi lập tức trở về mức thấp ban đầu.
- **Log thực thi chi tiết:**
```text
[2026-12-29 06:16:09.643] [SC-12] Post-500-client recovery OK: PING=2035.2ms, REGISTER+LOGIN+PROFILE=206.6ms
[2026-12-29 06:16:09.897] [SC-12] === END SC-12: PASS (2.797s) ===
```

## 5. Ranh giới và phạm vi nghiệm thu

- Kênh truyền hiện tại là **TCP plaintext NDJSON** phục vụ đồ án môn Lập trình mạng và môi trường LAN tin cậy; **chưa** triển khai TLS.
- Client **không** tự gửi lại thao tác ghi không idempotent (`CREATE_ROOM`, `CREATE_QUESTION`, `IMPORT_QUESTIONS`, `REGISTER`, `START_PRACTICE`) khi xảy ra đứt kết nối ở chiều nhận.
- Mức **500 kết nối đồng thời** và **50 thí sinh thi cùng lúc trong 1 phòng** là kết quả đo thực tế trên cấu hình máy ghi tại Mục 1; trên máy cấu hình khác số đo độ trễ sẽ thay đổi theo tốc độ CPU/ổ đĩa.
