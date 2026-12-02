"""TCP socket HTTP & SSE server for the family food-management project.

Pure Controller / Network Layer (Python standard library only):
- Never imports `server.database` directly.
- Routes all REST calls to `server.core_services` (which delegates to `server.models`).
- Streams live Server-Sent Events (`GET /api/events`) with `inventory_updated`
  notifications whenever inventory or simulation state changes.

Run from the repository root with::

    python server/tcp_server.py
"""

from __future__ import annotations

import importlib
import inspect
import json
import logging
import os
import queue
import re
import select
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit


HOST = os.environ.get("HOST", "0.0.0.0")
try:
    PORT = int(os.environ.get("PORT", "8080"))
except ValueError:
    PORT = 8080
_ACTIVE_PORT = PORT
BACKLOG = 50
RECV_SIZE = 4096
MAX_HEADER_BYTES = 64 * 1024
MAX_BODY_BYTES = 4 * 1024 * 1024
CLIENT_TIMEOUT_SECONDS = 25
SSE_HEARTBEAT_SECONDS = 15.0

LOGGER = logging.getLogger("food_management.tcp_server")
PROJECT_ROOT = Path(__file__).resolve().parent.parent

_STATIC_ROOT_CANDIDATES = (
    PROJECT_ROOT / "client",
    PROJECT_ROOT / "uidukien",
    PROJECT_ROOT / "TongHopvaTest" / "client",
)
_STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".apk": "application/vnd.android.package-archive",
}


class HttpRequestError(Exception):
    """An invalid or incomplete HTTP request received from a client."""

    def __init__(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        super().__init__(message)
        self.status = int(status)


class ServiceUnavailableError(Exception):
    """Raised when the core-services module is not ready."""


def _local_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _resolve_client_ip(headers: dict[str, str], client_address: tuple[str, int]) -> str:
    """Resolve real client IP behind Render/reverse proxy (X-Forwarded-For) or direct TCP peer."""
    xff = headers.get("x-forwarded-for", "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    real_ip = headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    return client_address[0]


def _infer_device_name(query_device: str, user_agent: str, ip_address: str) -> str:
    clean = query_device.strip()
    if clean:
        return clean
    ua = (user_agent or "").lower()
    if "iphone" in ua:
        return "iPhone (Mobile LAN)"
    if "ipad" in ua:
        return "iPad (Mobile LAN)"
    if "android" in ua:
        return "Android (Mobile LAN)"
    if "mobile" in ua:
        return "Điện thoại (Mobile LAN)"
    if ip_address in ("127.0.0.1", "::1"):
        return "Trình duyệt Máy chủ (Localhost)"
    return f"Thiết bị LAN ({ip_address})"


class SseBroker:
    """Thread-safe fan-out broker for Server-Sent Events (SSE) clients with live session tracking."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[dict[str, Any]] = []

    def subscribe(
        self,
        *,
        client_id: str = "",
        device_name: str = "Web Client",
        ip_address: str = "127.0.0.1",
        role: str = "client",
        client_sock: socket.socket | None = None,
    ) -> tuple[queue.Queue[tuple[str, dict[str, Any]]], str]:
        sub_queue: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=128)
        cid = client_id.strip() or f"sse-{uuid.uuid4().hex[:8]}"
        now = _local_timestamp()
        entry = {
            "client_id": cid,
            "device_name": device_name,
            "ip_address": ip_address,
            "role": role,
            "connected_at": now,
            "last_seen_at": now,
            "status": "Connected",
            "queue": sub_queue,
            "sock": client_sock,
        }
        stale_socks: list[socket.socket] = []
        is_mobile_like = role != "server" and (
            cid.startswith("mob-") or "(APK)" in device_name or "(Mobile" in device_name
        )
        with self._lock:
            kept = []
            for existing in self._subscribers:
                same_id = existing["client_id"] == cid
                same_mobile_device = (
                    is_mobile_like
                    and existing.get("role", "client") != "server"
                    and existing.get("device_name") == device_name
                    and existing.get("ip_address") == ip_address
                )
                if same_id or same_mobile_device:
                    old_sock = existing.get("sock")
                    if old_sock is not None and old_sock is not client_sock:
                        stale_socks.append(old_sock)
                else:
                    kept.append(existing)
            kept.append(entry)
            self._subscribers = kept
        # Silently close any replaced ghost SSE socket so reopened APKs / refreshed tabs never duplicate
        for s in stale_socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass
        return sub_queue, cid

    def touch(self, sub_queue: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        now = _local_timestamp()
        with self._lock:
            for entry in self._subscribers:
                if entry["queue"] is sub_queue:
                    entry["last_seen_at"] = now
                    break

    def touch_by_ip(self, ip_address: str) -> None:
        now = _local_timestamp()
        with self._lock:
            for entry in self._subscribers:
                if entry["ip_address"] == ip_address and entry.get("role", "client") != "server":
                    entry["last_seen_at"] = now

    def unsubscribe(self, sub_queue: queue.Queue[tuple[str, dict[str, Any]]]) -> dict[str, Any] | None:
        removed: dict[str, Any] | None = None
        with self._lock:
            remaining = []
            for entry in self._subscribers:
                if entry["queue"] is sub_queue:
                    removed = entry
                else:
                    remaining.append(entry)
            self._subscribers = remaining
        return removed

    def disconnect_client(self, client_id: str) -> dict[str, Any] | None:
        target_socks: list[socket.socket] = []
        removed_entry: dict[str, Any] | None = None
        with self._lock:
            remaining = []
            for entry in self._subscribers:
                if entry["client_id"] == client_id:
                    removed_entry = entry
                    if entry.get("sock") is not None:
                        target_socks.append(entry["sock"])
                else:
                    remaining.append(entry)
            self._subscribers = remaining
        kick_frame = _format_sse_event(
            "kicked",
            {
                "action": "kicked",
                "client_id": client_id,
                "message": "Phiên của bạn đã bị ngắt kết nối từ Server Console.",
                "timestamp": _utc_timestamp(),
            },
        )
        for s in target_socks:
            try:
                s.sendall(kick_frame)
            except OSError:
                pass
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass
        return removed_entry

    def get_connected_clients(self) -> list[dict[str, Any]]:
        with self._lock:
            raw_clients = [
                {
                    "client_id": e["client_id"],
                    "device_name": e["device_name"],
                    "ip_address": e["ip_address"],
                    "connected_at": e["connected_at"],
                    "last_seen_at": e["last_seen_at"],
                    "status": e["status"],
                }
                for e in self._subscribers
                if e.get("role", "client") not in ("server", "admin")
            ]
        with _ADMIN_LOCK:
            for item in raw_clients:
                cid = item["client_id"]
                r_info = _RESTRICTED_CLIENTS.get(cid)
                item["restricted"] = bool(r_info)
                item["restricted_reason"] = str(r_info.get("reason", "")) if r_info else ""
                item["warning_count"] = int(_CLIENT_WARNING_COUNTS.get(cid, 0))
        return raw_clients

    def publish(self, event_name: str, data: dict[str, Any]) -> int:
        with self._lock:
            queues = [e["queue"] for e in self._subscribers]
        delivered = 0
        for sub_queue in queues:
            try:
                sub_queue.put_nowait((event_name, data))
                delivered += 1
            except queue.Full:
                pass
        return delivered

    def publish_to_role(self, target_role: str, event_name: str, data: dict[str, Any]) -> int:
        with self._lock:
            queues = [e["queue"] for e in self._subscribers if e.get("role", "client") == target_role]
        delivered = 0
        for sub_queue in queues:
            try:
                sub_queue.put_nowait((event_name, data))
                delivered += 1
            except queue.Full:
                pass
        return delivered

    def publish_to_client(self, client_id: str, event_name: str, data: dict[str, Any]) -> int:
        with self._lock:
            queues = [e["queue"] for e in self._subscribers if e.get("client_id") == client_id]
        delivered = 0
        for sub_queue in queues:
            try:
                sub_queue.put_nowait((event_name, data))
                delivered += 1
            except queue.Full:
                pass
        return delivered

    def find_client_by_id(self, client_id: str) -> dict[str, Any] | None:
        with self._lock:
            for entry in self._subscribers:
                if entry.get("client_id") == client_id:
                    return {
                        "client_id": entry["client_id"],
                        "device_name": entry["device_name"],
                        "ip_address": entry["ip_address"],
                    }
        return None

    def find_device_by_ip(self, ip_address: str) -> str:
        with self._lock:
            for entry in reversed(self._subscribers):
                if entry.get("role", "client") not in ("server", "admin") and entry.get("ip_address") == ip_address:
                    return str(entry.get("device_name") or ip_address)
        return ""

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


_ADMIN_LOCK = threading.Lock()
_RESTRICTED_CLIENTS: dict[str, dict[str, str]] = {}
_CLIENT_WARNING_COUNTS: dict[str, int] = {}
_ADMIN_NOTICES: deque[dict[str, Any]] = deque(maxlen=60)
_ADMIN_NOTICE_SEQ = 0

_CLIENT_WRITE_ENDPOINTS = frozenset(
    {
        "/api/food/add",
        "/api/food/update",
        "/api/food/use",
        "/api/food/adjust",
        "/api/food/delete",
        "/api/catalogs/category/save",
        "/api/catalogs/category/delete",
        "/api/catalogs/unit/save",
        "/api/catalogs/unit/delete",
        "/api/catalogs/location/save",
        "/api/catalogs/location/delete",
        "/api/recipes/save",
        "/api/recipes/delete",
    }
)


def _record_admin_notice(
    *,
    severity: str,
    target_client_id: str,
    target_device_name: str,
    title: str,
    message: str,
    sender: str = "Quản trị viên (Admin)",
) -> dict[str, Any]:
    global _ADMIN_NOTICE_SEQ
    sev = severity.strip().lower()
    if sev not in ("info", "warning", "urgent"):
        sev = "warning"
    with _ADMIN_LOCK:
        _ADMIN_NOTICE_SEQ += 1
        notice = {
            "id": f"adm-{_ADMIN_NOTICE_SEQ}",
            "severity": sev,
            "target_client_id": target_client_id,
            "target_device_name": target_device_name,
            "title": title.strip()[:120] or "Cảnh báo từ Quản trị viên",
            "message": message.strip()[:400],
            "sender": sender.strip()[:80] or "Quản trị viên (Admin)",
            "timestamp": _local_timestamp(),
        }
        _ADMIN_NOTICES.appendleft(notice)
        if target_client_id != "ALL":
            _CLIENT_WARNING_COUNTS[target_client_id] = _CLIENT_WARNING_COUNTS.get(target_client_id, 0) + 1
    return notice


def _get_admin_overview() -> dict[str, Any]:
    clients = SSE_BROKER.get_connected_clients()
    with _ADMIN_LOCK:
        restricted_list = [
            {"client_id": cid, **meta} for cid, meta in _RESTRICTED_CLIENTS.items()
        ]
        notices_list = list(_ADMIN_NOTICES)
    return {
        "ok": True,
        "connected_clients": clients,
        "restricted_clients": restricted_list,
        "notices": notices_list,
        "active_warnings_count": len(notices_list),
        "restricted_count": len(restricted_list),
        "server_time": _local_timestamp(),
    }


def _check_client_restricted(
    method: str,
    path: str,
    req_headers: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    if method != "POST" or path not in _CLIENT_WRITE_ENDPOINTS:
        return None
    hdrs = req_headers or {}
    role = hdrs.get("x-client-role", "client").strip().lower()
    if role in ("server", "admin"):
        return None
    cid = hdrs.get("x-client-id", "").strip()
    if not cid:
        return None
    with _ADMIN_LOCK:
        info = _RESTRICTED_CLIENTS.get(cid)
    if not info:
        return None
    reason = info.get("reason") or "Admin đang bật chế độ Chỉ xem cho thiết bị này."
    return (
        HTTPStatus.FORBIDDEN,
        {
            "error": f"Thiết bị đang bị Quản trị viên hạn chế quyền ghi (chế độ Chỉ xem). Lý do: {reason}",
            "code": "ADMIN_RESTRICTED",
            "restricted_reason": reason,
        },
    )


SSE_BROKER = SseBroker()

_TRACE_LOCK = threading.Lock()
_SERVER_TRACES: deque[dict[str, Any]] = deque(maxlen=120)
_TRACE_SEQ = 0


def _get_recent_traces(limit: int = 40) -> list[dict[str, Any]]:
    with _TRACE_LOCK:
        return list(_SERVER_TRACES)[:limit]


def _summarize_api_trace(
    method: str,
    path: str,
    payload: dict[str, Any],
    status: int,
    result: Any,
) -> str:
    if status >= 400:
        err = result.get("error") if isinstance(result, dict) else str(result or "")
        return f"HTTP {status} · {err or 'Yêu cầu thất bại'}"

    if path == "/api/food/add":
        name = payload.get("food_name") or (result.get("food_name") if isinstance(result, dict) else "") or f"food#{payload.get('food_id', '?')}"
        qty = payload.get("quantity", payload.get("current_quantity", ""))
        return f"Client gửi lên Server -> Đã ghi CSDL (INSERT): Nhập kho mới '{name}' (SL: {qty}) -> Phát sóng SSE"
    if path == "/api/food/use":
        qty = payload.get("quantity", payload.get("quantity_used", ""))
        item_id = payload.get("item_id", "?")
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Client gửi lên Server -> Đã ghi CSDL (ACID RLock): Xuất dùng lô #{item_id}{label} (SL: -{qty}) -> Phát sóng SSE"
    if path == "/api/food/update":
        return f"Client gửi lên Server -> Đã ghi CSDL (UPDATE): Sửa thông tin lô #{payload.get('item_id', '?')} -> Phát sóng SSE"
    if path == "/api/food/adjust":
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Client gửi lên Server -> Đã ghi CSDL (ADJUST): Kiểm kê lô #{payload.get('item_id', '?')}{label} -> SL mới: {payload.get('new_quantity', payload.get('quantity', '?'))} -> Phát sóng SSE"
    if path == "/api/food/delete":
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Client gửi lên Server -> Đã ghi CSDL (SOFT DELETE): Hủy lô #{payload.get('item_id', '?')}{label} (lưu Audit Trail) -> Phát sóng SSE"
    if path == "/api/fefo":
        cnt = len(result.get("items", [])) if isinstance(result, dict) else (len(result) if isinstance(result, list) else 0)
        return f"Tính toán xếp hạng FEFO -> trả {cnt} lô thực phẩm"
    if path == "/api/inventory":
        cnt = len(result.get("items", [])) if isinstance(result, dict) else (len(result) if isinstance(result, list) else 0)
        return f"Truy vấn danh sách tồn kho -> {cnt} lô"
    if path == "/api/alerts":
        if isinstance(result, dict):
            e = len(result.get("expired_items", []))
            s = len(result.get("expiring_soon_items", []))
            l = len(result.get("low_stock_items", []))
            return f"Quét cảnh báo kép -> {e} hết hạn, {s} sắp hết hạn, {l} sắp hết tồn"
        return "Quét cảnh báo hết hạn & tồn kho thấp"
    if path == "/api/shopping-list":
        return "Tạo danh sách đi chợ thông minh gom 3 quầy siêu thị"
    if path == "/api/recipes/suggest":
        cnt = len(result) if isinstance(result, list) else len(result.get("recipes", [])) if isinstance(result, dict) else 0
        return f"Gợi ý món ăn cứu đồ cận hạn (FEFO Match Score) -> {cnt} món"
    if path == "/api/recipes":
        return "Tải danh sách công thức món ăn"
    if path == "/api/catalogs":
        return "Tải danh mục loại, đơn vị, vị trí & thực phẩm"
    if path == "/api/audit-log":
        cnt = len(result) if isinstance(result, list) else len(result.get("logs", [])) if isinstance(result, dict) else 0
        return f"Truy xuất nhật ký biến động kho (Audit Trail) -> {cnt} bản ghi"
    if path == "/api/simulation/date":
        return f"Gửi lên Server -> Đã ghi CSDL: Đổi mốc ngày FEFO sang {payload.get('simulation_date') or payload.get('new_date') or '?'} -> Phát sóng SSE"
    if path == "/api/system/config":
        return "Gửi lên Server -> Đã ghi CSDL: Lưu cấu hình ngưỡng FEFO & hệ thống -> Phát sóng SSE"
    if path == "/api/system/snapshot":
        return "Gửi lên Server -> Đã tạo bản sao lưu CSDL Snapshot (seed_backup.db)"
    if path == "/api/system/reset":
        return "Gửi lên Server -> Đã ghi CSDL: Khôi phục dữ liệu mẫu 1 chạm (Quick Reset) -> Phát sóng SSE"
    if path == "/api/system/runtime-control":
        return "Điều khiển Runtime Server (Listener/DB/Fault)"
    if path == "/api/system/disconnect-client":
        return f"Ngắt phiên kết nối client_id={payload.get('client_id', '?')}"
    if path == "/api/ai/scan":
        if isinstance(result, dict) and result.get("recognized"):
            fields = result.get("suggested_fields") or {}
            fname = fields.get("food_name") or "Thực phẩm"
            conf = int(round(float(result.get("confidence") or 0) * 100))
            return f"Client gửi ảnh lên Server -> Gemini AI Vision nhận diện '{fname}' ({conf}%)"
        err = result.get("error_message") if isinstance(result, dict) else ""
        return f"Client gửi ảnh lên Server -> AI Vision chưa đọc được ({err or 'ảnh mờ'})"
    if path.startswith("/api/catalogs/") or path.startswith("/api/recipes/"):
        return f"Client gửi lên Server -> Đã ghi CSDL: Cập nhật danh mục/công thức ({path}) -> Phát sóng SSE"
    return f"Xử lý {method} {path} -> HTTP {status}"


def _record_server_trace(
    *,
    method: str,
    path: str,
    status: int,
    latency_ms: float,
    client_ip: str,
    req_headers: dict[str, str],
    payload: dict[str, Any],
    result: Any,
) -> None:
    global _TRACE_SEQ
    if method in ("OPTIONS", "HEAD"):
        return
    # Skip high-frequency status/sync polling noise unless it failed or explicitly requested
    if path == "/api/status" and status < 400 and req_headers.get("x-explicit-action") != "1":
        return
    if path == "/api/sync-state" and status < 400:
        if isinstance(result, dict) and result.get("unchanged"):
            return
        if req_headers.get("x-explicit-action") != "1":
            return
    # Skip internal Server Console hydration GETs so the trace highlights real Client/Mutation activity
    client_role = req_headers.get("x-client-role", "").strip().lower()
    if client_role == "server" and method == "GET" and status < 400:
        return

    actor_from_payload = str(payload.get("actor_device", "")).strip() if isinstance(payload, dict) else ""
    device = actor_from_payload or (
        "Server Console" if client_role == "server" else (SSE_BROKER.find_device_by_ip(client_ip) or f"Client ({client_ip})")
    )
    summary = _summarize_api_trace(method, path, payload, status, result)

    with _TRACE_LOCK:
        _TRACE_SEQ += 1
        entry = {
            "id": f"srv-trace-{_TRACE_SEQ}",
            "timestamp": _local_timestamp(),
            "method": method,
            "path": path,
            "action": f"{method} {path}",
            "status_code": int(status),
            "status": "ERROR" if int(status) >= 400 else "OK",
            "latency_ms": max(1, int(round(latency_ms))),
            "client_ip": client_ip,
            "device": device,
            "payload_summary": f"{summary} ({client_ip})",
        }
        _SERVER_TRACES.appendleft(entry)

    SSE_BROKER.publish_to_role("server", "server_trace", entry)

_RUNTIME_LOCK = threading.Lock()
_VALID_FAULTS = {"NONE", "TIMEOUT", "NETWORK_DROP", "DB_ERROR", "CONFLICT_STALE_STOCK"}
_RUNTIME_STATE: dict[str, Any] = {
    "server_running": True,
    "db_healthy": True,
    "force_next_error": "NONE",
}


def _get_runtime_state() -> dict[str, Any]:
    with _RUNTIME_LOCK:
        return dict(_RUNTIME_STATE)


def _update_runtime_state(patch: dict[str, Any]) -> dict[str, Any]:
    with _RUNTIME_LOCK:
        if "server_running" in patch:
            _RUNTIME_STATE["server_running"] = bool(patch["server_running"])
        if "db_healthy" in patch:
            _RUNTIME_STATE["db_healthy"] = bool(patch["db_healthy"])
        if "force_next_error" in patch:
            mode = str(patch["force_next_error"]).strip().upper()
            if mode not in _VALID_FAULTS:
                raise HttpRequestError(f"Chế độ tiêm lỗi không hợp lệ: {mode}")
            _RUNTIME_STATE["force_next_error"] = mode
        return dict(_RUNTIME_STATE)


def _maybe_inject_runtime_fault(
    method: str,
    path: str,
    req_headers: dict[str, str],
) -> tuple[int, dict[str, Any]] | None:
    """Enforce Server Console pause, DB fault simulation, and one-shot fault injection for Clients."""
    if req_headers.get("x-client-role", "").strip().lower() == "server":
        return None
    if path in (
        "/api/status",
        "/api/sync-state",
        "/api/events",
        "/api/system/runtime-control",
        "/api/system/disconnect-client",
    ):
        return None

    consumed_fault: str | None = None
    with _RUNTIME_LOCK:
        if not _RUNTIME_STATE["server_running"]:
            return (
                HTTPStatus.SERVICE_UNAVAILABLE,
                {
                    "error": "Desktop Server Listener đang tạm dừng từ Server Console. Vui lòng bật lại Server.",
                    "code": "SERVER_STOPPED",
                },
            )
        if not _RUNTIME_STATE["db_healthy"]:
            return (
                HTTPStatus.SERVICE_UNAVAILABLE,
                {
                    "error": "Mất kết nối CSDL SQLite (đang giả lập sự cố DB từ Server Console).",
                    "code": "DB_ERROR",
                },
            )
        fault = str(_RUNTIME_STATE["force_next_error"])
        if fault != "NONE":
            is_explicit_get = req_headers.get("x-explicit-action", "") == "1"
            is_client_mutation = method == "POST"
            applies = (
                (fault == "CONFLICT_STALE_STOCK" and method == "POST" and path == "/api/food/use")
                or (fault != "CONFLICT_STALE_STOCK" and (is_client_mutation or is_explicit_get))
            )
            if applies:
                consumed_fault = fault
                _RUNTIME_STATE["force_next_error"] = "NONE"

    if consumed_fault is None:
        return None

    SSE_BROKER.publish(
        "runtime_changed",
        {
            "action": "fault_triggered",
            "fault": consumed_fault,
            "path": path,
            "runtime_control": _get_runtime_state(),
            "timestamp": _utc_timestamp(),
        },
    )
    if consumed_fault == "TIMEOUT":
        time.sleep(1.5)
        return (
            HTTPStatus.GATEWAY_TIMEOUT,
            {
                "error": "Hết thời gian chờ phản hồi từ TCP Server (Request Timeout — Tiêm lỗi).",
                "code": "TIMEOUT",
            },
        )
    if consumed_fault == "NETWORK_DROP":
        return (
            HTTPStatus.BAD_GATEWAY,
            {
                "error": "Mất kết nối mạng LAN tới TCP Server giữa chừng (NETWORK_DROP — Tiêm lỗi).",
                "code": "NETWORK_DROP",
            },
        )
    if consumed_fault == "DB_ERROR":
        return (
            HTTPStatus.INTERNAL_SERVER_ERROR,
            {
                "error": "Lỗi truy vấn CSDL SQLite trên máy chủ (DB_ERROR — Tiêm lỗi).",
                "code": "DB_ERROR",
            },
        )
    if consumed_fault == "CONFLICT_STALE_STOCK":
        return (
            HTTPStatus.CONFLICT,
            {
                "error": "Xung đột tồn kho: Thiết bị khác vừa xuất dùng lô này trước yêu cầu của bạn (CONFLICT_STALE_STOCK).",
                "code": "CONFLICT_STALE_STOCK",
            },
        )
    return None


def _find_static_root() -> Path | None:
    """Find the first supported frontend folder containing index.html, independent of cwd."""
    env_static = os.environ.get("FEFO_STATIC_ROOT", "").strip()
    if env_static:
        env_path = Path(env_static)
        if env_path.is_dir() and (env_path / "index.html").is_file():
            return env_path.resolve()
    for candidate in _STATIC_ROOT_CANDIDATES:
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate.resolve()
    return None


def _serve_static(path: str) -> tuple[int, bytes, str]:
    """Serve a file from the discovered frontend folder without path traversal."""
    if path in ("/download/FEFO-Mobile.apk", "/app.apk", "/FEFO-Mobile.apk"):
        env_apk = os.environ.get("FEFO_APK_PATH", "").strip()
        apk_candidates = []
        if env_apk:
            apk_candidates.append(Path(env_apk))
        apk_candidates.append(PROJECT_ROOT / "android-app" / "FEFO-Mobile.apk")
        for cand in apk_candidates:
            apk_path = cand.resolve()
            if apk_path.is_file():
                try:
                    return HTTPStatus.OK, apk_path.read_bytes(), "application/vnd.android.package-archive"
                except OSError:
                    return HTTPStatus.INTERNAL_SERVER_ERROR, b"Could not read APK.", "text/plain; charset=utf-8"
        return HTTPStatus.NOT_FOUND, b"APK not built yet.", "text/plain; charset=utf-8"

    static_root = _find_static_root()
    if static_root is None:
        return (
            HTTPStatus.NOT_FOUND,
            b"Frontend not found. Expected client/, uidukien/, or TongHopvaTest/client/.",
            "text/plain; charset=utf-8",
        )

    if path in ("/", "/client", "/web", "/server", "/admin"):
        relative = "index.html"
    elif path == "/mobile":
        relative = "mobile/index.html"
    else:
        relative = unquote(path).lstrip("/").replace("\\", "/")
    target = (static_root / relative).resolve()
    try:
        target.relative_to(static_root)
    except ValueError:
        return HTTPStatus.NOT_FOUND, b"Resource not found.", "text/plain; charset=utf-8"
    if not target.is_file():
        return HTTPStatus.NOT_FOUND, b"Resource not found.", "text/plain; charset=utf-8"
    try:
        content = target.read_bytes()
    except OSError:
        return HTTPStatus.INTERNAL_SERVER_ERROR, b"Could not read resource.", "text/plain; charset=utf-8"
    content_type = _STATIC_CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return HTTPStatus.OK, content, content_type


def _static_response(status: int, body: bytes, content_type: str) -> bytes:
    """Build one complete HTTP/1.1 response for a static frontend asset."""
    reason = HTTPStatus(status).phrase if status in HTTPStatus._value2member_map_ else "Unknown"
    cache_header = (
        "no-store, no-cache, must-revalidate, max-age=0"
        if content_type.startswith("text/html")
        else "no-cache"
    )
    response_headers = {
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
        "Connection": "close",
        "Cache-Control": cache_header,
        "X-Content-Type-Options": "nosniff",
    }
    if content_type == "application/vnd.android.package-archive":
        response_headers["Content-Disposition"] = 'attachment; filename="FEFO-Mobile.apk"'
    head = [f"HTTP/1.1 {status} {reason}\r\n"]
    head.extend(f"{key}: {value}\r\n" for key, value in response_headers.items())
    head.append("\r\n")
    return "".join(head).encode("ascii") + body


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _json_response(
    status: int,
    payload: Any = None,
    *,
    headers: dict[str, str] | None = None,
) -> bytes:
    """Build one complete HTTP/1.1 JSON response, including CORS headers."""
    body = (
        b""
        if payload is None
        else json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    )
    reason = HTTPStatus(status).phrase if status in HTTPStatus._value2member_map_ else "Unknown"
    response_headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Content-Length": str(len(body)),
        "Connection": "close",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization, Cache-Control, X-Client-Role, X-Client-Id, X-Explicit-Action",
        "Access-Control-Max-Age": "86400",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if headers:
        response_headers.update(headers)
    head = [f"HTTP/1.1 {status} {reason}\r\n"]
    head.extend(f"{key}: {value}\r\n" for key, value in response_headers.items())
    head.append("\r\n")
    return "".join(head).encode("ascii") + body


def _format_sse_event(event_name: str, data: dict[str, Any]) -> bytes:
    encoded_data = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event_name}\ndata: {encoded_data}\n\n".encode("utf-8")


def _stream_sse(
    client_sock: socket.socket,
    client_address: tuple[str, int],
    request_id: str,
    query: dict[str, str] | None = None,
    req_headers: dict[str, str] | None = None,
) -> None:
    """Keep the TCP socket open, track the live client session, and stream SSE events."""
    q = query or {}
    hdrs = req_headers or {}
    role = q.get("role", "client").strip().lower() or "client"
    peer_ip = _resolve_client_ip(hdrs, client_address)
    device_name = _infer_device_name(
        q.get("device", ""),
        hdrs.get("user-agent", ""),
        peer_ip,
    )
    sub_queue, client_id = SSE_BROKER.subscribe(
        client_id=q.get("client_id", ""),
        device_name=device_name,
        ip_address=peer_ip,
        role=role,
        client_sock=client_sock,
    )
    try:
        client_sock.settimeout(None)
        headers = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/event-stream; charset=utf-8\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: keep-alive\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "X-Accel-Buffering: no\r\n"
            "\r\n"
        ).encode("ascii")
        client_sock.sendall(headers)
        net_info = _get_network_info()
        current_data_version = 0
        try:
            services = _load_core_services()
            ver_fn = getattr(services, "get_data_version", None)
            if callable(ver_fn):
                current_data_version = int(ver_fn())
        except Exception:
            current_data_version = 0
        connected_payload: dict[str, Any] = {
            "ok": True,
            "request_id": request_id,
            "client_id": client_id,
            "device_name": device_name,
            "ip_address": peer_ip,
            "role": role,
            "data_version": current_data_version,
            "lan_ip": net_info["lan_ip"],
            "wifi_ssid": net_info["wifi_ssid"],
            "runtime_control": _get_runtime_state(),
            "connected_clients": SSE_BROKER.get_connected_clients(),
            "timestamp": _utc_timestamp(),
            "message": "SSE stream connected",
        }
        if role in ("server", "admin"):
            connected_payload["recent_traces"] = _get_recent_traces(40)
        else:
            with _ADMIN_LOCK:
                r_info = _RESTRICTED_CLIENTS.get(client_id)
                connected_payload["restricted"] = bool(r_info)
                connected_payload["restricted_reason"] = str(r_info.get("reason", "")) if r_info else ""
        client_sock.sendall(_format_sse_event("connected", connected_payload))
        if role not in ("server", "admin"):
            SSE_BROKER.publish(
                "clients_changed",
                {
                    "action": "client_connected",
                    "client_id": client_id,
                    "device_name": device_name,
                    "ip_address": peer_ip,
                    "connected_clients": SSE_BROKER.get_connected_clients(),
                    "timestamp": _utc_timestamp(),
                },
            )
        LOGGER.info("%s GET /api/events -> 200 SSE connected (%s, role=%s)", client_address[0], device_name, role)

        last_heartbeat = time.monotonic()
        while True:
            # Instant TCP FIN detection: check if peer closed the socket without waiting 15s
            try:
                if client_sock.fileno() < 0:
                    break
                readable, _, _ = select.select([client_sock], [], [], 0.0)
                if readable:
                    peek = client_sock.recv(1, socket.MSG_PEEK)
                    if not peek:
                        break
            except (OSError, ValueError):
                break

            try:
                event_name, payload = sub_queue.get(timeout=0.4)
                SSE_BROKER.touch(sub_queue)
                client_sock.sendall(_format_sse_event(event_name, payload))
                last_heartbeat = time.monotonic()
            except queue.Empty:
                if time.monotonic() - last_heartbeat >= SSE_HEARTBEAT_SECONDS:
                    SSE_BROKER.touch(sub_queue)
                    client_sock.sendall(b": ping\n\n")
                    last_heartbeat = time.monotonic()
    except OSError:
        LOGGER.debug("SSE client disconnected: %s (%s)", client_address[0], device_name)
    finally:
        removed = SSE_BROKER.unsubscribe(sub_queue)
        if role not in ("server", "admin") and removed is not None:
            SSE_BROKER.publish(
                "clients_changed",
                {
                    "action": "client_disconnected",
                    "client_id": client_id,
                    "device_name": device_name,
                    "ip_address": peer_ip,
                    "connected_clients": SSE_BROKER.get_connected_clients(),
                    "timestamp": _utc_timestamp(),
                },
            )


def _read_http_request(client_sock: socket.socket) -> tuple[str, str, dict[str, str], bytes]:
    """Read one HTTP request, honoring Content-Length across recv() chunks."""
    received = bytearray()
    header_end = -1
    while header_end < 0:
        chunk = client_sock.recv(RECV_SIZE)
        if not chunk:
            raise HttpRequestError("Client closed the connection before sending headers.")
        received.extend(chunk)
        if len(received) > MAX_HEADER_BYTES and b"\r\n\r\n" not in received:
            raise HttpRequestError("Request headers are too large.", HTTPStatus.REQUEST_HEADER_FIELDS_TOO_LARGE)
        header_end = received.find(b"\r\n\r\n")

    raw_headers = bytes(received[:header_end])
    body = bytearray(received[header_end + 4 :])
    try:
        header_text = raw_headers.decode("iso-8859-1")
    except UnicodeDecodeError as exc:
        raise HttpRequestError("Invalid request headers.") from exc

    lines = header_text.split("\r\n")
    request_line = lines[0].split()
    if len(request_line) != 3:
        raise HttpRequestError("Malformed HTTP request line.")
    method, target, http_version = request_line
    if not http_version.startswith("HTTP/"):
        raise HttpRequestError("Unsupported HTTP version.")

    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line:
            continue
        if ":" not in line:
            raise HttpRequestError("Malformed HTTP header.")
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if not key:
            raise HttpRequestError("Malformed HTTP header name.")
        headers[key] = value.strip()

    if headers.get("transfer-encoding", "").lower() == "chunked":
        raise HttpRequestError("Chunked request bodies are not supported; send Content-Length.")
    try:
        content_length = int(headers.get("content-length", "0"))
    except ValueError as exc:
        raise HttpRequestError("Content-Length must be an integer.") from exc
    if content_length < 0:
        raise HttpRequestError("Content-Length cannot be negative.")
    if content_length > MAX_BODY_BYTES:
        raise HttpRequestError("Request body is too large.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

    while len(body) < content_length:
        chunk = client_sock.recv(min(RECV_SIZE, content_length - len(body)))
        if not chunk:
            raise HttpRequestError("Request body ended before Content-Length bytes arrived.")
        body.extend(chunk)

    return method.upper(), target, headers, bytes(body[:content_length])


def _load_core_services() -> Any:
    """Import the service facade layer (`server.core_services`)."""
    project_root = str(Path(__file__).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    try:
        return importlib.import_module("server.core_services")
    except ModuleNotFoundError as exc:
        if exc.name in {"server", "server.core_services"}:
            raise ServiceUnavailableError(
                "Chưa có server/core_services.py. Hãy kiểm tra tầng dịch vụ nghiệp vụ."
            ) from exc
        raise ServiceUnavailableError(
            f"Không thể nạp tầng nghiệp vụ do thiếu module: {exc.name}."
        ) from exc


def _find_service(services: Any, candidates: tuple[str, ...]) -> Any:
    for name in candidates:
        function = getattr(services, name, None)
        if callable(function):
            return function
    names = ", ".join(candidates)
    raise ServiceUnavailableError(
        f"Tầng nghiệp vụ chưa khai báo hàm phù hợp (đang tìm: {names})."
    )


def _call_with_query(function: Any, query: dict[str, str]) -> Any:
    """Pass only query parameters accepted by a service function."""
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return function()
    parameters = signature.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return function(**query)
    accepted = {
        name: value
        for name, value in query.items()
        if name in parameters
        and parameters[name].kind
        in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return function(**accepted)


def _call_with_payload(function: Any, payload: dict[str, Any]) -> Any:
    """Adapt a JSON object to a service function's declared parameters."""
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return function(payload)
    parameters = signature.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return function(**payload)
    if len(parameters) == 1:
        only_parameter = next(iter(parameters.values()))
        if only_parameter.name in {"payload", "data", "body", "request_data"}:
            return function(payload)
    accepted = {
        name: value
        for name, value in payload.items()
        if name in parameters
        and parameters[name].kind
        in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    required = [
        p.name
        for p in parameters.values()
        if p.default is inspect.Parameter.empty
        and p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    ]
    missing = [name for name in required if name not in accepted]
    if missing:
        raise HttpRequestError(f"Thiếu trường bắt buộc trong JSON: {', '.join(missing)}.")
    return function(**accepted)


def _unwrap_query(query_values: dict[str, list[str]]) -> dict[str, str]:
    return {key: values[-1] for key, values in query_values.items() if values}


def _parse_json_body(body: bytes) -> dict[str, Any]:
    if not body:
        return {}
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HttpRequestError("Body phải là JSON UTF-8 hợp lệ.") from exc
    if not isinstance(value, dict):
        raise HttpRequestError("Body JSON phải là một object.")
    return value


def _normalize_add_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(payload)
    if "expiration_date" not in normalized and "expiry_date" in normalized:
        normalized["expiration_date"] = normalized["expiry_date"]
    if "notes" not in normalized and "note" in normalized:
        normalized["notes"] = normalized["note"]
    return normalized


def _normalize_adjust_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(payload)
    if "new_quantity" not in normalized and "quantity" in normalized:
        normalized["new_quantity"] = normalized["quantity"]
    return normalized


def _normalize_date_payload(payload: dict[str, Any]) -> dict[str, Any]:
    date_val = (
        payload.get("simulation_date")
        or payload.get("new_date")
        or payload.get("new_date_str")
        or payload.get("date")
    )
    if not date_val:
        raise HttpRequestError("Thiếu trường simulation_date (YYYY-MM-DD).")
    return {"simulation_date": str(date_val), "new_date_str": str(date_val)}


def _build_status_enrichment() -> dict[str, Any]:
    net_info = _get_network_info()
    lan_ip = net_info["lan_ip"]
    base_url = _get_public_base_url(lan_ip, _ACTIVE_PORT)
    is_cloud = bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))
    return {
        "port": _ACTIVE_PORT,
        "lan_ip": lan_ip,
        "wifi_ssid": net_info["wifi_ssid"],
        "cloud_hosted": is_cloud,
        "public_url": base_url,
        "server_time": _local_timestamp(),
        "server_url": f"{base_url}/server",
        "desktop_url": f"{base_url}/",
        "web_client_url": f"{base_url}/",
        "mobile_url": f"{base_url}/mobile/",
        "sse_subscribers": len(SSE_BROKER.get_connected_clients()),
        "connected_clients": SSE_BROKER.get_connected_clients(),
        "runtime_control": _get_runtime_state(),
        "recent_traces": _get_recent_traces(40),
    }


def _publish_inventory_update(
    services: Any,
    action: str,
    result: Any,
    payload: dict[str, Any],
    req_headers: dict[str, str] | None = None,
) -> None:
    hdrs = req_headers or {}
    ver_fn = getattr(services, "get_data_version", None)
    data_version = int(ver_fn()) if callable(ver_fn) else 0
    source_client_id = hdrs.get("x-client-id", "").strip()
    actor_device = (
        str(payload.get("actor_device", "")).strip()
        if isinstance(payload, dict)
        else ""
    )
    SSE_BROKER.publish(
        "inventory_updated",
        {
            "action": action,
            "data_version": data_version,
            "source_client_id": source_client_id,
            "actor_device": actor_device,
            "timestamp": _utc_timestamp(),
            "data": result,
        },
    )


def _dispatch(
    method: str,
    path: str,
    query: dict[str, str],
    payload: dict[str, Any],
    req_headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    """Route REST endpoints strictly to `server.core_services`."""
    if method == "OPTIONS":
        return HTTPStatus.NO_CONTENT, None

    route_methods: dict[str, str] = {
        "/api/status": "GET",
        "/api/sync-state": "GET",
        "/api/events": "GET",
        "/api/catalogs": "GET",
        "/api/fefo": "GET",
        "/api/inventory": "GET",
        "/api/alerts": "GET",
        "/api/shopping-list": "GET",
        "/api/recipes": "GET",
        "/api/recipes/suggest": "GET",
        "/api/audit-log": "GET",
        "/api/simulation/date": "POST",
        "/api/food/add": "POST",
        "/api/food/update": "POST",
        "/api/food/use": "POST",
        "/api/food/adjust": "POST",
        "/api/food/delete": "POST",
        "/api/catalogs/category/save": "POST",
        "/api/catalogs/category/delete": "POST",
        "/api/catalogs/unit/save": "POST",
        "/api/catalogs/unit/delete": "POST",
        "/api/catalogs/location/save": "POST",
        "/api/catalogs/location/delete": "POST",
        "/api/recipes/save": "POST",
        "/api/recipes/delete": "POST",
        "/api/system/config": "POST",
        "/api/system/runtime-control": "POST",
        "/api/system/disconnect-client": "POST",
        "/api/system/snapshot": "POST",
        "/api/system/reset": "POST",
        "/api/ai/scan": "POST",
        "/api/ai/suggest-recipes": "POST",
        "/api/admin/overview": "GET",
        "/api/admin/warn": "POST",
        "/api/admin/restrict-client": "POST",
        "/api/admin/verify-pin": "POST",
        "/api/admin/clear-notices": "POST",
    }
    expected_method = route_methods.get(path)
    if expected_method is None:
        return HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy API.", "path": path}
    if method != expected_method:
        return HTTPStatus.METHOD_NOT_ALLOWED, {
            "error": "Phương thức HTTP không được hỗ trợ cho API này.",
            "expected_method": expected_method,
        }

    if path == "/api/events":
        return HTTPStatus.OK, {
            "ok": True,
            "stream": "text/event-stream",
            "event": "inventory_updated",
            "subscribers": SSE_BROKER.subscriber_count,
        }

    services = _load_core_services()

    if path == "/api/sync-state":
        ver_fn = getattr(services, "get_data_version", None)
        current_ver = int(ver_fn()) if callable(ver_fn) else 0
        since_raw = str(query.get("since_version", "")).strip()
        if since_raw.isdigit() and int(since_raw) == current_ver and current_ver > 0:
            net_info = _get_network_info()
            return HTTPStatus.OK, {
                "ok": True,
                "unchanged": True,
                "data_version": current_ver,
                "lan_ip": net_info["lan_ip"],
                "wifi_ssid": net_info["wifi_ssid"],
                "connected_clients": SSE_BROKER.get_connected_clients(),
                "runtime_control": _get_runtime_state(),
            }
        sync_fn = _find_service(services, ("get_sync_state",))
        bundle = dict(_call_with_query(sync_fn, query))
        st = dict(bundle.get("status") or {})
        st.update(_build_status_enrichment())
        bundle["status"] = st
        bundle["unchanged"] = False
        return HTTPStatus.OK, bundle

    if path == "/api/status":
        function = _find_service(services, ("get_status",))
        status_data = _call_with_query(function, query)
        if isinstance(status_data, dict):
            status_data = dict(status_data)
            status_data.update(_build_status_enrichment())
        return HTTPStatus.OK, status_data

    if path == "/api/catalogs":
        function = _find_service(services, ("get_catalogs", "get_metadata"))
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/fefo":
        function = _find_service(
            services,
            ("get_fefo_recommendations", "get_fefo_items", "get_fefo_list", "get_fefo"),
        )
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/inventory":
        function = _find_service(
            services, ("get_inventory", "get_all_inventory", "list_food_items", "get_food_items")
        )
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/alerts":
        function = _find_service(services, ("get_alerts", "get_inventory_alerts", "scan_alerts"))
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/shopping-list":
        function = _find_service(services, ("get_shopping_list",))
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/recipes":
        function = _find_service(services, ("get_recipes", "get_all_recipes"))
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/recipes/suggest":
        function = _find_service(services, ("suggest_recipes",))
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/audit-log":
        function = _find_service(
            services, ("get_audit_log", "get_audit_logs", "list_inventory_transactions")
        )
        return HTTPStatus.OK, _call_with_query(function, query)

    if path == "/api/simulation/date":
        function = _find_service(
            services, ("set_simulation_date", "set_system_date", "update_simulation_date")
        )
        norm_payload = _normalize_date_payload(payload)
        result = _call_with_payload(function, norm_payload)
        _publish_inventory_update(services, "simulation_date", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/food/add":
        function = _find_service(services, ("add_food_item", "add_food", "create_food_item"))
        norm_payload = _normalize_add_payload(payload)
        result = _call_with_payload(function, norm_payload)
        _publish_inventory_update(services, "food_added", result, payload, req_headers)
        return HTTPStatus.CREATED, result

    if path == "/api/food/update":
        function = _find_service(services, ("update_food_item", "update_food"))
        norm_payload = _normalize_add_payload(payload)
        result = _call_with_payload(function, norm_payload)
        _publish_inventory_update(services, "food_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/food/use":
        function = _find_service(services, ("use_food",))
        item_id = payload.get("item_id")
        quantity = payload.get("quantity", payload.get("quantity_used", payload.get("use_quantity")))
        reason = payload.get("reason", "Nấu ăn hàng ngày")
        actor_device = payload.get("actor_device", "Client")
        if item_id is None or quantity is None:
            raise HttpRequestError("JSON cần có item_id và quantity (hoặc quantity_used).")
        try:
            result = function(int(item_id), float(quantity), str(reason), str(actor_device))
        except (TypeError, ValueError) as exc:
            raise HttpRequestError(str(exc)) from exc
        _publish_inventory_update(services, "food_used", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/food/adjust":
        function = _find_service(
            services, ("adjust_food", "adjust_food_quantity", "adjust_inventory")
        )
        norm_payload = _normalize_adjust_payload(payload)
        result = _call_with_payload(function, norm_payload)
        _publish_inventory_update(services, "food_adjusted", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/food/delete":
        function = _find_service(
            services, ("delete_food_item", "soft_delete_food", "delete_food")
        )
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "food_deleted", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/category/save":
        function = _find_service(services, ("save_category",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/category/delete":
        function = _find_service(services, ("delete_category",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/unit/save":
        function = _find_service(services, ("save_unit",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/unit/delete":
        function = _find_service(services, ("delete_unit",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/location/save":
        function = _find_service(services, ("save_location",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/catalogs/location/delete":
        function = _find_service(services, ("delete_location",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "catalog_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/recipes/save":
        function = _find_service(services, ("save_recipe",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "recipe_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/recipes/delete":
        function = _find_service(services, ("delete_recipe",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "recipe_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/system/config":
        function = _find_service(services, ("update_system_config",))
        result = function(payload)
        _publish_inventory_update(services, "config_updated", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/system/runtime-control":
        next_state = _update_runtime_state(payload)
        SSE_BROKER.publish(
            "runtime_changed",
            {
                "action": "runtime_changed",
                "runtime_control": next_state,
                "timestamp": _utc_timestamp(),
            },
        )
        return HTTPStatus.OK, {"ok": True, "runtime_control": next_state}

    if path == "/api/system/disconnect-client":
        cid = str(payload.get("client_id", "")).strip()
        if not cid:
            raise HttpRequestError("Thiếu trường client_id.")
        removed = SSE_BROKER.disconnect_client(cid)
        if removed is not None:
            SSE_BROKER.publish(
                "clients_changed",
                {
                    "action": "client_disconnected",
                    "client_id": cid,
                    "device_name": removed.get("device_name", "Client"),
                    "ip_address": removed.get("ip_address", ""),
                    "connected_clients": SSE_BROKER.get_connected_clients(),
                    "timestamp": _utc_timestamp(),
                },
            )
        return HTTPStatus.OK, {"ok": True, "client_id": cid, "disconnected": removed is not None}

    if path == "/api/system/snapshot":
        function = _find_service(services, ("create_snapshot",))
        result = _call_with_payload(function, payload)
        return HTTPStatus.OK, result

    if path == "/api/system/reset":
        function = _find_service(services, ("quick_reset",))
        result = _call_with_payload(function, payload)
        _publish_inventory_update(services, "system_reset", result, payload, req_headers)
        return HTTPStatus.OK, result

    if path == "/api/ai/scan":
        function = _find_service(services, ("scan_food_image",))
        image_b64 = str(payload.get("image_base64") or "").strip()
        if not image_b64:
            raise HttpRequestError("Thiếu trường image_base64 để nhận diện AI Vision.")
        result = function(
            image_base64=image_b64,
            mime_type=str(payload.get("mime_type") or payload.get("image_mime_type") or "image/jpeg"),
            file_name=str(payload.get("file_name") or ""),
            system_date=payload.get("system_date"),
        )
        return HTTPStatus.OK, result

    if path == "/api/ai/suggest-recipes":
        function = _find_service(services, ("suggest_ai_recipes",))
        result = function(
            focus_food_name=str(payload.get("focus_food_name") or ""),
            system_date=payload.get("system_date"),
        )
        return HTTPStatus.OK, result

    if path == "/api/admin/overview":
        return HTTPStatus.OK, _get_admin_overview()

    if path == "/api/admin/verify-pin":
        pin_input = str(payload.get("pin") or "").strip()
        cfg_fn = _find_service(services, ("get_system_config",))
        cfg = cfg_fn()
        expected_pin = str(cfg.get("pairing_pin") or "4829").strip()
        if pin_input == expected_pin:
            return HTTPStatus.OK, {"ok": True}
        return HTTPStatus.UNAUTHORIZED, {
            "ok": False,
            "error": "Mã PIN quản trị chưa đúng. Vui lòng kiểm tra mã PIN trên Server Console.",
        }

    if path == "/api/admin/warn":
        target_cid = str(payload.get("target_client_id") or "ALL").strip() or "ALL"
        severity = str(payload.get("severity") or "warning").strip().lower()
        title = str(payload.get("title") or "").strip()
        message = str(payload.get("message") or "").strip()
        sender = str(payload.get("sender") or "Quản trị viên (Admin)").strip()
        if not message:
            raise HttpRequestError("Vui lòng nhập nội dung cảnh báo / thông báo.")
        if target_cid == "ALL":
            target_label = "Tất cả Client đang kết nối"
        else:
            found = SSE_BROKER.find_client_by_id(target_cid)
            target_label = found["device_name"] if found else target_cid
        notice = _record_admin_notice(
            severity=severity,
            target_client_id=target_cid,
            target_device_name=target_label,
            title=title or ("Cảnh báo khẩn từ Admin" if severity == "urgent" else "Cảnh báo từ Quản trị viên"),
            message=message,
            sender=sender,
        )
        if target_cid == "ALL":
            delivered = SSE_BROKER.publish_to_role("client", "admin_notice", notice)
        else:
            delivered = SSE_BROKER.publish_to_client(target_cid, "admin_notice", notice)
        SSE_BROKER.publish_to_role("admin", "admin_state_changed", _get_admin_overview())
        SSE_BROKER.publish_to_role("server", "admin_state_changed", _get_admin_overview())
        return HTTPStatus.OK, {
            "ok": True,
            "notice": notice,
            "delivered_count": delivered,
            "overview": _get_admin_overview(),
        }

    if path == "/api/admin/restrict-client":
        cid = str(payload.get("client_id") or "").strip()
        if not cid:
            raise HttpRequestError("Thiếu trường client_id.")
        restricted = bool(payload.get("restricted", True))
        reason = str(payload.get("reason") or "").strip() or (
            "Admin tạm khóa quyền chỉnh sửa (chế độ Chỉ xem)." if restricted else "Admin đã mở lại đầy đủ quyền."
        )
        found = SSE_BROKER.find_client_by_id(cid)
        target_label = found["device_name"] if found else cid
        with _ADMIN_LOCK:
            if restricted:
                _RESTRICTED_CLIENTS[cid] = {
                    "device_name": target_label,
                    "reason": reason,
                    "at": _local_timestamp(),
                }
            else:
                _RESTRICTED_CLIENTS.pop(cid, None)
        notice = _record_admin_notice(
            severity="warning" if restricted else "info",
            target_client_id=cid,
            target_device_name=target_label,
            title="Hạn chế quyền thao tác (Chỉ xem)" if restricted else "Đã mở khóa quyền thao tác",
            message=reason,
            sender="Quản trị viên (Admin)",
        )
        SSE_BROKER.publish_to_client(
            cid,
            "client_restriction_changed",
            {
                "client_id": cid,
                "restricted": restricted,
                "reason": reason,
                "timestamp": _utc_timestamp(),
            },
        )
        SSE_BROKER.publish_to_client(cid, "admin_notice", notice)
        SSE_BROKER.publish(
            "clients_changed",
            {
                "action": "client_restricted" if restricted else "client_unrestricted",
                "client_id": cid,
                "device_name": target_label,
                "connected_clients": SSE_BROKER.get_connected_clients(),
                "timestamp": _utc_timestamp(),
            },
        )
        SSE_BROKER.publish_to_role("admin", "admin_state_changed", _get_admin_overview())
        return HTTPStatus.OK, {
            "ok": True,
            "client_id": cid,
            "restricted": restricted,
            "overview": _get_admin_overview(),
        }

    if path == "/api/admin/clear-notices":
        with _ADMIN_LOCK:
            _ADMIN_NOTICES.clear()
            _CLIENT_WARNING_COUNTS.clear()
        overview = _get_admin_overview()
        SSE_BROKER.publish_to_role("admin", "admin_state_changed", overview)
        return HTTPStatus.OK, overview

    return HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy API.", "path": path}


def _handle_client(client_sock: socket.socket, client_address: tuple[str, int]) -> None:
    request_id = uuid.uuid4().hex[:12]
    started_at = datetime.now(timezone.utc)
    client_sock.settimeout(CLIENT_TIMEOUT_SECONDS)
    try:
        method, target, _headers, body = _read_http_request(client_sock)
        parsed_target = urlsplit(target)
        path = parsed_target.path.rstrip("/") or "/"
        query = _unwrap_query(parse_qs(parsed_target.query, keep_blank_values=True))

        if method == "GET" and path == "/api/events":
            _stream_sse(client_sock, client_address, request_id, query=query, req_headers=_headers)
            return

        if not path.startswith("/api/"):
            if method not in ("GET", "HEAD"):
                response = _json_response(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    {"error": "Phương thức HTTP không được hỗ trợ cho tài nguyên tĩnh.", "request_id": request_id},
                )
            else:
                static_status, static_body, content_type = _serve_static(path)
                response = _static_response(
                    int(static_status),
                    b"" if method == "HEAD" else static_body,
                    content_type,
                )
            LOGGER.info("%s %s %s -> static", client_address[0], method, path)
        else:
            peer_ip = _resolve_client_ip(_headers, client_address)
            payload: dict[str, Any] = {}
            if method == "OPTIONS":
                status, result = HTTPStatus.NO_CONTENT, None
            elif method == "HEAD" and path == "/api/status":
                status, result = HTTPStatus.OK, None
            else:
                if path not in ("/api/status", "/api/sync-state"):
                    SSE_BROKER.touch_by_ip(peer_ip)
                fault_hit = _maybe_inject_runtime_fault(method, path, _headers)
                if fault_hit is not None:
                    status, result = fault_hit
                else:
                    restricted_hit = _check_client_restricted(method, path, _headers)
                    if restricted_hit is not None:
                        status, result = restricted_hit
                    else:
                        payload = _parse_json_body(body) if method == "POST" else {}
                        status, result = _dispatch(method, path, query, payload, req_headers=_headers)

            response_payload = result
            if status >= 400:
                response_payload = {
                    "error": result.get("error", "Yêu cầu không thành công.")
                    if isinstance(result, dict)
                    else str(result),
                    "request_id": request_id,
                }
                if isinstance(result, dict):
                    response_payload.update({k: v for k, v in result.items() if k != "error"})

            elapsed_api_ms = (datetime.now(timezone.utc) - started_at).total_seconds() * 1000
            _record_server_trace(
                method=method,
                path=path,
                status=int(status),
                latency_ms=elapsed_api_ms,
                client_ip=peer_ip,
                req_headers=_headers,
                payload=payload,
                result=response_payload,
            )

            response = _json_response(int(status), response_payload)
            LOGGER.info("%s %s %s -> %s (%.1fms)", peer_ip, method, path, status, elapsed_api_ms)
    except HttpRequestError as exc:
        response = _json_response(
            exc.status,
            {"error": str(exc), "request_id": request_id},
        )
        LOGGER.warning("%s invalid request: %s", client_address[0], exc)
    except ValueError as exc:
        response = _json_response(
            HTTPStatus.BAD_REQUEST,
            {"error": str(exc), "request_id": request_id},
        )
        LOGGER.warning("%s validation error: %s", client_address[0], exc)
    except ServiceUnavailableError as exc:
        response = _json_response(
            HTTPStatus.SERVICE_UNAVAILABLE,
            {"error": str(exc), "request_id": request_id},
        )
        LOGGER.warning("%s service unavailable: %s", client_address[0], exc)
    except socket.timeout:
        response = _json_response(
            HTTPStatus.REQUEST_TIMEOUT,
            {"error": "Hết thời gian chờ dữ liệu từ client.", "request_id": request_id},
        )
        LOGGER.warning("%s request timed out", client_address[0])
    except Exception:
        response = _json_response(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            {"error": "Lỗi nội bộ máy chủ.", "request_id": request_id},
        )
        LOGGER.exception("%s request failed", client_address[0])

    try:
        client_sock.sendall(response)
    except OSError:
        LOGGER.debug("Could not send response to %s", client_address[0])
    finally:
        elapsed_ms = (datetime.now(timezone.utc) - started_at).total_seconds() * 1000
        LOGGER.debug("request_id=%s duration_ms=%.1f", request_id, elapsed_ms)
        try:
            client_sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        client_sock.close()


_NET_CACHE_LOCK = threading.Lock()
_NET_CACHE: dict[str, Any] = {"lan_ip": "127.0.0.1", "wifi_ssid": "", "ts": 0.0}
_NET_CACHE_TTL_SECONDS = 3.0


def _detect_lan_ip() -> str:
    """Detect current active LAN/Wi-Fi IPv4 address dynamically (updates when switching Wi-Fi)."""
    for target_ip in ("8.8.8.8", "1.1.1.1", "192.168.1.1", "10.0.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.settimeout(0.3)
                probe.connect((target_ip, 80))
                ip = str(probe.getsockname()[0])
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    try:
        hostname = socket.gethostname()
        _, _, ips = socket.gethostbyname_ex(hostname)
        for ip in ips:
            if ip.startswith(("192.168.", "10.", "172.")):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _get_public_base_url(lan_ip: str, port: int) -> str:
    """Return Render.com HTTPS public URL when cloud-hosted, otherwise LAN http://<ip>:<port>."""
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        return render_url
    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if render_host:
        return f"https://{render_host}"
    return f"http://{lan_ip}:{port}"


def _detect_wifi_ssid() -> str:
    """Detect current connected Wi-Fi SSID on Windows (best-effort, fast)."""
    if os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"):
        return "Render.com Cloud (HTTPS)"
    if sys.platform != "win32":
        return ""
    try:
        kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "timeout": 1.2,
            "encoding": "utf-8",
            "errors": "ignore",
        }
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(["netsh", "wlan", "show", "interfaces"], **kwargs)
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                m = re.match(r"^\s*SSID\s*:\s*(.+?)\s*$", line)
                if m:
                    ssid = m.group(1).strip()
                    if ssid:
                        return ssid
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _get_network_info(force_refresh: bool = False) -> dict[str, str]:
    """Return cached active LAN IP & Wi-Fi SSID (refreshes automatically every 3 seconds)."""
    now = time.monotonic()
    with _NET_CACHE_LOCK:
        if not force_refresh and (now - _NET_CACHE["ts"]) < _NET_CACHE_TTL_SECONDS:
            return {"lan_ip": str(_NET_CACHE["lan_ip"]), "wifi_ssid": str(_NET_CACHE["wifi_ssid"])}
    lan_ip = _detect_lan_ip()
    wifi_ssid = _detect_wifi_ssid()
    with _NET_CACHE_LOCK:
        _NET_CACHE["lan_ip"] = lan_ip
        _NET_CACHE["wifi_ssid"] = wifi_ssid
        _NET_CACHE["ts"] = now
    return {"lan_ip": lan_ip, "wifi_ssid": wifi_ssid}


def _network_watcher_loop(port: int) -> None:
    """Watch active Wi-Fi / LAN IP changes every 4s and broadcast live SSE updates."""
    last = _get_network_info(force_refresh=True)
    while True:
        time.sleep(4.0)
        try:
            current = _get_network_info(force_refresh=True)
            if current["lan_ip"] != last["lan_ip"] or current["wifi_ssid"] != last["wifi_ssid"]:
                last = current
                lan_ip = current["lan_ip"]
                SSE_BROKER.publish(
                    "network_changed",
                    {
                        "action": "network_changed",
                        "lan_ip": lan_ip,
                        "wifi_ssid": current["wifi_ssid"],
                        "port": port,
                        "server_url": f"http://{lan_ip}:{port}/server",
                        "web_client_url": f"http://{lan_ip}:{port}/",
                        "mobile_url": f"http://{lan_ip}:{port}/mobile/",
                        "timestamp": _utc_timestamp(),
                    },
                )
                LOGGER.info(
                    "Network changed -> LAN IP=%s, Wi-Fi=%s",
                    lan_ip,
                    current["wifi_ssid"] or "(LAN/Ethernet)",
                )
        except Exception:
            LOGGER.debug("Network watcher poll skipped", exc_info=True)


def serve_forever(host: str = HOST, port: int = PORT) -> None:
    """Bind the required TCP socket and serve each accepted client in a thread."""
    global _ACTIVE_PORT
    _ACTIVE_PORT = port
    static_root = _find_static_root()
    net_info = _get_network_info(force_refresh=True)
    lan_ip = net_info["lan_ip"]
    wifi_ssid = net_info["wifi_ssid"]
    watcher = threading.Thread(
        target=_network_watcher_loop,
        args=(port,),
        name="network-watcher",
        daemon=True,
    )
    watcher.start()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind((host, port))
        server_sock.listen(BACKLOG)
        LOGGER.info("Food Management TCP server listening on %s:%s", host, port)
        print("=" * 70)
        print(f"  MAY CHU TCP SOCKET DANG LANG NGHE TAI {host}:{port}")
        if wifi_ssid:
            print(f"  - Mang Wi-Fi hien tai     : {wifi_ssid} ({lan_ip})")
        print(f"  - Server Console (Admin)  : http://localhost:{port}/server")
        print(f"  - Web Client (PC LAN)     : http://{lan_ip}:{port}/")
        print(f"  - Mobile App/PWA (LAN)    : http://{lan_ip}:{port}/mobile/")
        print(f"  - Realtime SSE Stream     : http://localhost:{port}/api/events")
        print(f"  - Thu muc giao dien       : {static_root or '(Chua tim thay)'}")
        print("  Nhan Ctrl+C de dung may chu.")
        print("=" * 70)
        try:
            while True:
                client_sock, client_address = server_sock.accept()
                worker = threading.Thread(
                    target=_handle_client,
                    args=(client_sock, client_address),
                    name=f"client-{client_address[0]}-{client_address[1]}",
                    daemon=True,
                )
                worker.start()
        except KeyboardInterrupt:
            print("\nĐã dừng máy chủ TCP.")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    serve_forever()


if __name__ == "__main__":
    main()
