# Kế hoạch và báo cáo kiểm thử QuizzHub

Mọi kịch bản kiểm thử của QuizzHub chạy trực tiếp qua **C TCP Gateway** (`server/build/quizzhub-server`), **Python Worker** (`server/backend/worker.py`) và **thư viện C client** (`client/native/libquizzhub_transport.so` / `quizzhub_transport.dll`) trên cơ sở dữ liệu SQLite tạm độc lập.

Xem thêm đặc tả giao thức tại [protocol.md](protocol.md) và lược đồ cơ sở dữ liệu tại [database.md](database.md).

## 1. Các nhóm kịch bản kiểm thử

### Nhóm A — Xử lý TCP byte stream và giao thức NDJSON

- Gửi một bản tin `PING` bị cắt thành nhiều lần `send()` nhỏ (phân mảnh TCP) và kiểm tra server ghép đủ trước khi phản hồi.
- Gửi nhiều bản tin NDJSON gộp trong cùng một lần `send()` (dính gói) và kiểm tra thứ tự `request_id` trả về.
- Gửi JSON sai cú pháp hoặc payload vượt quá 64 KiB: xác nhận server trả `BAD_REQUEST`, đặt lại buffer kết nối và tiếp tục phục vụ kết nối hợp lệ khác.
- Kiểm tra client C (`NetworkClient`) đọc response lớn (> 64 KiB, tối đa 8 MiB) và tách push event đến xen giữa quá trình chờ response.

### Nhóm B — Xác thực, phân quyền và bảo mật đăng nhập

- Đăng ký/đăng nhập/đăng xuất qua SQLite; từ chối token thiếu, sai, đã thu hồi hoặc hết hạn với mã `UNAUTHORIZED`.
- **Rate limit đăng nhập**: thử 5 lần đăng nhập sai mật khẩu cho cùng một `username`; lần thứ 6 bị chặn (`UNAUTHORIZED`, `"Too many failed login attempts. Try again later"`) ngay cả khi nhập đúng mật khẩu, đồng thời ghi `LOGIN_RATE_LIMITED` vào bảng `activity_logs`. Giới hạn theo IP áp dụng mức 20 lần/60 giây.
- **Kiểm soát quyền truy cập**: `STUDENT` không thể gọi `START_ROOM` / `END_ROOM` / `CREATE_ROOM` / API ngân hàng câu hỏi (`FORBIDDEN`); chủ phòng chỉ thao tác trên đúng phòng mình sở hữu; thí sinh ngoài phòng bị từ chối `GET_ROOM_LOBBY`, `GET_EXAM`, `GET_ROOM_RESULTS`.
- Không lộ `password_hash`, token phiên rõ trong DB/log và không lộ `correct_option_id` / `correct_option_snapshot` khi bài thi đang diễn ra.

### Nhóm C — Reconnect, timeout, heartbeat và ổn định hệ thống

- **Khôi phục bài thi (`GET_MY_ACTIVE_EXAM`)**: yêu cầu không có token trả `UNAUTHORIZED`; phiên hợp lệ chưa làm bài trả `active_exam: null`; sau khi đóng socket cũ và kết nối lại bằng socket TCP mới với cùng session token, `GET_MY_ACTIVE_EXAM` trả đúng `room_id`, `remaining_seconds`, bộ câu hỏi snapshot không lộ đáp án đúng và danh sách `saved_answers`.
- **Tự động reconnect an toàn ở client**: khi server đóng socket nhàn rỗi, `NetworkClient` tự mở kết nối mới tối đa 1 lần cho lỗi gửi và các request idempotent (`LIST_ROOMS`, `PING`, `GET_*`, `SAVE_ANSWER`, ...), nhưng **không** gửi lại request có tác dụng phụ (ví dụ `CREATE_ROOM`) khi lỗi xảy ra ở chiều nhận.
- **Idle timeout ở C gateway**: thiết lập `QUIZZHUB_IDLE_TIMEOUT_SEC=1`, mở kết nối không gửi dữ liệu và xác nhận server tự đóng socket sau khoảng 1 giây.
- **Worker không khả dụng**: trỏ `QUIZZHUB_DB_PATH` tới một thư mục (SQLite không thể mở), xác nhận gateway không treo/crash mà trả ngay `INTERNAL_ERROR` cho cả request đầu tiên và các request tiếp theo.
- **Giao diện khôi phục bài thi**: kiểm thử offscreen PySide6 xác nhận vào trang Tổng quan sẽ gọi `GET_MY_ACTIVE_EXAM`, hiển thị banner màu hổ phách với số câu đã lưu, bấm "Tiếp tục làm bài" gửi `GET_EXAM(room_id)`, và sau khi nộp bài banner tự ẩn.

### Nhóm D — Nhiều client đồng thời, tải cực đại và kiểm thử hồi quy toàn hệ thống

- **Bộ kiểm thử tổng hợp T07 (`scripts/run_t07_test_suite.py`)**: gom 12 kịch bản hệ thống (`SC-01` → `SC-12`) gồm framing TCP, rate limit 5 lần/username + 20 lần/IP, phân quyền & chống tự đăng ký `ADMIN`, khôi phục phiên thi sau ngắt socket, reconnect an toàn không replay lệnh ghi, idle timeout 1 giây, worker lỗi trả `INTERNAL_ERROR`, GUI PySide6 offscreen, **phòng thi 50 thí sinh đồng thời**, **đo tải bậc thang 15 → 50 → 100 → 200 → 350 → 500 client đồng thời** và kiểm tra tự phục hồi sau cực đại. Báo cáo đầy đủ kèm giải thích và log từng bước lưu tại [t07-test-report.md](t07-test-report.md) và [t07-test-execution.log](t07-test-execution.log).
- **Kiểm thử đồng thời trong `unittest`**: `test_reliability.py` kiểm chứng 15 client song song, rate limit IP (20 lần/60s) và phòng thi 20 thí sinh đồng thời.
- **Demo nhanh 3 client**: chạy `scripts/run_three_clients.sh` (Linux/WSL) để build server và gửi 3 request `PING` qua `client/ping_client.py`.
- **Hồi quy nghiệp vụ**: vòng đời phòng thi, push event TCP (`EVENT_PARTICIPANT_JOINED`, `EVENT_ROOM_STARTED`, `EVENT_EXAM_AUTO_SUBMITTED`, `EVENT_ROOM_ENDED`), auto-submit khi hết giờ, chế độ luyện tập, lịch sử & thống kê snapshot, import/export CSV ngân hàng câu hỏi, cập nhật hồ sơ và giao diện PySide6 offscreen.

## 2. Ranh giới và giới hạn hiện tại

- Kết quả đo tải thực tế trên cấu hình máy kiểm thử (xem [t07-test-report.md](t07-test-report.md)) cho thấy tầng TCP đa luồng (`pthread`) tiếp nhận ổn định **tới 500 kết nối đồng thời không lỗi (0% error)** và **50 thí sinh thi đồng thời trong cùng 1 phòng thi** chấm điểm chính xác 100%; nút thắt thông lượng nằm ở khóa tuần tự `ipc_mutex` vào 1 Python worker (~30–60 req/s), nên độ trễ bắt đầu vượt timeout mặc định 3.0s của GUI ở khoảng ~100 client đồng thời.
- Kênh truyền TCP đang ở dạng **plaintext NDJSON** phục vụ đồ án và mạng LAN tin cậy; **chưa** triển khai TLS hay mã hóa tầng vận chuyển ở mức production.
- Client không tự động replay các thao tác ghi không idempotent khi trạng thái phản hồi từ server không chắc chắn, tránh phát sinh phòng/câu hỏi trùng lặp.

## 3. Lệnh chạy kiểm thử

### Linux / WSL / macOS

```bash
make clean && make && make test
QT_QPA_PLATFORM=offscreen python3 -m pytest client/tests -v
python3 scripts/run_t07_test_suite.py
bash scripts/run_three_clients.sh
```

Chạy riêng từng kiểm thử T07:

```bash
python3 -m unittest discover -s server/tests -p 'test_reliability.py' -v
python3 -m unittest discover -s server/tests -p 'test_gateway_worker_failure.py' -v
QT_QPA_PLATFORM=offscreen python3 -m pytest client/tests/test_reconnect_and_resume.py -v
python3 scripts/run_t07_test_suite.py
```

### Windows (MinGW64 + PowerShell)

```powershell
mingw32-make clean; mingw32-make all; mingw32-make test
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest client/tests -v
python scripts/run_t07_test_suite.py
```

## 4. Kết quả chạy thực tế và cấu hình môi trường

### Cấu hình máy kiểm thử

- **Hệ điều hành:** Microsoft Windows 11 Home Single Language
- **CPU:** 11th Gen Intel(R) Core(TM) i7-11800H @ 2.30GHz
- **RAM:** 16 GB (15.7 GB khả dụng)
- **Trình biên dịch C:** `gcc.exe (Rev2, Built by MSYS2 project) 14.2.0` (`-std=c99 -Wall -Wextra -Werror -pedantic -O2 -pthread`)
- **Python / Test runner:** Python 3.13.7, `unittest`, `pytest 8.4.2`, `PySide6` (`QT_QPA_PLATFORM=offscreen`)

### Kết quả kiểm thử đã xác nhận

| Hạng mục | Lệnh chạy | Kết quả |
|---|---|---|
| Biên dịch sạch C gateway & C transport | `mingw32-make clean; mingw32-make all` | **PASS** — 0 cảnh báo (`quizzhub-server.exe`, `quizzhub_transport.dll`) |
| Toàn bộ bộ test phía server | `mingw32-make test` | **33/33 PASS** (35.92s) |
| Kiểm thử độ tin cậy & bảo mật T07 | `test_reliability.py` (6 test) + `test_gateway_worker_failure.py` (1 test) | **7/7 PASS** (rate limit, `GET_MY_ACTIVE_EXAM`, 15 client đồng thời, idle timeout 1s, worker lỗi trả `INTERNAL_ERROR`) |
| Kiểm thử độc lập khôi phục phiên | `python -m unittest discover -s server/tests -p 'test_reliability.py' -k 'test_04_session_reconnect_get_my_active_exam' -v` | **1/1 PASS** (1.61s) |
| Toàn bộ bộ test phía client & GUI offscreen | `QT_QPA_PLATFORM=offscreen python -m pytest client/tests -v` | **16/16 PASS** (20.82s), gồm 3/3 test reconnect an toàn & banner khôi phục bài thi |
| CLI ping bằng Python chuẩn | `python client/ping_client.py --help` | **PASS** — hoạt động độc lập không phụ thuộc PySide6 |
