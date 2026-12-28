# QuizzHub

Ứng dụng thi trắc nghiệm trực tuyến theo kiến trúc Client–Server qua TCP Socket (NDJSON).

## Kiến trúc tổng quan

```text
PySide6 Desktop Client
  -> NetworkClient (Python)
  -> ctypes -> client/native/transport.c (TCP C client)
  -> TCP 0.0.0.0:5050 (NDJSON byte stream)
  -> server/src/gateway.c (C99 POSIX/Winsock concurrent TCP server)
  -> pipe stdin/stdout (4-byte big-endian length-prefixed IPC)
  -> server/backend/worker.py -> app.py -> SQLite (server/data/exam.db)
```

- **Tầng mạng (C99):** `server/src/gateway.c` quản lý TCP socket, đa luồng phục vụ nhiều client, framing NDJSON và giao tiếp IPC với backend Python; `client/native/transport.c` cung cấp thư viện kết nối TCP cho client.
- **Tầng nghiệp vụ & lưu trữ (Python 3 + SQLite3):** `server/backend/` xử lý JSON, xác thực, phân quyền, ngân hàng câu hỏi, phòng thi, luyện tập, chấm điểm, timer và thống kê.
- **Tài liệu kỹ thuật:**
  - [Hợp đồng giao thức TCP NDJSON](docs/protocol.md)
  - [Cấu trúc cơ sở dữ liệu SQLite](docs/database.md)

## Yêu cầu môi trường

### Ubuntu / Linux
```bash
sudo apt update
sudo apt install -y build-essential python3 python3-venv
```

### Windows
- MinGW-w64 (`gcc`, `mingw32-make`)
- Python 3.10+

## Hướng dẫn chạy chương trình

Mở terminal tại thư mục `QuizzHub` (nơi có `Makefile` và `main.py`). Khởi động server trước, sau đó mở terminal khác để chạy client.

### Windows (PowerShell)

**1. Kiểm tra công cụ và cài thư viện Python**

```powershell
python --version
gcc --version
mingw32-make --version
python -m pip install -r requirements.txt
```

Nếu PowerShell chưa nhận `gcc` hoặc `mingw32-make`, thêm thư mục `bin` của MinGW-w64 vào `PATH` và mở lại terminal.

**2. Build và chuẩn bị dữ liệu mẫu**

```powershell
mingw32-make
python scripts/seed_db.py
```

**3. Khởi động server**

```powershell
mingw32-make run
```

Giữ terminal server mở trong suốt quá trình sử dụng.

**4. Chạy client trong terminal khác tại thư mục `QuizzHub`**

```powershell
python main.py
```

### Ubuntu / Linux

**1. Cài công cụ và tạo môi trường Python**

```bash
sudo apt update
sudo apt install -y build-essential python3 python3-venv
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

**2. Build và chuẩn bị dữ liệu mẫu**

```bash
make
python3 scripts/seed_db.py
```

**3. Khởi động server**

```bash
make run
```

**4. Chạy client trong terminal khác tại thư mục `QuizzHub`**

```bash
source .venv/bin/activate
python3 main.py
```

Client PySide6 cần môi trường hỗ trợ cửa sổ đồ họa, ví dụ Ubuntu Desktop hoặc WSL có hỗ trợ GUI.

### Dữ liệu và kết nối

- Server mặc định lắng nghe cổng `5050`. Client trên cùng máy kết nối tại `127.0.0.1:5050`.
- SQLite mặc định lưu dữ liệu trong `server/data/exam.db`. Script `seed_db.py` thêm 30 câu hỏi mẫu, khởi tạo tài khoản quản trị mặc định (`admin` / `Admin123456`, tùy chỉnh bằng `--admin-username` / `--admin-password`) và bảo toàn dữ liệu hiện có.
- Màn hình đăng ký chỉ cho phép tạo tài khoản vai trò `STUDENT` (Thí sinh) hoặc `HOST` (Chủ phòng); không cho phép tự đăng ký `ADMIN`. Để thử nhiều người thi cùng lúc, mở thêm terminal và chạy client cho mỗi người.
- Nếu client chạy trên máy khác trong cùng mạng LAN, nhập địa chỉ IP của máy chạy server và cổng `5050` trên màn hình kết nối.

Nếu muốn đổi cổng server, chạy `mingw32-make run PORT=5051` (Windows) hoặc `make run PORT=5051` (Ubuntu), rồi đặt cổng tương ứng trong client. Cũng có thể cấu hình endpoint bằng biến môi trường trước khi mở client.

Windows:

```powershell
$env:QUIZZHUB_HOST = "127.0.0.1"
$env:QUIZZHUB_PORT = "5051"
python main.py
```

Ubuntu:

```bash
QUIZZHUB_HOST=127.0.0.1 QUIZZHUB_PORT=5051 python3 main.py
```

### Nhập câu hỏi từ Turso (tùy chọn)

Tạo `.env` theo `.env.example` và điền `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` trên máy chạy server. File `.env` chứa thông tin kết nối riêng và được Git bỏ qua.

Windows:

```powershell
python -m pip install -r scripts/requirements-turso.txt
python scripts/turso_sync.py
```

Ubuntu (sau khi kích hoạt `.venv`):

```bash
python3 -m pip install -r scripts/requirements-turso.txt
python3 scripts/turso_sync.py
```

Công cụ này đọc câu hỏi từ Turso và nhập vào SQLite. Ứng dụng tiếp tục sử dụng SQLite khi chạy.

### Chạy kiểm thử

Windows:

```powershell
mingw32-make test
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest client/tests -q
Remove-Item Env:QT_QPA_PLATFORM
```

Ubuntu (sau khi kích hoạt `.venv`):

```bash
make test
QT_QPA_PLATFORM=offscreen python3 -m pytest client/tests -q
```

## Cấu trúc thư mục

```text
QuizzHub/
├── server/
│   ├── src/              # Mã nguồn C99 TCP gateway
│   ├── backend/          # Backend Python và quản lý SQLite
│   ├── migrations/       # SQLite schema migrations (001–005)
│   ├── data/             # File exam.db runtime (gitignored)
│   └── tests/            # Kiểm thử tích hợp server
├── client/
│   ├── native/           # Thư viện C TCP transport phía client
│   ├── app/              # Ứng dụng desktop PySide6
│   └── tests/            # Kiểm thử phía client
├── docs/                 # Đặc tả giao thức và cơ sở dữ liệu
└── Makefile
```
