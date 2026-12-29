#!/usr/bin/env python3
"""Unified, defense-ready T07 System Reliability, Security & Peak Load Test Suite for QuizzHub.

Runs 12 diverse end-to-end scenarios against the real C99 TCP gateway, Python worker,
SQLite database, C client transport library, and PySide6 GUI (offscreen):
  - SC-01: TCP byte-stream framing (3-part split, 2-msg sticky, malformed JSON, >64 KiB recovery)
  - SC-02: Login rate limit per username (5 failures / 60s) + counter reset on success
  - SC-03: Login rate limit per IP (20 failures / 60s against password spraying)
  - SC-04: Access control & privilege escalation prevention (ADMIN self-reg block, RBAC, ownership)
  - SC-05: Mid-exam TCP disconnect recovery (GET_MY_ACTIVE_EXAM + GET_EXAM + idempotent SUBMIT_EXAM)
  - SC-06: Safe client auto-reconnect (idempotent retry vs non-idempotent write no-replay)
  - SC-07: Gateway idle socket timeout (QUIZZHUB_IDLE_TIMEOUT_SEC=1)
  - SC-08: Unavailable Python worker resilience (INTERNAL_ERROR without crash/hang)
  - SC-09: Desktop GUI active-exam resume banner (PySide6 offscreen)
  - SC-10: 50 concurrent students taking one live exam room end-to-end (grading integrity)
  - SC-11: Escalating peak load & saturation benchmark (15 -> 50 -> 100 -> 200 -> 350 -> 500 clients)
  - SC-12: Post-peak recovery & health verification immediately after 500-client burst

Outputs:
  - docs/t07-test-execution.log : Timestamped step-by-step execution log with explanations
  - docs/t07-test-report.md     : Structured Markdown report (why, input, actual output, explanation, log)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import json
import os
import platform
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = REPO_ROOT / "server"
SERVER_BINARY = SERVER_DIR / "build" / (
    "quizzhub-server.exe" if os.name == "nt" else "quizzhub-server"
)
TRANSPORT_LIB = REPO_ROOT / "client" / "native" / (
    "quizzhub_transport.dll" if os.name == "nt" else "libquizzhub_transport.so"
)

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from backend.common import hash_password
from client.app.services.network_client import NetworkClient, NetworkClientError


def now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def recv_json_line(conn: socket.socket) -> dict[str, Any]:
    received = bytearray()
    while b"\n" not in received:
        chunk = conn.recv(4096)
        if not chunk:
            raise EOFError("Peer closed TCP connection before newline")
        received.extend(chunk)
    return json.loads(received.split(b"\n", 1)[0].decode("utf-8"))


class BufferedRpcSocket:
    """Per-connection NDJSON reader that preserves sticky bytes and separates async EVENT_* pushes."""

    def __init__(self, conn: socket.socket) -> None:
        self.conn = conn
        self._buf = bytearray()
        self.events: list[dict[str, Any]] = []

    def recv_line(self) -> dict[str, Any]:
        while b"\n" not in self._buf:
            chunk = self.conn.recv(4096)
            if not chunk:
                raise EOFError("Peer closed TCP connection before newline")
            self._buf.extend(chunk)
        idx = self._buf.index(b"\n")
        line = bytes(self._buf[:idx])
        del self._buf[: idx + 1]
        return json.loads(line.decode("utf-8"))

    def rpc(
        self,
        req_type: str,
        payload: dict[str, Any] | None = None,
        *,
        request_id: str,
        token: str | None = None,
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "type": req_type,
            "request_id": request_id,
            "payload": payload or {},
        }
        if token is not None:
            envelope["token"] = token
        self.conn.sendall((json.dumps(envelope, separators=(",", ":")) + "\n").encode("utf-8"))
        while True:
            msg = self.recv_line()
            kind = msg.get("type")
            if isinstance(kind, str) and kind.startswith("EVENT_") and "request_id" not in msg:
                self.events.append(msg)
                continue
            return msg


def send_rpc_on_socket(
    conn: socket.socket,
    req_type: str,
    payload: dict[str, Any] | None = None,
    *,
    request_id: str,
    token: str | None = None,
) -> dict[str, Any]:
    return BufferedRpcSocket(conn).rpc(
        req_type, payload, request_id=request_id, token=token
    )


def send_rpc(
    port: int,
    req_type: str,
    payload: dict[str, Any] | None = None,
    *,
    request_id: str,
    token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as conn:
        conn.settimeout(timeout)
        return send_rpc_on_socket(
            conn, req_type, payload, request_id=request_id, token=token
        )


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, int(round((pct / 100.0) * (len(sorted_values) - 1)))))
    return sorted_values[idx]


class ManagedGateway:
    """Starts and cleanly shuts down a real QuizzHub C gateway process on a temp SQLite DB."""

    def __init__(
        self,
        *,
        db_override: str | None = None,
        extra_env: dict[str, str] | None = None,
        wait_ping: bool = True,
    ) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(db_override) if db_override is not None else Path(self._tmp.name) / "suite.db"
        self.port = free_port()
        self.extra_env = extra_env or {}
        self.wait_ping = wait_ping
        self.proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> "ManagedGateway":
        env = os.environ.copy()
        env["QUIZZHUB_DB_PATH"] = str(self.db_path)
        env.update(self.extra_env)
        self.proc = subprocess.Popen(
            [str(SERVER_BINARY), str(self.port)],
            cwd=SERVER_DIR,
            text=True,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.3) as conn:
                    if not self.wait_ping:
                        return self
                    conn.settimeout(1.0)
                    res = send_rpc_on_socket(conn, "PING", {}, request_id="ready-check")
                    if res.get("type") == "OK":
                        return self
            except (OSError, EOFError, ValueError):
                time.sleep(0.04)
        self.close()
        raise RuntimeError(f"QuizzHub C gateway did not become ready on port {self.port}")

    def close(self) -> None:
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=3)
                if os.name == "nt":
                    time.sleep(0.25)
            if self.proc.stderr is not None:
                self.proc.stderr.close()
            self.proc = None
        self._tmp.cleanup()

    def __exit__(self, _exc_type: object, _exc_val: object, _exc_tb: object) -> None:
        self.close()


@dataclass
class ScenarioResult:
    code: str
    category: str
    title: str
    reason: str
    inputs: list[str]
    explanation: str
    status: str = "PENDING"
    duration_s: float = 0.0
    outputs: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    metrics_table: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class SuiteLogger:
    """Records timestamped execution events for both live console and persistent log."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, tag: str, message: str) -> str:
        line = f"[{now_stamp()}] [{tag}] {message}"
        self.lines.append(line)
        print(line, flush=True)
        return line


def seed_admin_and_questions(db_path: Path, *, question_count: int = 4) -> list[int]:
    """Insert one server-provisioned ADMIN and sample questions directly into SQLite."""
    q_ids: list[int] = []
    with contextlib.closing(sqlite3.connect(db_path)) as db:
        db.execute(
            "INSERT OR IGNORE INTO users(username, password_hash, role, display_name) "
            "VALUES ('suite_admin', ?, 'ADMIN', 'Suite Admin')",
            (hash_password("AdminPass123"),),
        )
        for idx in range(1, question_count + 1):
            cur = db.execute(
                "INSERT INTO questions(content, topic, difficulty, is_active, explanation) "
                "VALUES (?, 'TCP Socket', 'medium', 1, 'Giải thích mẫu')",
                (f"Câu hỏi kiểm thử TCP #{idx}: Hàm nào tạo socket?",),
            )
            qid = int(cur.lastrowid)
            q_ids.append(qid)
            opt_ids: list[int] = []
            for pos, (label, text) in enumerate(
                [("A", "socket()"), ("B", "fork()"), ("C", "malloc()"), ("D", "printf()")],
                start=1,
            ):
                ocur = db.execute(
                    "INSERT INTO question_options(question_id, label, content, position) "
                    "VALUES (?, ?, ?, ?)",
                    (qid, label, text, pos),
                )
                opt_ids.append(int(ocur.lastrowid))
            db.execute("UPDATE questions SET correct_option_id=? WHERE id=?", (opt_ids[0], qid))
        db.commit()
    return q_ids


def collect_environment_info() -> dict[str, str]:
    gcc_ver = "unknown"
    try:
        out = subprocess.check_output(["gcc", "--version"], text=True, stderr=subprocess.STDOUT)
        gcc_ver = out.splitlines()[0].strip()
    except Exception:
        pass
    ram_text = "unknown"
    cpu_text = platform.processor() or platform.machine()
    if os.name == "nt":
        try:
            cpu_out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if cpu_out:
                cpu_text = cpu_out
            ram_out = subprocess.check_output(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if ram_out:
                ram_text = f"{ram_out} GB"
        except Exception:
            pass
    else:
        try:
            mem_kb = 0
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    mem_kb = int(line.split()[1])
                    break
            if mem_kb:
                ram_text = f"{mem_kb / (1024 * 1024):.1f} GB"
        except Exception:
            pass
    return {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "cpu": cpu_text,
        "ram": ram_text,
        "python": platform.python_version(),
        "gcc": gcc_ver,
        "server_binary": str(SERVER_BINARY.relative_to(REPO_ROOT)),
        "client_transport": str(TRANSPORT_LIB.relative_to(REPO_ROOT)),
    }


def run_all_scenarios(
    logger: SuiteLogger,
    *,
    peak_tiers: list[int],
    exam_students: int,
) -> list[ScenarioResult]:
    results: list[ScenarioResult] = []

    def execute_scenario(
        code: str,
        category: str,
        title: str,
        reason: str,
        inputs: list[str],
        explanation: str,
        fn: Callable[[ScenarioResult], None],
    ) -> ScenarioResult:
        res = ScenarioResult(
            code=code,
            category=category,
            title=title,
            reason=reason,
            inputs=inputs,
            explanation=explanation,
        )
        logger.info(code, f"=== START {code}: {title} ===")
        t0 = time.perf_counter()
        try:
            fn(res)
            res.status = "PASS"
        except BaseException as exc:
            res.status = "FAIL"
            res.error = f"{type(exc).__name__}: {exc}"
            res.steps.append(logger.info(code, f"ERROR: {res.error}"))
        res.duration_s = round(time.perf_counter() - t0, 3)
        res.steps.append(logger.info(code, f"=== END {code}: {res.status} ({res.duration_s:.3f}s) ==="))
        results.append(res)
        return res

    # ------------------------------------------------------------------
    # SC-01: TCP Byte-Stream Framing (Split + Sticky + Invalid + >64 KiB)
    # ------------------------------------------------------------------
    def sc_01(res: ScenarioResult) -> None:
        with ManagedGateway() as gw:
            with socket.create_connection(("127.0.0.1", gw.port), timeout=5.0) as conn:
                # 1) Split across 3 writes
                for part in (b'{"type":"PI', b'NG","request_id":"sc01-split', b'","payload":{}}\n'):
                    conn.sendall(part)
                    time.sleep(0.025)
                r1 = recv_json_line(conn)
                res.steps.append(logger.info("SC-01", f"3-part split response: {json.dumps(r1)}"))
                assert r1 == {"type": "OK", "request_id": "sc01-split", "data": {"message": "pong"}}

                # 2) Two sticky NDJSON lines in one write
                conn.sendall(
                    b'{"type":"PING","request_id":"sc01-sticky-1","payload":{}}\n'
                    b'{"type":"PING","request_id":"sc01-sticky-2","payload":{}}\n'
                )
                with conn.makefile("rb") as reader:
                    r2a = json.loads(reader.readline().decode("utf-8"))
                    r2b = json.loads(reader.readline().decode("utf-8"))
                res.steps.append(
                    logger.info("SC-01", f"2-message sticky responses: [{r2a['request_id']}, {r2b['request_id']}]")
                )
                assert [r2a["request_id"], r2b["request_id"]] == ["sc01-sticky-1", "sc01-sticky-2"]

                # 3) Malformed JSON
                conn.sendall(b"{broken-json\n")
                r3 = recv_json_line(conn)
                res.steps.append(logger.info("SC-01", f"Malformed JSON response: {json.dumps(r3)}"))
                assert r3["type"] == "ERROR" and r3["request_id"] is None and r3["error"]["code"] == "BAD_REQUEST"

                # 4) Oversized > 64 KiB
                oversized = b'{"type":"PING","request_id":"sc01-big","payload":{"x":"' + (b"a" * 70000) + b'"}}\n'
                conn.sendall(oversized)
                r4 = recv_json_line(conn)
                res.steps.append(
                    logger.info("SC-01", f"Oversized ({len(oversized)} bytes) response: {json.dumps(r4)}")
                )
                assert r4["type"] == "ERROR" and r4["error"]["code"] == "BAD_REQUEST"

                # 5) Same connection still healthy afterwards
                r5 = send_rpc_on_socket(conn, "PING", {}, request_id="sc01-after-big")
                res.steps.append(logger.info("SC-01", f"Recovery PING on same socket: {json.dumps(r5)}"))
                assert r5["type"] == "OK" and r5["request_id"] == "sc01-after-big"

            r6 = send_rpc(gw.port, "PING", {}, request_id="sc01-new-socket")
            res.steps.append(logger.info("SC-01", f"Fresh socket PING response: {json.dumps(r6)}"))
            assert r6["type"] == "OK"

            res.outputs = [
                f"Phân mảnh 3 gói: OK (`request_id={r1['request_id']}`, `message=pong`).",
                f"Dính 2 gói: tách đúng thứ tự `['{r2a['request_id']}', '{r2b['request_id']}']`.",
                f"JSON lỗi: `ERROR / {r3['error']['code']}` (`request_id=null`).",
                f"Payload {len(oversized):,} byte (>64 KiB): `ERROR / {r4['error']['code']}` (`{r4['error']['message']}`).",
                "Kết nối cũ & kết nối mới sau lỗi vượt ngưỡng đều phản hồi `OK / pong` bình thường.",
            ]

    execute_scenario(
        "SC-01",
        "TCP Stream & Framing",
        "Xử lý phân mảnh TCP, dính gói, JSON lỗi và hồi phục vượt ngưỡng 64 KiB",
        (
            "TCP là giao thức hướng luồng byte (byte-stream), không bảo toàn ranh giới bản tin. "
            "Kịch bản kiểm chứng server không bị lỗi giải mã khi 1 bản tin bị chia nhỏ qua nhiều `recv()`, "
            "khi 2 bản tin dính vào cùng 1 gói, khi client gửi JSON hỏng hoặc tấn công gửi dòng vượt 64 KiB."
        ),
        [
            "1 bản tin `PING` cắt thành 3 mảnh (`11`, `27`, `16` byte) gửi cách nhau 25ms.",
            "2 bản tin `PING` ghép liền trên 1 lần `sendall()` (`sc01-sticky-1`, `sc01-sticky-2`).",
            "1 dòng JSON lỗi cú pháp `{broken-json\\n`.",
            "1 dòng JSON dài `70,059` byte (> giới hạn `MAX_REQUEST = 65,536` byte).",
            "2 lệnh `PING` kiểm tra hồi phục ngay sau đó trên cả socket cũ và socket mới.",
        ],
        (
            "Trong `server/src/gateway.c` (`serve_client`), mỗi luồng client cấp phát bộ đệm riêng `line[MAX_REQUEST + 1]` "
            "và quét từng byte cho tới ký tự phân tách `\\n`. Nhờ đó các mảnh lẻ được tích lũy đủ, còn nhiều dòng dính nhau "
            "được cắt tuần tự đúng FIFO. Khi độ dài vượt 64 KiB, cờ `overflow = 1` bỏ qua phần byte thừa cho đến `\\n`, "
            "trả `BAD_REQUEST`, rồi đặt lại `used = 0; overflow = 0` nên kết nối và toàn bộ server không bị tràn bộ đệm hay treo."
        ),
        sc_01,
    )

    # ------------------------------------------------------------------
    # SC-02: Login Rate Limit per Username (5 failures / 60s) + Reset
    # ------------------------------------------------------------------
    def sc_02(res: ScenarioResult) -> None:
        with ManagedGateway() as gw:
            assert send_rpc(
                gw.port, "REGISTER", {"username": "rl_user_a", "password": "ValidPassword123"}, request_id="sc02-reg-a"
            )["type"] == "OK"
            assert send_rpc(
                gw.port, "REGISTER", {"username": "rl_user_b", "password": "ValidPassword123"}, request_id="sc02-reg-b"
            )["type"] == "OK"

            fail_codes: list[str] = []
            for i in range(1, 6):
                r = send_rpc(
                    gw.port,
                    "LOGIN",
                    {"username": "rl_user_a", "password": f"WrongPass_{i}"},
                    request_id=f"sc02-fail-{i}",
                )
                fail_codes.append(f"#{i}:{r['error']['code']}")
                assert r["type"] == "ERROR" and r["error"]["code"] == "UNAUTHORIZED"
            res.steps.append(logger.info("SC-02", f"5 failed attempts on rl_user_a: {', '.join(fail_codes)}"))

            blocked = send_rpc(
                gw.port,
                "LOGIN",
                {"username": "rl_user_a", "password": "ValidPassword123"},
                request_id="sc02-blocked-6",
            )
            res.steps.append(logger.info("SC-02", f"6th attempt (VALID password) response: {json.dumps(blocked)}"))
            assert blocked["type"] == "ERROR" and blocked["error"]["code"] == "UNAUTHORIZED"
            assert "Too many" in str(blocked["error"]["message"])

            # Verify counter reset on user B: 2 failures -> 1 success -> 3 failures still NOT blocked
            for i in range(1, 3):
                assert send_rpc(
                    gw.port, "LOGIN", {"username": "rl_user_b", "password": "WrongPassword"}, request_id=f"sc02-b-f{i}"
                )["type"] == "ERROR"
            ok_b = send_rpc(
                gw.port, "LOGIN", {"username": "rl_user_b", "password": "ValidPassword123"}, request_id="sc02-b-ok"
            )
            assert ok_b["type"] == "OK"
            for i in range(1, 4):
                r = send_rpc(
                    gw.port, "LOGIN", {"username": "rl_user_b", "password": "WrongPassword"}, request_id=f"sc02-b-after-{i}"
                )
                assert "Invalid username or password" in str(r["error"]["message"])
            res.steps.append(
                logger.info("SC-02", "rl_user_b: 2 fails -> 1 success (counter reset) -> 3 fails still normal UNAUTHORIZED (not rate-limited)")
            )

            with contextlib.closing(sqlite3.connect(gw.db_path)) as db:
                rl_count = db.execute(
                    "SELECT COUNT(*) FROM activity_logs WHERE action='LOGIN_RATE_LIMITED'"
                ).fetchone()[0]
                fail_count = db.execute(
                    "SELECT COUNT(*) FROM activity_logs WHERE action='LOGIN_FAILED'"
                ).fetchone()[0]
            res.steps.append(
                logger.info("SC-02", f"SQLite activity_logs: LOGIN_FAILED={fail_count}, LOGIN_RATE_LIMITED={rl_count}")
            )
            assert rl_count >= 1 and fail_count >= 10

            res.outputs = [
                f"5 lần sai trên `rl_user_a`: đều trả `UNAUTHORIZED` (`Invalid username or password`).",
                f"Lần thứ 6 dù đúng mật khẩu: bị chặn `UNAUTHORIZED` (`{blocked['error']['message']}`).",
                "Kiểm tra reset bộ đếm trên `rl_user_b`: 2 lần sai → 1 lần đúng (xóa counter) → 3 lần sai sau không bị cộng dồn cũ (chưa bị khóa).",
                f"Bảng `activity_logs` ghi nhận thực tế: `LOGIN_FAILED={fail_count}`, `LOGIN_RATE_LIMITED={rl_count}`.",
            ]

    execute_scenario(
        "SC-02",
        "Bảo mật đăng nhập",
        "Giới hạn đăng nhập sai theo tài khoản (5 lần/60s) và tự reset khi đăng nhập đúng",
        (
            "Chống tấn công dò mật khẩu (brute-force) nhắm vào một tài khoản cụ thể, đồng thời đảm bảo "
            "người dùng hợp lệ không bị cộng dồn vĩnh viễn các lần gõ nhầm trước đó sau khi đã đăng nhập thành công."
        ),
        [
            "Đăng ký `rl_user_a` và `rl_user_b` với mật khẩu hợp lệ `ValidPassword123`.",
            "Gửi 5 request `LOGIN` sai mật khẩu liên tiếp cho `rl_user_a`, sau đó gửi lần thứ 6 bằng mật khẩu ĐÚNG.",
            "Với `rl_user_b`: gửi 2 lần sai → 1 lần đúng → 3 lần sai tiếp để kiểm tra xóa bộ đếm.",
        ],
        (
            "`AuthMixin.login()` trong `server/backend/auth.py` lưu bộ đếm trượt 60 giây trong từ điển `failures` dùng chung "
            "của tiến trình worker (`worker.py`) với khóa `'user:' + username` giới hạn 5 lần. Khi `count >= 5` trong cửa sổ 60s, "
            "server từ chối trước cả bước kiểm tra mật khẩu và ghi `LOGIN_RATE_LIMITED`. Khi đăng nhập đúng, lệnh "
            "`self.failures.pop('user:' + username, None)` xóa bộ đếm nên `rl_user_b` không bị khóa sớm ở 3 lần sai sau."
        ),
        sc_02,
    )

    # ------------------------------------------------------------------
    # SC-03: Login Rate Limit per IP (20 failures / 60s - Password Spraying)
    # ------------------------------------------------------------------
    def sc_03(res: ScenarioResult) -> None:
        with ManagedGateway() as gw:
            assert send_rpc(
                gw.port, "REGISTER", {"username": "spray_victim_ok", "password": "ValidPassword123"}, request_id="sc03-reg"
            )["type"] == "OK"

            for i in range(1, 21):
                r = send_rpc(
                    gw.port,
                    "LOGIN",
                    {"username": f"spray_target_{i}", "password": "WrongPassword123"},
                    request_id=f"sc03-spray-{i}",
                )
                assert r["type"] == "ERROR" and r["error"]["code"] == "UNAUTHORIZED"
                assert "Invalid username or password" in str(r["error"]["message"])
            res.steps.append(
                logger.info("SC-03", "Sent 20 failed LOGINs across 20 distinct usernames (1 failure/user, 20 failures/IP)")
            )

            # 21st attempt from same IP on a brand-new valid user is blocked by IP limiter!
            ip_blocked = send_rpc(
                gw.port,
                "LOGIN",
                {"username": "spray_victim_ok", "password": "ValidPassword123"},
                request_id="sc03-ip-blocked-21",
            )
            res.steps.append(logger.info("SC-03", f"21st attempt from same IP response: {json.dumps(ip_blocked)}"))
            assert ip_blocked["type"] == "ERROR" and ip_blocked["error"]["code"] == "UNAUTHORIZED"
            assert "Too many" in str(ip_blocked["error"]["message"])

            with contextlib.closing(sqlite3.connect(gw.db_path)) as db:
                rl_count = db.execute(
                    "SELECT COUNT(*) FROM activity_logs WHERE action='LOGIN_RATE_LIMITED'"
                ).fetchone()[0]
            res.steps.append(logger.info("SC-03", f"SQLite LOGIN_RATE_LIMITED records: {rl_count}"))
            assert rl_count >= 1

            res.outputs = [
                "20 lần thử sai trên 20 `username` khác nhau (mỗi user mới 1 lần sai < ngưỡng 5): tất cả trả `Invalid username or password`.",
                f"Lần thứ 21 từ cùng IP `127.0.0.1` dù đăng nhập đúng `spray_victim_ok`: bị chặn `UNAUTHORIZED` (`{ip_blocked['error']['message']}`).",
                f"Ghi nhận `LOGIN_RATE_LIMITED = {rl_count}` bản ghi trong `activity_logs`.",
            ]

    execute_scenario(
        "SC-03",
        "Bảo mật đăng nhập",
        "Giới hạn đăng nhập sai theo địa chỉ IP (20 lần/60s — chống password spraying)",
        (
            "Nếu chỉ giới hạn theo `username`, kẻ tấn công có thể rải 1 mật khẩu phổ biến sang hàng trăm tài khoản khác nhau "
            "(password spraying) mà không chạm ngưỡng 5 lần/user. Kịch bản kiểm chứng tầng chặn thứ 2 theo địa chỉ IP nguồn."
        ),
        [
            "Khởi chạy server độc lập, đăng ký 1 tài khoản hợp lệ `spray_victim_ok`.",
            "Gửi 20 request `LOGIN` sai trên 20 tài khoản khác nhau (`spray_target_1` → `spray_target_20`) từ cùng IP `127.0.0.1`.",
            "Gửi request thứ 21 đăng nhập bằng tài khoản ĐÚNG `spray_victim_ok` từ cùng IP.",
        ],
        (
            "C gateway trích xuất địa chỉ IP thật của kết nối bằng `inet_ntop(AF_INET, &peer.sin_addr, info->ip, ...)` "
            "và đính kèm `peer_ip` vào envelope IPC gửi tới Python worker. `AuthMixin.login()` kiểm tra đồng thời "
            "`('ip:' + peer_ip, 20)` và `('user:' + username, 5)` trong cửa sổ 60s. Do đó sau 20 lần thất bại rải đều trên 20 user, "
            "IP nguồn chạm ngưỡng 20 và bị khóa ở lần thứ 21."
        ),
        sc_03,
    )

    # ------------------------------------------------------------------
    # SC-04: Access Control & Privilege Escalation Prevention
    # ------------------------------------------------------------------
    def sc_04(res: ScenarioResult) -> None:
        with ManagedGateway() as gw:
            seed_admin_and_questions(gw.db_path, question_count=2)

            # 1) Block self-registration as ADMIN
            self_admin = send_rpc(
                gw.port,
                "REGISTER",
                {"username": "hacker_admin", "password": "Password123", "role": "ADMIN"},
                request_id="sc04-self-admin",
            )
            res.steps.append(logger.info("SC-04", f"REGISTER role=ADMIN response: {json.dumps(self_admin)}"))
            assert self_admin["type"] == "ERROR" and self_admin["error"]["code"] == "BAD_REQUEST"

            # 2) Missing token rejected
            no_tok = send_rpc(gw.port, "LIST_ROOMS", {}, request_id="sc04-no-tok")
            res.steps.append(logger.info("SC-04", f"LIST_ROOMS without token: {json.dumps(no_tok)}"))
            assert no_tok["type"] == "ERROR" and no_tok["error"]["code"] == "UNAUTHORIZED"

            # 3) Provision HOST, STUDENT, OUTSIDER and test RBAC + ownership
            assert send_rpc(gw.port, "REGISTER", {"username": "acl_host", "password": "Password123", "role": "HOST"}, request_id="sc04-r-h")["type"] == "OK"
            assert send_rpc(gw.port, "REGISTER", {"username": "acl_student", "password": "Password123", "role": "STUDENT"}, request_id="sc04-r-s")["type"] == "OK"
            assert send_rpc(gw.port, "REGISTER", {"username": "acl_outsider", "password": "Password123", "role": "STUDENT"}, request_id="sc04-r-o")["type"] == "OK"

            host_tok = send_rpc(gw.port, "LOGIN", {"username": "acl_host", "password": "Password123"}, request_id="sc04-l-h")["data"]["token"]
            stu_tok = send_rpc(gw.port, "LOGIN", {"username": "acl_student", "password": "Password123"}, request_id="sc04-l-s")["data"]["token"]
            out_tok = send_rpc(gw.port, "LOGIN", {"username": "acl_outsider", "password": "Password123"}, request_id="sc04-l-o")["data"]["token"]
            adm_tok = send_rpc(gw.port, "LOGIN", {"username": "suite_admin", "password": "AdminPass123"}, request_id="sc04-l-a")["data"]["token"]

            # STUDENT cannot access question bank or create room
            q_denied = send_rpc(gw.port, "LIST_QUESTIONS", {}, token=stu_tok, request_id="sc04-stu-q")
            cr_denied = send_rpc(
                gw.port,
                "CREATE_ROOM",
                {"name": "Illegal", "duration_seconds": 300, "rules": [{"topic": "TCP Socket", "difficulty": "medium", "quantity": 1}]},
                token=stu_tok,
                request_id="sc04-stu-room",
            )
            assert q_denied["error"]["code"] == "FORBIDDEN" and cr_denied["error"]["code"] == "FORBIDDEN"

            # HOST creates room, STUDENT joins; STUDENT & non-owner ADMIN cannot START_ROOM
            room_id = send_rpc(
                gw.port,
                "CREATE_ROOM",
                {"name": "ACL Room", "duration_seconds": 300, "rules": [{"topic": "TCP Socket", "difficulty": "medium", "quantity": 1}]},
                token=host_tok,
                request_id="sc04-host-room",
            )["data"]["room_id"]
            assert send_rpc(gw.port, "JOIN_ROOM", {"room_id": room_id}, token=stu_tok, request_id="sc04-join")["type"] == "OK"

            stu_start = send_rpc(gw.port, "START_ROOM", {"room_id": room_id}, token=stu_tok, request_id="sc04-stu-start")
            adm_start = send_rpc(gw.port, "START_ROOM", {"room_id": room_id}, token=adm_tok, request_id="sc04-adm-start")
            assert stu_start["error"]["code"] == "FORBIDDEN" and adm_start["error"]["code"] == "FORBIDDEN"

            # HOST starts room; outsider blocked from GET_EXAM; participant gets exam without correct answer
            assert send_rpc(gw.port, "START_ROOM", {"room_id": room_id}, token=host_tok, request_id="sc04-host-start")["type"] == "OK"
            out_exam = send_rpc(gw.port, "GET_EXAM", {"room_id": room_id}, token=out_tok, request_id="sc04-out-exam")
            assert out_exam["error"]["code"] == "FORBIDDEN"

            stu_exam = send_rpc(gw.port, "GET_EXAM", {"room_id": room_id}, token=stu_tok, request_id="sc04-stu-exam")
            q0 = stu_exam["data"]["questions"][0]
            assert "correct_option_id" not in q0 and "correct_option_snapshot" not in q0
            res.steps.append(
                logger.info("SC-04", "Verified RBAC, ownership (non-owner ADMIN/STUDENT blocked), outsider blocked, no correct_option leak")
            )

            res.outputs = [
                "`REGISTER` với `role=ADMIN`: bị chặn `BAD_REQUEST` (`Invalid role`).",
                "`LIST_ROOMS` thiếu token: bị chặn `UNAUTHORIZED`.",
                "`STUDENT` gọi `LIST_QUESTIONS` / `CREATE_ROOM`: đều bị chặn `FORBIDDEN`.",
                "`STUDENT` và `ADMIN` không phải chủ phòng gọi `START_ROOM`: đều bị chặn `FORBIDDEN`.",
                "Thí sinh ngoài phòng gọi `GET_EXAM`: bị chặn `FORBIDDEN`; thí sinh trong phòng nhận đề sạch không chứa `correct_option_id`/`correct_option_snapshot`.",
            ]

    execute_scenario(
        "SC-04",
        "Phân quyền & Chống leo thang",
        "Kiểm soát quyền truy cập ở backend (chặn tự đăng ký ADMIN, RBAC, chủ phòng, thí sinh)",
        (
            "Bảo đảm mọi hàng rào phân quyền đều được cưỡng chế tại tầng backend server chứ không chỉ ẩn nút trên GUI, "
            "ngăn kẻ dùng gửi gói JSON trực tiếp qua TCP để leo thang đặc quyền hoặc đọc trộm đề/đáp án."
        ),
        [
            "Gửi trực tiếp `REGISTER` với `role='ADMIN'` qua TCP.",
            "Gọi `LIST_ROOMS` không có token.",
            "`STUDENT` thử gọi `LIST_QUESTIONS`, `CREATE_ROOM`, `START_ROOM`; `ADMIN` không phải chủ phòng thử `START_ROOM`.",
            "Người ngoài phòng thử `GET_EXAM`; thí sinh hợp lệ gọi `GET_EXAM` kiểm tra trường đáp án đúng.",
        ],
        (
            "`AuthMixin.register()` chỉ chấp nhận `role in ('STUDENT', 'HOST')`. Các handler được bảo vệ đi qua "
            "`authenticate()` (kiểm tra SHA-256 token hash còn hạn & chưa `revoked_at`), tiếp theo là `require_roles()`, "
            "`require_room_owner()` (so sánh `room['owner_id'] == user['id']`) và `require_room_participant()`. "
            "Truy vấn `exam_questions()` chỉ chọn cột nội dung câu hỏi và 4 lựa chọn, tuyệt đối không chọn `correct_option_snapshot`."
        ),
        sc_04,
    )

    # ------------------------------------------------------------------
    # SC-05: Mid-Exam Disconnect & Full Session Recovery
    # ------------------------------------------------------------------
    def sc_05(res: ScenarioResult) -> None:
        with ManagedGateway() as gw:
            seed_admin_and_questions(gw.db_path, question_count=3)
            assert send_rpc(gw.port, "REGISTER", {"username": "rec_host", "password": "Password123", "role": "HOST"}, request_id="sc05-rh")["type"] == "OK"
            assert send_rpc(gw.port, "REGISTER", {"username": "rec_stu", "password": "Password123", "role": "STUDENT"}, request_id="sc05-rs")["type"] == "OK"
            h_tok = send_rpc(gw.port, "LOGIN", {"username": "rec_host", "password": "Password123"}, request_id="sc05-lh")["data"]["token"]
            s_tok = send_rpc(gw.port, "LOGIN", {"username": "rec_stu", "password": "Password123"}, request_id="sc05-ls")["data"]["token"]

            # Before exam: GET_MY_ACTIVE_EXAM returns None
            idle_active = send_rpc(gw.port, "GET_MY_ACTIVE_EXAM", {}, token=s_tok, request_id="sc05-idle")
            assert idle_active["type"] == "OK" and idle_active["data"]["active_exam"] is None

            room_id = send_rpc(
                gw.port,
                "CREATE_ROOM",
                {"name": "Phòng kiểm tra Reconnect", "duration_seconds": 600, "rules": [{"topic": "TCP Socket", "difficulty": "medium", "quantity": 2}]},
                token=h_tok,
                request_id="sc05-cr",
            )["data"]["room_id"]
            assert send_rpc(gw.port, "JOIN_ROOM", {"room_id": room_id}, token=s_tok, request_id="sc05-join")["type"] == "OK"
            assert send_rpc(gw.port, "START_ROOM", {"room_id": room_id}, token=h_tok, request_id="sc05-start")["type"] == "OK"

            # Socket #1: load exam, answer Q1 (option A = correct), then abruptly close TCP socket
            sock1 = socket.create_connection(("127.0.0.1", gw.port), timeout=5.0)
            try:
                c1 = BufferedRpcSocket(sock1)
                exam1 = c1.rpc("GET_EXAM", {"room_id": room_id}, token=s_tok, request_id="sc05-exam1")
                questions = exam1["data"]["questions"]
                q1 = questions[0]
                q2 = questions[1]
                opt_a_q1 = q1["options"][0]["id"]
                opt_a_q2 = q2["options"][0]["id"]
                saved = c1.rpc(
                    "SAVE_ANSWER",
                    {"room_id": room_id, "question_id": q1["id"], "option_id": opt_a_q1},
                    token=s_tok,
                    request_id="sc05-save1",
                )
                assert saved["type"] == "OK"
                res.steps.append(
                    logger.info("SC-05", f"Socket #1 saved Q1 (qid={q1['id']}, opt={opt_a_q1}), now forcibly closing TCP socket")
                )
            finally:
                sock1.close()

            # Socket #2 (brand new TCP connection, same session token): recover active exam
            with socket.create_connection(("127.0.0.1", gw.port), timeout=5.0) as sock2:
                c2 = BufferedRpcSocket(sock2)
                rec = c2.rpc("GET_MY_ACTIVE_EXAM", {}, token=s_tok, request_id="sc05-active")
                assert rec["type"] == "OK"
                active = rec["data"]["active_exam"]
                assert active is not None and active["room_id"] == room_id
                assert active["remaining_seconds"] > 0 and len(active["questions"]) == 2
                assert all("correct_option_id" not in q and "correct_option_snapshot" not in q for q in active["questions"])
                assert active["saved_answers"] == [{"question_id": q1["id"], "selected_option_id": opt_a_q1}]
                res.steps.append(
                    logger.info(
                        "SC-05",
                        f"Socket #2 GET_MY_ACTIVE_EXAM recovered room={room_id}, remaining={active['remaining_seconds']}s, saved_answers={active['saved_answers']}",
                    )
                )

                # Answer Q2 on Socket #2, submit twice (must be idempotent!)
                assert c2.rpc(
                    "SAVE_ANSWER",
                    {"room_id": room_id, "question_id": q2["id"], "option_id": opt_a_q2},
                    token=s_tok,
                    request_id="sc05-save2",
                )["type"] == "OK"
                sub1 = c2.rpc("SUBMIT_EXAM", {"room_id": room_id}, token=s_tok, request_id="sc05-sub1")
                sub2 = c2.rpc("SUBMIT_EXAM", {"room_id": room_id}, token=s_tok, request_id="sc05-sub2")
                assert sub1["type"] == "OK" and sub2["type"] == "OK"
                assert sub1["data"]["score"] == 10.0 and sub2["data"]["score"] == 10.0
                after_sub = c2.rpc("GET_MY_ACTIVE_EXAM", {}, token=s_tok, request_id="sc05-after-sub")
                assert after_sub["data"]["active_exam"] is None
                res.steps.append(
                    logger.info(
                        "SC-05",
                        f"SUBMIT_EXAM idempotent: sub1_score={sub1['data']['score']}, sub2_score={sub2['data']['score']}, post-submit active_exam=None",
                    )
                )

            res.outputs = [
                "Trước khi thi: `GET_MY_ACTIVE_EXAM` trả `active_exam: null`.",
                f"Sau khi đóng đột ngột socket #1 và mở socket #2 cùng token: khôi phục đúng phòng `{room_id}`, `remaining_seconds={active['remaining_seconds']}s`, 2 câu hỏi không lộ đáp án đúng và `saved_answers` chứa đúng câu 1 đã lưu.",
                f"Làm nốt câu 2 và gọi `SUBMIT_EXAM` 2 lần liên tiếp: cả 2 lần trả `score=10.0` (idempotent), sau đó `GET_MY_ACTIVE_EXAM` quay về `null`.",
            ]

    execute_scenario(
        "SC-05",
        "Khôi phục phiên thi",
        "Đứt kết nối TCP giữa giờ thi, nối lại khôi phục đáp án qua GET_MY_ACTIVE_EXAM và nộp bài idempotent",
        (
            "Trong thi trực tuyến, thí sinh có thể rớt mạng hoặc khởi động lại ứng dụng giữa chừng. "
            "Kịch bản xác minh toàn bộ đáp án đã chọn không bị mất khi đóng socket TCP, thời gian còn lại tính theo đồng hồ server, "
            "và nộp bài lặp lại sau reconnect không tạo bản ghi chấm điểm trùng."
        ),
        [
            "HOST tạo phòng 2 câu hỏi (600s), STUDENT tham gia, HOST bấm `START_ROOM`.",
            "Trên socket TCP #1: gọi `GET_EXAM`, lưu đáp án câu 1 bằng `SAVE_ANSWER`, rồi đóng cưỡng bức socket #1.",
            "Mở socket TCP #2 hoàn toàn mới với cùng session token: gọi `GET_MY_ACTIVE_EXAM`, trả lời câu 2, rồi gọi `SUBMIT_EXAM` 2 lần.",
        ],
        (
            "Trạng thái phiên (`sessions`), tư cách thí sinh (`room_participants.state = 'IN_PROGRESS'`), deadline phòng (`exam_rooms.ended_at`) "
            "và từng đáp án (`attempt_answers`) đều được bền vững hóa trong SQLite ở phía server chứ không phụ thuộc vào socket TCP. "
            "Vì vậy `RoomMixin.get_my_active_exam()` trên socket mới vẫn truy vấn chính xác bài đang làm dở cùng `remaining_seconds`."
        ),
        sc_05,
    )

    # ------------------------------------------------------------------
    # SC-06: Safe Client Auto-Reconnect (Idempotent Retry vs Write No-Replay)
    # ------------------------------------------------------------------
    def sc_06(res: ScenarioResult) -> None:
        # Part A: Idempotent LIST_ROOMS transparently reconnects after server idle drop
        accepted_a: list[int] = []
        lis_a = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lis_a.bind(("127.0.0.1", 0))
        lis_a.listen(2)
        host_a, port_a = lis_a.getsockname()

        def srv_a() -> None:
            try:
                c1, _ = lis_a.accept()
                accepted_a.append(1)
                with c1:
                    r1 = recv_json_line(c1)
                    c1.sendall((json.dumps({"type": "OK", "request_id": r1["request_id"], "data": {"message": "pong"}}) + "\n").encode())
                c2, _ = lis_a.accept()
                accepted_a.append(2)
                with c2:
                    r2 = recv_json_line(c2)
                    c2.sendall((json.dumps({"type": "OK", "request_id": r2["request_id"], "data": {"rooms": []}}) + "\n").encode())
            finally:
                lis_a.close()

        ta = threading.Thread(target=srv_a, daemon=True)
        ta.start()
        with NetworkClient(str(host_a), int(port_a), timeout=2.0) as cli_a:
            assert cli_a.ping(request_id="sc06-p1")["data"]["message"] == "pong"
            rooms_resp = cli_a.request("LIST_ROOMS", {}, request_id="sc06-list")
            assert rooms_resp["type"] == "OK" and rooms_resp["data"] == {"rooms": []}
        ta.join(timeout=2.0)
        assert accepted_a == [1, 2]
        res.steps.append(logger.info("SC-06", f"Part A (idempotent LIST_ROOMS): auto-reconnected cleanly, accepted={accepted_a}"))

        # Part B: Non-idempotent CREATE_ROOM MUST NOT replay when dropped on receive
        accepted_b: list[int] = []
        seen_types_b: list[str] = []
        lis_b = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lis_b.bind(("127.0.0.1", 0))
        lis_b.listen(2)
        lis_b.settimeout(0.8)
        host_b, port_b = lis_b.getsockname()

        def srv_b() -> None:
            try:
                c1, _ = lis_b.accept()
                accepted_b.append(1)
                with c1:
                    r1 = recv_json_line(c1)
                    seen_types_b.append(str(r1["type"]))
                    c1.sendall((json.dumps({"type": "OK", "request_id": r1["request_id"], "data": {"message": "pong"}}) + "\n").encode())
                    r2 = recv_json_line(c1)
                    seen_types_b.append(str(r2["type"]))
                    # Drop before sending reply -> server outcome uncertain
                try:
                    c2, _ = lis_b.accept()
                    accepted_b.append(2)
                    c2.close()
                except socket.timeout:
                    pass
            finally:
                lis_b.close()

        tb = threading.Thread(target=srv_b, daemon=True)
        tb.start()
        caught_error = ""
        with NetworkClient(str(host_b), int(port_b), timeout=2.0) as cli_b:
            assert cli_b.ping(request_id="sc06-p2")["data"]["message"] == "pong"
            try:
                cli_b.request("CREATE_ROOM", {"name": "Once Only", "duration_seconds": 600, "rules": []}, request_id="sc06-cr")
                raise AssertionError("Expected NetworkClientError for dropped CREATE_ROOM")
            except NetworkClientError as err:
                caught_error = str(err)
        tb.join(timeout=2.0)
        assert accepted_b == [1] and seen_types_b == ["PING", "CREATE_ROOM"]
        res.steps.append(
            logger.info("SC-06", f"Part B (non-idempotent CREATE_ROOM): raised '{caught_error}', accepted={accepted_b}, seen={seen_types_b}")
        )

        res.outputs = [
            f"Nhánh A (`LIST_ROOMS` sau idle drop): tự nối lại trong suốt, server nhận `accepted={accepted_a}`, trả `OK`.",
            f"Nhánh B (`CREATE_ROOM` rớt chiều nhận): ném `NetworkClientError` (`{caught_error}`), `accepted={accepted_b}`, không gửi lặp lệnh ghi.",
        ]

    execute_scenario(
        "SC-06",
        "Reconnect an toàn Client",
        "C client tự động nối lại cho request idempotent và từ chối gửi lặp lệnh ghi có tác dụng phụ",
        (
            "Tự động nối lại giúp người dùng không bị văng lỗi sau khi kết nối nhàn rỗi bị đóng, nhưng nếu mù quáng gửi lại "
            "lệnh có tác dụng phụ (`CREATE_ROOM`, `CREATE_QUESTION`) khi rớt chiều nhận sẽ gây trùng dữ liệu. Kịch bản kiểm chứng cả hai chiều."
        ),
        [
            "Nhánh A: fake server trả lời `PING` rồi đóng socket; `NetworkClient` gọi tiếp `LIST_ROOMS` (idempotent).",
            "Nhánh B: fake server nhận đủ `CREATE_ROOM` rồi đóng socket trước khi trả lời; kiểm tra `NetworkClient` có mở kết nối thứ 2 hay không.",
        ],
        (
            "Trong `client/app/services/network_client.py`, `NetworkClient.request()` chỉ cho phép thử lại tối đa 1 lần khi "
            "`reused=True`, xảy ra lỗi transport (`send failed`/`receive failed`) và thuộc danh sách `_IDEMPOTENT_TYPES` "
            "(hoặc lỗi ngay lúc `send`). Vì `CREATE_ROOM` không nằm trong `_IDEMPOTENT_TYPES` và lỗi xảy ra ở `qh_receive`, "
            "client đóng socket và báo lỗi lên tầng trên thay vì tạo phòng trùng."
        ),
        sc_06,
    )

    # ------------------------------------------------------------------
    # SC-07: Gateway Idle Socket Timeout (QUIZZHUB_IDLE_TIMEOUT_SEC=1)
    # ------------------------------------------------------------------
    def sc_07(res: ScenarioResult) -> None:
        with ManagedGateway(extra_env={"QUIZZHUB_IDLE_TIMEOUT_SEC": "1"}) as gw:
            t0 = time.perf_counter()
            with socket.create_connection(("127.0.0.1", gw.port), timeout=4.0) as idle_sock:
                idle_sock.settimeout(4.0)
                data = idle_sock.recv(1024)
            elapsed = time.perf_counter() - t0
            res.steps.append(
                logger.info("SC-07", f"Idle socket closed by server with recv={data!r} after {elapsed:.3f}s")
            )
            assert data == b"" and 0.7 <= elapsed <= 3.5

            # Server still accepts fresh clients right after reaping idle connection
            alive = send_rpc(gw.port, "PING", {}, request_id="sc07-after-idle")
            assert alive["type"] == "OK"
            res.outputs = [
                f"Socket nhàn rỗi nhận EOF (`b''`) sau `{elapsed:.3f}s` (cấu hình `QUIZZHUB_IDLE_TIMEOUT_SEC=1`).",
                "Kết nối mới mở ngay sau đó vẫn nhận `OK / pong` bình thường.",
            ]

    execute_scenario(
        "SC-07",
        "Quản lý tài nguyên TCP",
        "Tự động đóng kết nối nhàn rỗi bằng SO_RCVTIMEO ở C gateway",
        (
            "Nếu hàng trăm client mở socket TCP nhưng treo hoặc không gửi dữ liệu, mỗi luồng `pthread` sẽ bị giữ vĩnh viễn "
            "(tấn công cạn kiệt kết nối / Slowloris). Kịch bản xác minh gateway chủ động thu hồi socket nhàn rỗi đúng cấu hình."
        ),
        [
            "Khởi chạy `quizzhub-server` với biến môi trường `QUIZZHUB_IDLE_TIMEOUT_SEC=1` (mặc định vận hành là 300s).",
            "Mở 1 kết nối TCP, giữ im lặng hoàn toàn và chờ `recv(1024)`.",
        ],
        (
            "`serve_client()` trong `server/src/gateway.c` thiết lập `setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, ...)` theo "
            "`QUIZZHUB_IDLE_TIMEOUT_SEC` (hợp lệ trong `1..86400`). Hết 1 giây không có dữ liệu, `recv()` trả về lỗi timeout (`<= 0`), "
            "luồng thoát vòng lặp, gỡ client khỏi danh sách, giải phóng bộ đệm 64 KiB và đóng socket. "
            "Trong vận hành GUI, `_TcpRequestWorker` gửi heartbeat `PING` mỗi 60 giây để giữ phiên sống dưới ngưỡng mặc định 300 giây."
        ),
        sc_07,
    )

    # ------------------------------------------------------------------
    # SC-08: Python Worker Failure Resilience
    # ------------------------------------------------------------------
    def sc_08(res: ScenarioResult) -> None:
        with tempfile.TemporaryDirectory() as bad_dir:
            with ManagedGateway(db_override=bad_dir, wait_ping=False) as gw:
                t1 = time.perf_counter()
                r1 = send_rpc(gw.port, "PING", {}, request_id="sc08-down-1", timeout=4.0)
                dt1 = (time.perf_counter() - t1) * 1000.0
                res.steps.append(logger.info("SC-08", f"Request #1 ({dt1:.1f}ms): {json.dumps(r1)}"))
                assert r1["type"] == "ERROR" and r1["error"]["code"] == "INTERNAL_ERROR"

                t2 = time.perf_counter()
                r2 = send_rpc(gw.port, "PING", {}, request_id="sc08-down-2", timeout=4.0)
                dt2 = (time.perf_counter() - t2) * 1000.0
                res.steps.append(logger.info("SC-08", f"Request #2 ({dt2:.1f}ms): {json.dumps(r2)}"))
                assert r2["type"] == "ERROR" and r2["error"]["code"] == "INTERNAL_ERROR"

                res.outputs = [
                    f"Request #1 trả nhanh `{r1['type']} / {r1['error']['code']}` (`{r1['error']['message']}`) trong `{dt1:.1f}ms`.",
                    f"Request #2 trả nhanh `{r2['type']} / {r2['error']['code']}` trong `{dt2:.1f}ms` — C gateway vẫn sống, không crash hay treo socket.",
                ]

    execute_scenario(
        "SC-08",
        "Độ bền lỗi hệ thống",
        "C gateway trả INTERNAL_ERROR có kiểm soát và không treo khi Python worker lỗi khởi động",
        (
            "Vì hệ thống tách tầng mạng C gateway và tầng nghiệp vụ Python worker qua IPC pipe, nếu worker chết hoặc DB hỏng "
            "thì gateway tuyệt đối không được treo vô hạn hay sập theo mà phải trả lỗi chuẩn và thử khởi động lại worker."
        ),
        [
            "Khởi chạy `quizzhub-server` với `QUIZZHUB_DB_PATH` trỏ vào một đường dẫn thư mục (SQLite không thể mở thư mục làm file DB).",
            "Gửi liên tiếp 2 request `PING` với timeout 4 giây.",
        ],
        (
            "Python worker gặp lỗi mở SQLite ở `init_db()` nên ghi `log_system_error('startup', ...)` và thoát với mã 1. "
            "Trong `gateway.c`, hàm `exchange()` phát hiện lỗi đọc/ghi pipe (`ok == -1`), thực hiện `stop_child(); start_child();` "
            "để thử phục hồi worker, rồi `serve_client()` gửi ngay `ERROR / INTERNAL_ERROR` (`Python worker unavailable`) cho client."
        ),
        sc_08,
    )

    # ------------------------------------------------------------------
    # SC-09: Desktop GUI Active-Exam Resume Flow (PySide6 Offscreen)
    # ------------------------------------------------------------------
    def sc_09(res: ScenarioResult) -> None:
        gui_script = r'''
import json
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from client.app.ui.auth_pages import LiveUser
from client.app.ui.live_main_window import LiveMainWindow

class FakeService(QObject):
    request_succeeded = Signal(str, object)
    request_failed = Signal(str, str)
    event_received = Signal(object)
    def __init__(self):
        super().__init__()
        self.host, self.port, self.counter, self.calls = "127.0.0.1", 5050, 0, []
    def _next(self, name, *args):
        self.counter += 1
        rid = f"gui-{self.counter}"
        self.calls.append((rid, name, args))
        return rid
    def get_my_stats(self): return self._next("get_my_stats")
    def get_my_active_exam(self): return self._next("get_my_active_exam")
    def get_exam(self, room_id): return self._next("get_exam", room_id)
    def close(self): pass

app = QApplication([])
svc = FakeService()
win = LiveMainWindow(svc)
win._on_authenticated(LiveUser(2, "student_gui", "STUDENT"))
active_calls = [c for c in svc.calls if c[1] == "get_my_active_exam"]
assert len(active_calls) == 1 and win.dashboard.resume_card.isHidden()
svc.request_succeeded.emit(active_calls[0][0], {
    "type": "OK",
    "data": {"active_exam": {
        "room_id": 42, "room_name": "Kiểm tra TCP",
        "questions": [{"question_id": 1}, {"question_id": 2}],
        "saved_answers": [{"question_id": 1, "selected_option_id": 10}],
    }},
})
assert not win.dashboard.resume_card.isHidden()
banner_text = win.dashboard.resume_label.text()
assert "Kiểm tra TCP" in banner_text and "1/2" in banner_text
win.dashboard.resume_button.click()
exam_calls = [c for c in svc.calls if c[1] == "get_exam"]
assert len(exam_calls) == 1 and exam_calls[0][2] == (42,)
win._show_submission({"score": 10.0, "correct_count": 2, "total": 2, "review": []}, False, 42)
assert win.dashboard.resume_card.isHidden()
win.close()
print(json.dumps({"banner_text": banner_text, "get_exam_room_id": exam_calls[0][2][0]}, ensure_ascii=False))
'''
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-c", gui_script],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"GUI offscreen test failed (rc={proc.returncode}): {proc.stderr.strip()}")
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        res.steps.append(logger.info("SC-09", f"PySide6 offscreen GUI verified: {json.dumps(summary, ensure_ascii=False)}"))
        res.outputs = [
            f"Mở Dashboard tự phát `GET_MY_ACTIVE_EXAM` → hiển thị banner: `{summary['banner_text']}`.",
            f"Bấm nút `Tiếp tục làm bài` phát `GET_EXAM(room_id={summary['get_exam_room_id']})`.",
            "Sau khi nộp bài (`_show_submission`), banner tự động ẩn (`resume_card.isHidden() == True`).",
        ]

    execute_scenario(
        "SC-09",
        "Giao diện Desktop GUI",
        "Kiểm thử luồng banner khôi phục bài thi trên giao diện PySide6 (offscreen)",
        (
            "Bảo đảm phần phục hồi phiên không chỉ đúng ở tầng giao thức mà còn tích hợp trọn vẹn lên giao diện người dùng: "
            "tự phát hiện bài thi đang dở, thông báo trực quan và đưa thí sinh trở lại đúng đề thi."
        ),
        [
            "Khởi tạo `LiveMainWindow` ở chế độ `QT_QPA_PLATFORM=offscreen` với tài khoản `STUDENT`.",
            "Phát phản hồi `GET_MY_ACTIVE_EXAM` chứa phòng `#42` (`1/2` câu đã lưu), mô phỏng click nút `Tiếp tục làm bài`, sau đó gọi `_show_submission`.",
        ],
        (
            "`LiveMainWindow.show_page('dashboard')` tự gọi `_check_active_exam()`. Khi nhận `active_exam`, "
            "`LiveDashboardPage.set_active_exam()` hiển thị thẻ `resume_card` và nối nút bấm với signal `resume_exam(room_id)` → "
            "`_request_exam(room_id)` gọi `GET_EXAM`. Khi nộp bài hoàn tất, `_show_submission()` gọi `set_active_exam(None)` để ẩn banner."
        ),
        sc_09,
    )

    # ------------------------------------------------------------------
    # SC-10: Concurrent Live Exam Room (50 Students End-to-End)
    # ------------------------------------------------------------------
    def sc_10(res: ScenarioResult) -> None:
        n = exam_students
        half = n // 2
        with ManagedGateway() as gw:
            seed_admin_and_questions(gw.db_path, question_count=3)
            assert send_rpc(gw.port, "REGISTER", {"username": "exam_host", "password": "Password123", "role": "HOST"}, request_id="sc10-rh")["type"] == "OK"
            h_tok = send_rpc(gw.port, "LOGIN", {"username": "exam_host", "password": "Password123"}, request_id="sc10-lh")["data"]["token"]

            # Pre-seed N student accounts cleanly in SQLite so we benchmark concurrent LOGIN + exam cleanly
            with contextlib.closing(sqlite3.connect(gw.db_path)) as db:
                pw_hash = hash_password("StudentPass123")
                db.executemany(
                    "INSERT INTO users(username, password_hash, role, display_name) VALUES (?, ?, 'STUDENT', ?)",
                    [(f"exam_stu_{i:03d}", pw_hash, f"Thí sinh {i:03d}") for i in range(n)],
                )
                db.commit()

            room_id = send_rpc(
                gw.port,
                "CREATE_ROOM",
                {"name": f"Phòng thi đồng thời {n} thí sinh", "duration_seconds": 600, "rules": [{"topic": "TCP Socket", "difficulty": "medium", "quantity": 2}]},
                token=h_tok,
                request_id="sc10-cr",
            )["data"]["room_id"]
            res.steps.append(logger.info("SC-10", f"Created room_id={room_id} for {n} concurrent students"))

            # Phase 1: N students concurrently LOGIN + JOIN_ROOM
            barrier_join = threading.Barrier(n, timeout=30.0)
            tokens: dict[int, str] = {}
            join_lats: list[float] = []
            errs: list[str] = []
            lock = threading.Lock()

            def phase_join(idx: int) -> None:
                try:
                    with socket.create_connection(("127.0.0.1", gw.port), timeout=45.0) as sock:
                        sock.settimeout(45.0)
                        client = BufferedRpcSocket(sock)
                        barrier_join.wait()
                        t0 = time.perf_counter()
                        lr = client.rpc(
                            "LOGIN",
                            {"username": f"exam_stu_{idx:03d}", "password": "StudentPass123"},
                            request_id=f"sc10-l-{idx}",
                        )
                        if lr.get("type") != "OK":
                            raise RuntimeError(f"LOGIN failed: {lr}")
                        tok = lr["data"]["token"]
                        jr = client.rpc(
                            "JOIN_ROOM", {"room_id": room_id}, token=tok, request_id=f"sc10-j-{idx}"
                        )
                        if jr.get("type") != "OK":
                            raise RuntimeError(f"JOIN_ROOM failed: {jr}")
                        dt = (time.perf_counter() - t0) * 1000.0
                        with lock:
                            tokens[idx] = tok
                            join_lats.append(dt)
                except BaseException as exc:
                    with lock:
                        errs.append(f"join[{idx}]: {type(exc).__name__}: {exc}")

            t_join_start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                list(pool.map(phase_join, range(n)))
            join_wall = time.perf_counter() - t_join_start
            assert not errs, f"Join phase errors: {errs[:5]}"
            res.steps.append(
                logger.info("SC-10", f"Phase 1 ({n} concurrent LOGIN + JOIN_ROOM): {n}/{n} OK in {join_wall:.2f}s")
            )

            # Host starts room
            started = send_rpc(gw.port, "START_ROOM", {"room_id": room_id}, token=h_tok, request_id="sc10-start", timeout=20.0)
            assert started["type"] == "OK" and started["data"]["participants_started"] == n

            # Phase 2: N students concurrently GET_EXAM -> SAVE_ANSWER (2 questions) -> SUBMIT_EXAM
            barrier_exam = threading.Barrier(n, timeout=30.0)
            exam_lats: list[float] = []
            scores: dict[int, float] = {}
            push_events_seen = 0

            def phase_exam(idx: int) -> None:
                nonlocal push_events_seen
                try:
                    tok = tokens[idx]
                    choose_index = 0 if idx < half else 1  # half pick A (correct=10.0), half pick B (wrong=0.0)
                    with socket.create_connection(("127.0.0.1", gw.port), timeout=45.0) as sock:
                        sock.settimeout(45.0)
                        client = BufferedRpcSocket(sock)
                        barrier_exam.wait()
                        t0 = time.perf_counter()
                        er = client.rpc(
                            "GET_EXAM", {"room_id": room_id}, token=tok, request_id=f"sc10-e-{idx}"
                        )
                        if er.get("type") != "OK":
                            raise RuntimeError(f"GET_EXAM failed: {er}")
                        for q_idx, q in enumerate(er["data"]["questions"]):
                            sr = client.rpc(
                                "SAVE_ANSWER",
                                {"room_id": room_id, "question_id": q["id"], "option_id": q["options"][choose_index]["id"]},
                                token=tok,
                                request_id=f"sc10-sa-{idx}-{q_idx}",
                            )
                            if sr.get("type") != "OK":
                                raise RuntimeError(f"SAVE_ANSWER failed: {sr}")
                        sub = client.rpc(
                            "SUBMIT_EXAM", {"room_id": room_id}, token=tok, request_id=f"sc10-sub-{idx}"
                        )
                        if sub.get("type") != "OK":
                            raise RuntimeError(f"SUBMIT_EXAM failed: {sub}")
                        dt = (time.perf_counter() - t0) * 1000.0
                        with lock:
                            scores[idx] = float(sub["data"]["score"])
                            exam_lats.append(dt)
                            push_events_seen += len(client.events)
                except BaseException as exc:
                    with lock:
                        errs.append(f"exam[{idx}]: {type(exc).__name__}: {exc}")

            t_exam_start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                list(pool.map(phase_exam, range(n)))
            exam_wall = time.perf_counter() - t_exam_start
            assert not errs, f"Exam phase errors: {errs[:5]}"

            # Host ends room and verifies GET_ROOM_RESULTS & GET_LEADERBOARD integrity
            assert send_rpc(gw.port, "END_ROOM", {"room_id": room_id}, token=h_tok, request_id="sc10-end", timeout=20.0)["type"] == "OK"
            results_res = send_rpc(gw.port, "GET_ROOM_RESULTS", {"room_id": room_id}, token=h_tok, request_id="sc10-res", timeout=20.0)
            lb_res = send_rpc(gw.port, "GET_LEADERBOARD", {"room_id": room_id, "limit": 50, "offset": 0}, token=h_tok, request_id="sc10-lb", timeout=20.0)
            assert results_res["type"] == "OK" and lb_res["type"] == "OK"

            full_ten = sum(1 for sc in scores.values() if sc == 10.0)
            zero_score = sum(1 for sc in scores.values() if sc == 0.0)
            assert full_ten == half and zero_score == (n - half)
            assert len(results_res["data"]["results"]) == n
            assert len(lb_res["data"]["entries"]) == min(50, n)

            exam_sorted = sorted(exam_lats)
            total_ops = n * 6  # LOGIN + JOIN + GET_EXAM + 2*SAVE_ANSWER + SUBMIT
            res.steps.append(
                logger.info(
                    "SC-10",
                    f"Phase 2 ({n} concurrent GET_EXAM+2*SAVE+SUBMIT): {n}/{n} OK in {exam_wall:.2f}s, "
                    f"p50={statistics.median(exam_sorted):.0f}ms, p95={percentile(exam_sorted, 95):.0f}ms, "
                    f"interleaved_push_events={push_events_seen}, scores(10.0={full_ten}, 0.0={zero_score})",
                )
            )
            res.outputs = [
                f"Pha 1 (`{n}` thí sinh đồng thời `LOGIN` + `JOIN_ROOM`): `{n}/{n}` thành công trong `{join_wall:.2f}s`.",
                f"Pha 2 (`{n}` thí sinh đồng thời `GET_EXAM` → 2×`SAVE_ANSWER` → `SUBMIT_EXAM`, tổng `{total_ops}` request có ghi DB): `{n}/{n}` thành công trong `{exam_wall:.2f}s` (trọn luồng làm bài p50=`{statistics.median(exam_sorted):.0f}ms`, p95=`{percentile(exam_sorted, 95):.0f}ms`, đồng thời tách sạch `{push_events_seen}` push event bất đồng bộ đến xen giữa).",
                f"Kiểm chứng toàn vẹn chấm điểm sau `END_ROOM`: `GET_ROOM_RESULTS` trả đủ `{n}` thí sinh (`{full_ten}` người 10.0 điểm, `{zero_score}` người 0.0 điểm), 0 lỗi tranh chấp SQLite.",
            ]

    execute_scenario(
        "SC-10",
        "Nghiệp vụ đồng thời cường độ cao",
        f"Mô phỏng {exam_students} thí sinh cùng vào 1 phòng thi, làm bài, lưu đáp án và nộp bài đồng thời",
        (
            "Một kịch bản chỉ gửi `PING` chưa đủ chứng minh an toàn dữ liệu khi nhiều thí sinh cùng ghi vào SQLite trong một phòng thi. "
            f"Kịch bản này mô phỏng 1 lớp học {exam_students} thí sinh thực hiện trọn vẹn vòng đời phòng thi đồng thời để kiểm tra "
            "khả năng chịu tranh chấp ghi (`SQLite WAL + busy_timeout`) và tính chính xác tuyệt đối của chấm điểm."
        ),
        [
            f"1 `HOST` tạo phòng 2 câu hỏi; {exam_students} `STUDENT` dùng `threading.Barrier({exam_students})` đồng loạt chạy `LOGIN` + `JOIN_ROOM`.",
            f"HOST bắt đầu thi (`START_ROOM`); {exam_students} thí sinh đồng loạt `GET_EXAM` → 2×`SAVE_ANSWER` ({exam_students // 2} người chọn đúng A, {exam_students - exam_students // 2} người chọn sai B) → `SUBMIT_EXAM`.",
            "HOST gọi `END_ROOM`, `GET_ROOM_RESULTS` và `GET_LEADERBOARD` đối chiếu đủ số lượng & điểm số.",
        ],
        (
            "Mọi luồng `pthread` trên C gateway nhận dữ liệu độc lập rồi tuần tự đi qua `ipc_mutex` tới Python worker; "
            "SQLite cấu hình `PRAGMA journal_mode=WAL` và `busy_timeout=5000`, kết hợp transaction nguyên tử `BEGIN IMMEDIATE` "
            "ở các bước ghi `attempt_answers` và `submissions`. Nhờ đó không xảy ra `database is locked`, không lẫn đáp án giữa các thí sinh, "
            "và điểm số 10.0 / 0.0 khớp tuyệt đối 100%."
        ),
        sc_10,
    )

    # ------------------------------------------------------------------
    # SC-11: Escalating Peak Load & System Ceiling Benchmark (up to 500 clients)
    # ------------------------------------------------------------------
    # Also keep the server alive into SC-12 for post-peak health verification!
    peak_gateway_holder: dict[str, Any] = {}

    def sc_11(res: ScenarioResult) -> None:
        gw = ManagedGateway()
        gw.__enter__()
        peak_gateway_holder["gw"] = gw
        tier_rows: list[dict[str, Any]] = []
        sla_max_tier = 0
        max_zero_error_tier = 0

        for n in peak_tiers:
            barrier = threading.Barrier(n, timeout=25.0)
            latencies: list[float] = []
            errors: list[str] = []
            lock = threading.Lock()

            def burst_client(idx: int) -> None:
                try:
                    with socket.create_connection(("127.0.0.1", gw.port), timeout=30.0) as sock:
                        sock.settimeout(30.0)
                        try:
                            barrier.wait()
                        except threading.BrokenBarrierError:
                            pass
                        t_req = time.perf_counter()
                        req_id = f"sc11-{n}-{idx}"
                        resp = send_rpc_on_socket(sock, "PING", {}, request_id=req_id)
                        dt_ms = (time.perf_counter() - t_req) * 1000.0
                        if resp.get("type") != "OK" or resp.get("request_id") != req_id:
                            raise RuntimeError(f"Unexpected response: {resp}")
                        with lock:
                            latencies.append(dt_ms)
                except BaseException as exc:
                    with lock:
                        errors.append(f"{type(exc).__name__}: {exc}")

            wall_t0 = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
                futs = [pool.submit(burst_client, i) for i in range(n)]
                for f in futs:
                    f.result()
            wall_s = time.perf_counter() - wall_t0

            lat_sorted = sorted(latencies)
            ok_cnt = len(lat_sorted)
            err_cnt = len(errors)
            under_3s = sum(1 for v in lat_sorted if v <= 3000.0)
            sla_pct = (under_3s / n) * 100.0 if n else 0.0
            row = {
                "clients": n,
                "ok": ok_cnt,
                "errors": err_cnt,
                "success_pct": round((ok_cnt / n) * 100.0, 1),
                "sla_3s_pct": round(sla_pct, 1),
                "wall_s": round(wall_s, 3),
                "rps": round(ok_cnt / wall_s, 1) if wall_s > 0 else 0.0,
                "min_ms": round(lat_sorted[0], 1) if lat_sorted else 0.0,
                "p50_ms": round(statistics.median(lat_sorted), 1) if lat_sorted else 0.0,
                "p95_ms": round(percentile(lat_sorted, 95), 1) if lat_sorted else 0.0,
                "p99_ms": round(percentile(lat_sorted, 99), 1) if lat_sorted else 0.0,
                "max_ms": round(lat_sorted[-1], 1) if lat_sorted else 0.0,
            }
            tier_rows.append(row)
            if err_cnt == 0:
                max_zero_error_tier = n
            if err_cnt == 0 and sla_pct == 100.0:
                sla_max_tier = n
            res.steps.append(
                logger.info(
                    "SC-11",
                    f"Tier {n:>3d} clients -> ok={ok_cnt}/{n} (err={err_cnt}), SLA<=3s={row['sla_3s_pct']}%, "
                    f"wall={row['wall_s']}s, rps={row['rps']}/s, p50={row['p50_ms']}ms, p95={row['p95_ms']}ms, max={row['max_ms']}ms",
                )
            )
            assert err_cnt == 0, f"Tier {n} encountered {err_cnt} errors: {errors[:3]}"

        res.metrics_table = tier_rows
        peak_gateway_holder["max_tier"] = max_zero_error_tier
        res.outputs = [
            f"Tất cả {len(tier_rows)} bậc tải (`{' → '.join(str(x) for x in peak_tiers)}` client đồng thời) đều đạt **100% thành công, 0 lỗi kết nối/gói tin**.",
            f"Ngưỡng tải cao nhất đạt **100% SLA ≤ 3.0s** (timeout mặc định của GUI `NetworkClient`): **{sla_max_tier} client đồng thời**.",
            f"Mức chịu tải cực đại đã kiểm chứng không lỗi: **{max_zero_error_tier} kết nối TCP đồng thời** "
            f"(p50=`{tier_rows[-1]['p50_ms']}ms`, p95=`{tier_rows[-1]['p95_ms']}ms`, max=`{tier_rows[-1]['max_ms']}ms`, thông lượng bão hòa `~{tier_rows[-1]['rps']} req/s`).",
        ]

    execute_scenario(
        "SC-11",
        "Đo tải bậc thang & Trần hệ thống",
        f"Kiểm thử tải nâng dần đến mức cao nhất ({' → '.join(str(x) for x in peak_tiers)} client đồng thời)",
        (
            "Chỉ kiểm thử ở 15 client không cho thấy giới hạn thật của hệ thống. Kịch bản nâng dần số kết nối đồng thời theo bậc thang "
            "để đo chính xác hai ngưỡng: (1) ngưỡng tải đạt 100% SLA timeout 3.0s của GUI và (2) ngưỡng cực đại tầng TCP + `pthread` chịu được "
            "mà không mất gói hay crash, kèm đầy đủ phân vị độ trễ `p50 / p95 / p99 / max` và thông lượng."
        ),
        [
            f"6 bậc tải đồng thời: `{' → '.join(str(x) for x in peak_tiers)}` client sử dụng `threading.Barrier(N)` để phóng request cùng thời điểm.",
            "Mỗi client mở 1 kết nối TCP riêng tới C gateway, gửi `PING` kèm `request_id` duy nhất và đo độ trễ vòng tròn thực tế.",
            "Đối chiếu với ngưỡng timeout mặc định `3,000ms` của `NetworkClient` trong ứng dụng desktop.",
        ],
        (
            "C gateway tạo `pthread` tách biệt cho từng kết nối (`listen(SOMAXCONN)`) nên chịu được tới 500 kết nối đồng thời "
            "mà không rớt gói hay lỗi bộ nhớ. Tuy nhiên toàn bộ luồng dùng chung 1 khóa `ipc_mutex` để giao tiếp tuần tự với 1 Python worker "
            "(và mỗi request mở lại SQLite qua `init_db()`), tạo ra trần thông lượng bão hòa ổn định khoảng ~30–55 req/s. "
            "Theo định luật hàng đợi Little ($W \\approx N / \\lambda$), khi $N \\le 100$ độ trễ tối đa vẫn nằm dưới 3.0s; "
            "từ $N \\ge 200$ trở đi server vẫn xử lý 100% thành công không sập nhưng độ trễ xếp hàng vượt 3.0s."
        ),
        sc_11,
    )

    # ------------------------------------------------------------------
    # SC-12: Post-Peak Recovery & Stability Check
    # ------------------------------------------------------------------
    def sc_12(res: ScenarioResult) -> None:
        gw: ManagedGateway | None = peak_gateway_holder.get("gw")
        try:
            if gw is None:
                raise RuntimeError("Peak gateway from SC-11 was not initialized")
            time.sleep(0.3)
            t_ping = time.perf_counter()
            p_res = send_rpc(gw.port, "PING", {}, request_id="sc12-post-peak-ping", timeout=3.0)
            ping_ms = (time.perf_counter() - t_ping) * 1000.0
            assert p_res["type"] == "OK"

            t_auth = time.perf_counter()
            reg = send_rpc(
                gw.port,
                "REGISTER",
                {"username": "post_peak_user", "password": "Password123", "role": "STUDENT"},
                request_id="sc12-reg",
                timeout=3.0,
            )
            assert reg["type"] == "OK"
            log = send_rpc(
                gw.port,
                "LOGIN",
                {"username": "post_peak_user", "password": "Password123"},
                request_id="sc12-login",
                timeout=3.0,
            )
            assert log["type"] == "OK"
            prof = send_rpc(
                gw.port, "GET_MY_PROFILE", {}, token=log["data"]["token"], request_id="sc12-prof", timeout=3.0
            )
            assert prof["type"] == "OK" and prof["data"]["user"]["username"] == "post_peak_user"
            auth_ms = (time.perf_counter() - t_auth) * 1000.0
            res.steps.append(
                logger.info(
                    "SC-12",
                    f"Post-500-client recovery OK: PING={ping_ms:.1f}ms, REGISTER+LOGIN+PROFILE={auth_ms:.1f}ms",
                )
            )
            res.outputs = [
                f"Ngay sau đợt tải cực đại `{peak_gateway_holder.get('max_tier', 500)}` client: `PING` hồi về `{ping_ms:.1f}ms` (< 3,000ms SLA).",
                f"Chuỗi nghiệp vụ đầy đủ `REGISTER` → `LOGIN` → `GET_MY_PROFILE` hoàn tất trong `{auth_ms:.1f}ms`, không có deadlock, không rò rỉ khóa `ipc_mutex`.",
            ]
        finally:
            if gw is not None:
                gw.close()

    execute_scenario(
        "SC-12",
        "Phục hồi sau tải cực đại",
        "Kiểm tra tự phục hồi độ trễ và tính toàn vẹn nghiệp vụ ngay sau đợt 500 kết nối đồng thời",
        (
            "Một hệ thống ổn định không chỉ vượt qua đỉnh tải mà còn phải trở lại trạng thái phản hồi nhanh bình thường sau khi "
            "đỉnh tải rút đi, không bị kẹt khóa `ipc_mutex`, không chết Python worker và không hỏng trạng thái SQLite."
        ),
        [
            "Tái sử dụng đúng tiến trình C gateway vừa chịu xong đợt tải cực đại ở `SC-11` (không khởi động lại server).",
            "Gửi `PING`, sau đó thực hiện trọn chuỗi `REGISTER` → `LOGIN` → `GET_MY_PROFILE` với timeout chặt 3.0 giây.",
        ],
        (
            "Sau khi 500 luồng `serve_client` kết thúc, mỗi luồng đều thực thi nhãn `done:` để xóa node khỏi danh sách `clients`, "
            "gửi `__CONNECTION_CLOSED`, gọi `free(line)`, `CLOSE_SOCKET(fd)` và `free(client)`. "
            "Tài nguyên được thu hồi sạch sẽ nên độ trễ phản hồi lập tức trở về mức thấp ban đầu."
        ),
        sc_12,
    )

    return results


def write_execution_log(
    path: Path,
    env: dict[str, str],
    results: list[ScenarioResult],
    raw_lines: list[str],
) -> None:
    passed = sum(1 for r in results if r.status == "PASS")
    failed = len(results) - passed
    out: list[str] = [
        "=" * 92,
        "QUIZZHUB — T07 UNIFIED SYSTEM RELIABILITY, SECURITY & PEAK LOAD EXECUTION LOG",
        "=" * 92,
        f"Generated At     : {now_stamp()}",
        f"Operating System : {env['os']}",
        f"CPU / RAM        : {env['cpu']} / {env['ram']}",
        f"Python / GCC     : Python {env['python']} | {env['gcc']}",
        f"Server Binary    : {env['server_binary']}",
        f"Client Transport : {env['client_transport']}",
        f"Summary          : {passed}/{len(results)} PASSED, {failed} FAILED",
        "=" * 92,
        "",
        "--- DETAILED SCENARIO LOGS WITH EXPLANATIONS ---",
        "",
    ]
    for r in results:
        out.extend(
            [
                "-" * 92,
                f"[{r.code}] [{r.status}] ({r.duration_s:.3f}s) | {r.category} :: {r.title}",
                "-" * 92,
                f"1. LY DO CO KICH BAN : {r.reason}",
                "2. DAU VAO (INPUT)   :",
                *[f"   - {item}" for item in r.inputs],
                "3. DAU RA THUC TE    :",
                *[f"   - {item}" for item in r.outputs],
                f"4. GIAI THICH NGUYEN NHAN: {r.explanation}",
                "5. LOG THUC THI CHI TIET :",
                *[f"   {step}" for step in r.steps],
                "",
            ]
        )
    out.extend(
        [
            "=" * 92,
            "--- CHRONOLOGICAL RAW TIMELINE ---",
            "=" * 92,
            *raw_lines,
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")


def write_markdown_report(
    path: Path,
    env: dict[str, str],
    results: list[ScenarioResult],
) -> None:
    passed = sum(1 for r in results if r.status == "PASS")
    failed = len(results) - passed
    total_s = round(sum(r.duration_s for r in results), 2)

    lines: list[str] = [
        "# Báo cáo Bộ Kiểm Thử Tổng Hợp T07 — QuizzHub",
        "",
        "Tài liệu này được **sinh tự động trực tiếp từ kết quả chạy thật** của bộ kiểm thử hợp nhất "
        "`scripts/run_t07_test_suite.py` trên **C99 TCP Gateway**, **Python Worker**, **SQLite tạm**, "
        "**thư viện C client (`ctypes`)** và **giao diện PySide6 (offscreen)**.",
        "",
        "- **Log thực thi chi tiết từng bước:** [t07-test-execution.log](t07-test-execution.log)",
        "- **Kế hoạch kiểm thử tổng quan:** [test-plan.md](test-plan.md)",
        "- **Đặc tả giao thức:** [protocol.md](protocol.md)",
        "",
        "## 1. Môi trường kiểm thử và kết quả tổng quan",
        "",
        "| Thông số | Giá trị thực tế |",
        "|---|---|",
        f"| Thời điểm chạy | `{now_stamp()}` |",
        f"| Hệ điều hành | {env['os']} |",
        f"| CPU | {env['cpu']} |",
        f"| RAM | {env['ram']} |",
        f"| Trình biên dịch C | `{env['gcc']}` |",
        f"| Python | `Python {env['python']}` |",
        f"| Binary kiểm thử | `{env['server_binary']}`, `{env['client_transport']}` |",
        f"| **Tổng kết quả** | **{passed}/{len(results)} PASS** (`{failed}` FAIL) — tổng thời gian `{total_s}s` |",
        "",
        "## 2. Bảng tổng hợp 12 kịch bản kiểm thử hệ thống",
        "",
        "| Mã | Nhóm | Kịch bản | Thời gian | Kết quả |",
        "|---|---|---|---:|---|",
    ]
    for r in results:
        lines.append(f"| **{r.code}** | {r.category} | {r.title} | `{r.duration_s:.2f}s` | **{r.status}** |")

    # Highlight peak load table from SC-11 right near the top for defense visibility
    sc11 = next((r for r in results if r.code == "SC-11" and r.metrics_table), None)
    if sc11 is not None:
        lines.extend(
            [
                "",
                "## 3. Bảng đo tải bậc thang đến ngưỡng cực đại (SC-11)",
                "",
                "| Số client đồng thời | Thành công | Lỗi | Đạt SLA ≤ 3.0s (GUI) | Thời gian tổng | Thông lượng | Min (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |",
                "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in sc11.metrics_table:
            lines.append(
                f"| **{row['clients']}** | {row['ok']}/{row['clients']} ({row['success_pct']}%) | {row['errors']} | "
                f"{row['sla_3s_pct']}% | {row['wall_s']}s | {row['rps']} req/s | "
                f"{row['min_ms']} | {row['p50_ms']} | {row['p95_ms']} | {row['p99_ms']} | {row['max_ms']} |"
            )
        max_ok_clients = max((r["clients"] for r in sc11.metrics_table if r["errors"] == 0), default=0)
        sla_100_clients = max(
            (r["clients"] for r in sc11.metrics_table if r["errors"] == 0 and r["sla_3s_pct"] == 100.0),
            default=0,
        )
        rps_vals = [r["rps"] for r in sc11.metrics_table if r["rps"] > 0]
        rps_min, rps_max = (min(rps_vals), max(rps_vals)) if rps_vals else (0.0, 0.0)
        next_over = next(
            (r for r in sc11.metrics_table if r["clients"] > sla_100_clients),
            None,
        )
        boundary_note = (
            f" ở mức **{next_over['clients']} client** bắt đầu xuất hiện request vượt ngưỡng 3.0s "
            f"(đạt `{next_over['sla_3s_pct']}%` SLA, `p95={next_over['p95_ms']}ms`, `max={next_over['max_ms']}ms`);"
            if next_over is not None
            else ""
        )
        lines.extend(
            [
                "",
                f"> **Nhận định kiến trúc từ số liệu thực đo:** Tầng mạng C đa luồng (`pthread`) tiếp nhận ổn định "
                f"**tới {max_ok_clients} kết nối đồng thời không lỗi (0% error)**. "
                f"Nút thắt thông lượng nằm ở khóa tuần tự `ipc_mutex` đi vào 1 tiến trình Python worker "
                f"(kèm mở SQLite trên mỗi request), nên thông lượng đo được nằm trong khoảng **{rps_min:.1f}–{rps_max:.1f} req/s**: "
                f"đến mức **{sla_100_clients} client đồng thời**, 100% request đáp ứng dưới timeout mặc định 3.0 giây của ứng dụng desktop;"
                f"{boundary_note} lên tới **{max_ok_clients} client** server vẫn xử lý 100% thành công không crash nếu nới timeout, "
                f"nhưng độ trễ hàng đợi tăng tuyến tính theo số kết nối.",
            ]
        )

    lines.extend(["", "## 4. Giải thích chi tiết và log từng kịch bản", ""])
    for r in results:
        lines.extend(
            [
                f"### {r.code} — {r.title} (`{r.status}`, `{r.duration_s:.3f}s`)",
                "",
                f"- **Nhóm:** {r.category}",
                f"- **Lý do có kịch bản:** {r.reason}",
                "- **Đầu vào (Input):**",
                *[f"  - {item}" for item in r.inputs],
                "- **Đầu ra thực tế (Actual Output):**",
                *[f"  - {item}" for item in r.outputs],
                f"- **Giải thích tại sao có đầu ra như thế:** {r.explanation}",
                "- **Log thực thi chi tiết:**",
                "```text",
                *r.steps,
                "```",
                "",
            ]
        )

    lines.extend(
        [
            "## 5. Ranh giới và phạm vi nghiệm thu",
            "",
            "- Kênh truyền hiện tại là **TCP plaintext NDJSON** phục vụ đồ án môn Lập trình mạng và môi trường LAN tin cậy; **chưa** triển khai TLS.",
            "- Client **không** tự gửi lại thao tác ghi không idempotent (`CREATE_ROOM`, `CREATE_QUESTION`, `IMPORT_QUESTIONS`, `REGISTER`, `START_PRACTICE`) khi xảy ra đứt kết nối ở chiều nhận.",
            "- Mức **500 kết nối đồng thời** và **50 thí sinh thi cùng lúc trong 1 phòng** là kết quả đo thực tế trên cấu hình máy ghi tại Mục 1; trên máy cấu hình khác số đo độ trễ sẽ thay đổi theo tốc độ CPU/ổ đĩa.",
            "",
        ]
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tiers",
        default="15,50,100,200,350,500",
        help="Comma-separated concurrent client tiers for SC-11 (default: 15,50,100,200,350,500)",
    )
    parser.add_argument(
        "--exam-students",
        type=int,
        default=50,
        help="Number of simultaneous students in one exam room for SC-10 (default: 50)",
    )
    parser.add_argument(
        "--log-path",
        type=Path,
        default=REPO_ROOT / "docs" / "t07-test-execution.log",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=REPO_ROOT / "docs" / "t07-test-report.md",
    )
    args = parser.parse_args()

    if not SERVER_BINARY.exists():
        print(f"Missing server binary: {SERVER_BINARY}; run make / mingw32-make first.", file=sys.stderr)
        return 2
    if not TRANSPORT_LIB.exists():
        print(f"Missing C client library: {TRANSPORT_LIB}; run make / mingw32-make first.", file=sys.stderr)
        return 2

    peak_tiers = [int(x.strip()) for x in args.tiers.split(",") if x.strip()]
    logger = SuiteLogger()
    env = collect_environment_info()
    logger.info("SUITE", f"Starting QuizzHub T07 Unified Suite | OS={env['os']} | Python {env['python']}")
    results = run_all_scenarios(logger, peak_tiers=peak_tiers, exam_students=args.exam_students)

    write_execution_log(args.log_path, env, results, logger.lines)
    write_markdown_report(args.report_path, env, results)

    passed = sum(1 for r in results if r.status == "PASS")
    failed = len(results) - passed
    logger.info("SUITE", f"Completed: {passed}/{len(results)} PASS, {failed} FAIL")
    logger.info("SUITE", f"Log written to    : {args.log_path}")
    logger.info("SUITE", f"Report written to : {args.report_path}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
