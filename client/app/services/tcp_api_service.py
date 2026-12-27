"""Qt-facing asynchronous TCP API service running off the GUI thread."""

from __future__ import annotations

import uuid
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from .network_client import NetworkClient, NetworkClientError
from .question_api import QuestionApiMixin
from ..user_messages import api_error_message, transport_error_message


class _TcpRequestWorker(QObject):
    """Owns the blocking C-backed NetworkClient inside a dedicated QThread."""

    response_received = Signal(str, object)
    event_received = Signal(object)
    request_failed = Signal(str, str)

    def __init__(self, host: str, port: int, timeout: float) -> None:
        super().__init__()
        self._client = NetworkClient(host, port, timeout)
        self._client.on_event = self.event_received.emit
        self._active_token: str | None = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(100)
        self._poll_timer.timeout.connect(self.poll_events)
        # Keep persistent TCP socket alive below the server's default 300s idle
        # timeout so push events keep arriving while idle.
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(60_000)
        self._heartbeat_timer.timeout.connect(self.send_heartbeat)

    @Slot()
    def start_polling(self):
        self._poll_timer.start()
        self._heartbeat_timer.start()

    @Slot()
    def send_heartbeat(self) -> None:
        if not self._client.connected or not self._active_token:
            return
        try:
            self._client.request("PING", {}, token=self._active_token)
        except NetworkClientError:
            self._client.close()

    @Slot()
    def poll_events(self):
        try:
            for _ in range(32):
                message = self._client.receive()
                if message is None:
                    break
                if self._client.is_event(message):
                    self.event_received.emit(message)
        except NetworkClientError:
            self._client.close()


    @Slot(str, int)
    def set_endpoint(self, host: str, port: int) -> None:
        try:
            self._client.set_endpoint(host, port)
        except ValueError:
            pass

    @Slot(str, str, object, object)
    def execute(
        self, request_id: str, request_type: str, payload: object, token: object
    ) -> None:
        try:
            response = self._client.request(
                request_type,
                payload if isinstance(payload, dict) else {},
                request_id=request_id,
                token=token if isinstance(token, str) else None,
            )
        except NetworkClientError as error:
            self.request_failed.emit(request_id, str(error))
            return
        if isinstance(response, dict) and response.get("type") == "OK":
            if request_type == "LOGIN":
                data = response.get("data")
                if isinstance(data, dict) and isinstance(data.get("token"), str):
                    self._active_token = data["token"]
            elif request_type == "LOGOUT":
                self._active_token = None
        self.response_received.emit(request_id, response)

    @Slot()
    def close(self) -> None:
        self._poll_timer.stop()
        self._heartbeat_timer.stop()
        self._active_token = None
        self._client.close()


class TcpApiService(QObject, QuestionApiMixin):
    """Non-blocking Qt service layer backed by the C TCP transport library.

    Every request is queued to the dedicated worker QThread and returns a
    request ID immediately so the PySide6 UI thread never freezes on socket I/O.
    """

    request_succeeded = Signal(str, object)
    event_received = Signal(object)
    request_failed = Signal(str, str)
    _submit = Signal(str, str, object, object)
    _endpoint_changed = Signal(str, int)
    _shutdown = Signal()

    def __init__(
        self, host: str = "127.0.0.1", port: int = 5050, timeout: float = 3.0
    ) -> None:
        super().__init__()
        self._host = host
        self._port = port
        self._token: str | None = None
        self._pending_types: dict[str, str] = {}
        self._thread = QThread(self)
        self._worker = _TcpRequestWorker(host, port, timeout)
        self._worker.moveToThread(self._thread)
        self._submit.connect(self._worker.execute, Qt.QueuedConnection)
        self._endpoint_changed.connect(self._worker.set_endpoint, Qt.QueuedConnection)
        self._shutdown.connect(self._worker.close, Qt.BlockingQueuedConnection)
        self._worker.response_received.connect(self._handle_response)
        self._worker.request_failed.connect(self._handle_transport_failure)
        self._worker.event_received.connect(self.event_received)
        self._thread.started.connect(self._worker.start_polling)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.start()

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    def set_endpoint(self, host: str, port: int) -> None:
        clean_host = host.strip()
        if not clean_host or not (1 <= port <= 65535):
            raise ValueError("Địa chỉ máy chủ hoặc cổng kết nối chưa hợp lệ.")
        self._host = clean_host
        self._port = port
        self._endpoint_changed.emit(clean_host, port)

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def authenticated(self) -> bool:
        return self._token is not None

    def close(self) -> None:
        """Stop the worker thread and close its persistent TCP socket."""
        if not self._thread.isRunning():
            return
        self._shutdown.emit()
        self._thread.quit()
        self._thread.wait(2000)

    def request(
        self,
        request_type: str,
        payload: dict[str, Any] | None = None,
        *,
        authenticated: bool = False,
    ) -> str:
        request_id = str(uuid.uuid4())
        self._pending_types[request_id] = request_type
        if authenticated and self._token is None:
            QTimer.singleShot(
                0,
                lambda: self._handle_transport_failure(request_id, "No active session"),
            )
            return request_id
        self._submit.emit(
            request_id,
            request_type,
            payload or {},
            self._token if authenticated else None,
        )
        return request_id

    def ping(self) -> str:
        return self.request("PING", {})

    def register(self, username: str, password: str, role: str) -> str:
        return self.request(
            "REGISTER", {"username": username, "password": password, "role": role}
        )

    def login(self, username: str, password: str) -> str:
        return self.request("LOGIN", {"username": username, "password": password})

    def logout(self) -> str:
        return self.request("LOGOUT", {}, authenticated=True)

    def create_room(
        self,
        name: str,
        duration_seconds: int,
        rules: list[dict[str, Any]],
    ) -> str:
        return self.request(
            "CREATE_ROOM",
            {
                "name": name,
                "duration_seconds": duration_seconds,
                "rules": rules,
            },
            authenticated=True,
        )

    def list_rooms(self) -> str:
        return self.request("LIST_ROOMS", {}, authenticated=True)

    def join_room(self, room_id: int) -> str:
        return self.request("JOIN_ROOM", {"room_id": room_id}, authenticated=True)

    def get_room_lobby(self, room_id: int) -> str:
        return self.request(
            "GET_ROOM_LOBBY",
            {"room_id": room_id},
            authenticated=True,
        )

    def start_room(self, room_id: int) -> str:
        return self.request("START_ROOM", {"room_id": room_id}, authenticated=True)

    def get_exam(self, room_id: int) -> str:
        return self.request("GET_EXAM", {"room_id": room_id}, authenticated=True)

    def get_my_active_exam(self) -> str:
        return self.request("GET_MY_ACTIVE_EXAM", {}, authenticated=True)

    def save_answer(self, room_id: int, question_id: int, option_id: int) -> str:
        return self.request(
            "SAVE_ANSWER",
            {
                "room_id": room_id,
                "question_id": question_id,
                "option_id": option_id,
            },
            authenticated=True,
        )

    def submit_exam(self, room_id: int) -> str:
        return self.request("SUBMIT_EXAM", {"room_id": room_id}, authenticated=True)

    def end_room(self, room_id: int) -> str:
        return self.request("END_ROOM", {"room_id": room_id}, authenticated=True)

    def get_room_results(self, room_id: int) -> str:
        return self.request(
            "GET_ROOM_RESULTS", {"room_id": room_id}, authenticated=True
        )

    def start_practice(
        self,
        topic: str,
        difficulty: str,
        question_count: int,
        duration_seconds: int,
    ) -> str:
        return self.request(
            "START_PRACTICE",
            {
                "topic": topic,
                "difficulty": difficulty,
                "question_count": question_count,
                "duration_seconds": duration_seconds,
            },
            authenticated=True,
        )

    def save_practice_answer(
        self,
        attempt_id: int,
        question_id: int,
        selected_option_position: int,
    ) -> str:
        return self.request(
            "SAVE_PRACTICE_ANSWER",
            {
                "attempt_id": attempt_id,
                "question_id": question_id,
                "selected_option_position": selected_option_position,
            },
            authenticated=True,
        )

    def submit_practice(self, attempt_id: int) -> str:
        return self.request(
            "SUBMIT_PRACTICE",
            {"attempt_id": attempt_id},
            authenticated=True,
        )

    def get_my_history(self, *, limit: int = 20, offset: int = 0) -> str:
        return self.request("GET_MY_HISTORY", {"limit": limit, "offset": offset}, authenticated=True)

    def list_activity_logs(self, filters: dict[str, Any], *, limit: int = 25, offset: int = 0) -> str:
        return self.request("LIST_ACTIVITY_LOGS", {**filters, "limit": limit, "offset": offset}, authenticated=True)

    def get_my_stats(self) -> str:
        return self.request("GET_MY_STATS", {}, authenticated=True)

    def get_my_profile(self) -> str:
        return self.request("GET_MY_PROFILE", {}, authenticated=True)

    def update_my_profile(
        self,
        *,
        display_name: str | None = None,
        current_password: str | None = None,
        new_password: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {}
        if display_name is not None:
            payload["display_name"] = display_name
        if current_password is not None:
            payload["current_password"] = current_password
        if new_password is not None:
            payload["new_password"] = new_password
        return self.request("UPDATE_MY_PROFILE", payload, authenticated=True)

    def import_questions(self, questions: list[dict[str, Any]]) -> str:
        return self.request("IMPORT_QUESTIONS", {"questions": questions}, authenticated=True)

    def get_leaderboard(self, room_id: int, *, limit: int = 20, offset: int = 0) -> str:
        return self.request(
            "GET_LEADERBOARD",
            {"room_id": room_id, "limit": limit, "offset": offset},
            authenticated=True,
        )

    @Slot(str, object)
    def _handle_response(self, request_id: str, raw_response: object) -> None:
        request_type = self._pending_types.pop(request_id, "")
        if not isinstance(raw_response, dict):
            self.request_failed.emit(request_id, "Không đọc được phản hồi từ máy chủ. Vui lòng thử lại.")
            return
        if raw_response.get("type") != "OK":
            error = raw_response.get("error")
            if isinstance(error, dict):
                code = error.get("code", "ERROR")
                message = error.get("message", "Request failed")
                self.request_failed.emit(request_id, api_error_message(code, message, request_type))
            else:
                self.request_failed.emit(
                    request_id, "Máy chủ phản hồi chưa hợp lệ. Vui lòng thử lại sau."
                )
            return
        if request_type == "LOGIN":
            data = raw_response.get("data")
            token = data.get("token") if isinstance(data, dict) else None
            if not isinstance(token, str) or not token:
                self.request_failed.emit(
                    request_id, "Chưa thể xác nhận đăng nhập. Vui lòng thử đăng nhập lại."
                )
                return
            self._token = token
        elif request_type == "LOGOUT":
            self._token = None
        self.request_succeeded.emit(request_id, raw_response)

    @Slot(str, str)
    def _handle_transport_failure(self, request_id: str, message: str) -> None:
        self._pending_types.pop(request_id, None)
        self.request_failed.emit(request_id, transport_error_message(message))
