# QuizzHub — Hợp đồng giao thức TCP NDJSON

## Lớp truyền tải (Transport)

- Server mặc định lắng nghe trên `0.0.0.0:5050`.
- TCP là dòng byte (byte stream), không có ranh giới gói tin sẵn. Mỗi bản tin là **một JSON object UTF-8 kết thúc bằng đúng một ký tự xuống dòng `\n` (NDJSON)**.
- Giới hạn kích thước request tối đa: **64 KiB**. Giới hạn response tối đa: **8 MiB**.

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
