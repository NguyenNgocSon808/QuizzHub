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
