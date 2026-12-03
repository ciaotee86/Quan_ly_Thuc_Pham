"""
server/tcp_socket_server.py
============================================================================
Pure Python TCP Socket Server (:9000) + UDP LAN Auto-Discovery (:9001) +
Interactive Terminal Console (100% Python Standard Library, Zero HTTP).

Architecture (Strict 4-Layer Isolation):
  Clients (Console / Stress / Desktop EXE / Android APK)
    <=> Pure TCP Socket (:9000, 14-byte FEFO Binary Frame + JSON UTF-8)
    -> server/tcp_socket_server.py (Controller & Network Layer)
    -> server/core_services.py (Service Facade)
    -> server/models/* (Domain Models & SQL)
    -> server/database.py -> SQLite 3NF WAL + RLock

Never imports `server.database` or `sqlite3` directly.
============================================================================
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from server.packet_protocol import (
    DEFAULT_TCP_PORT,
    DEFAULT_UDP_PORT,
    HEADER_SIZE,
    PACKET_TYPE_NAMES,
    PacketProtocolError,
    PacketType,
    UDP_DISCOVERY_REQUEST,
    encode_frame,
    format_header_hex,
    packet_type_name,
    recv_frame,
)

LOGGER = logging.getLogger("food_management.tcp_socket_server")

HOST = os.environ.get("HOST", "0.0.0.0")


def _parse_env_port(env_name: str, default_port: int) -> int:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default_port
    try:
        val = int(raw)
        return val if 0 <= val <= 65535 else default_port
    except ValueError:
        return default_port


TCP_PORT = _parse_env_port("FEFO_TCP_PORT", DEFAULT_TCP_PORT)
UDP_PORT = _parse_env_port("FEFO_UDP_PORT", DEFAULT_UDP_PORT)
_ACTIVE_TCP_PORT = TCP_PORT
_ACTIVE_UDP_PORT = UDP_PORT
BACKLOG = 64

_PRINT_LOCK = threading.Lock()
_INTERACTIVE_MODE = False


class ProtocolRequestError(Exception):
    """Invalid or malformed FEFO request payload/action received from a client."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status)


# Compatibility alias for callers inspecting request validation errors.
HttpRequestError = ProtocolRequestError


class ServiceUnavailableError(Exception):
    """Raised when `server.core_services` cannot be loaded."""


def _local_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _infer_device_name(device_hint: str, ip_address: str, role: str) -> str:
    clean = device_hint.strip()
    if clean:
        return clean
    if role == "server":
        return "Server Control UI"
    if ip_address in ("127.0.0.1", "::1"):
        return "Local TCP Client"
    return f"Thiết bị LAN ({ip_address})"


def _resolve_socket_local_ip(
    sock: socket.socket | None,
    peer_ip: str,
    fallback_lan_ip: str,
) -> str:
    """Resolve the local IP bound to a socket, falling back cleanly for loopback."""
    if sock is not None:
        try:
            sock_name = sock.getsockname()
            if isinstance(sock_name, tuple) and sock_name:
                local_ip = str(sock_name[0]).strip()
                if local_ip and local_ip not in ("0.0.0.0", "::"):
                    return local_ip
        except OSError:
            pass
    if str(peer_ip or "").strip() in ("127.0.0.1", "::1"):
        return "127.0.0.1"
    return fallback_lan_ip


class ClientSessionBroker:
    """Thread-safe registry of persistent FEFO TCP socket sessions and PUSH fan-out."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[int, dict[str, Any]] = {}
        self._push_seq = 0

    def register(
        self,
        *,
        client_sock: socket.socket,
        client_address: tuple[str, int],
        client_id: str = "",
        device_name: str = "",
        role: str = "client",
        send_lock: threading.Lock | None = None,
    ) -> dict[str, Any]:
        peer_ip = str(client_address[0])
        peer_port = int(client_address[1])
        clean_role = role.strip().lower() or "client"
        cid = client_id.strip() or f"tcp-{uuid.uuid4().hex[:8]}"
        resolved_device = _infer_device_name(device_name, peer_ip, clean_role)
        now = _local_timestamp()
        sock_key = id(client_sock)

        is_mobile_like = clean_role != "server" and (
            cid.startswith("mob-") or "(APK)" in resolved_device or "(Mobile" in resolved_device
        )

        stale_sessions: list[dict[str, Any]] = []
        with self._lock:
            prev = self._sessions.get(sock_key)
            identity_changed = prev is not None and (
                prev["client_id"] != cid
                or prev["device_name"] != resolved_device
                or prev.get("role", "client") != clean_role
            )
            existing_lock = (
                prev["send_lock"]
                if prev is not None
                else (send_lock or threading.Lock())
            )
            connected_at = (
                prev["connected_at"]
                if prev is not None
                else now
            )

            for key, existing in list(self._sessions.items()):
                if key == sock_key:
                    continue
                same_id = existing["client_id"] == cid
                same_mobile = (
                    is_mobile_like
                    and existing.get("role", "client") != "server"
                    and existing.get("device_name") == resolved_device
                    and existing.get("ip_address") == peer_ip
                )
                if same_id or same_mobile:
                    stale_sessions.append(self._sessions.pop(key))

            entry = {
                "client_id": cid,
                "device_name": resolved_device,
                "ip_address": peer_ip,
                "port": peer_port,
                "src_endpoint": f"{peer_ip}:{peer_port}",
                "role": clean_role,
                "connected_at": connected_at,
                "last_seen_at": now,
                "status": "Connected",
                "sock": client_sock,
                "send_lock": existing_lock,
            }
            self._sessions[sock_key] = entry
            snapshot = dict(entry)
            snapshot["_identity_changed"] = identity_changed

        for old in stale_sessions:
            self._close_socket(old.get("sock"))

        return snapshot

    def touch(self, client_sock: socket.socket) -> None:
        now = _local_timestamp()
        sock_key = id(client_sock)
        with self._lock:
            entry = self._sessions.get(sock_key)
            if entry is not None:
                entry["last_seen_at"] = now

    def get_session(self, client_sock: socket.socket) -> dict[str, Any] | None:
        with self._lock:
            entry = self._sessions.get(id(client_sock))
            return dict(entry) if entry is not None else None

    def unregister(self, client_sock: socket.socket) -> dict[str, Any] | None:
        with self._lock:
            entry = self._sessions.pop(id(client_sock), None)
            return dict(entry) if entry is not None else None

    def get_connected_clients(self) -> list[dict[str, Any]]:
        """Return active managed client sessions (server & admin consoles excluded)."""
        with self._lock:
            return [
                {
                    "client_id": e["client_id"],
                    "device_name": e["device_name"],
                    "ip_address": e["ip_address"],
                    "port": e["port"],
                    "src_endpoint": e["src_endpoint"],
                    "role": e.get("role", "client"),
                    "connected_at": e["connected_at"],
                    "last_seen_at": e["last_seen_at"],
                    "status": e["status"],
                }
                for e in self._sessions.values()
                if e.get("role", "client") not in ("server", "admin")
            ]

    def get_online_admin_count(self) -> int:
        with self._lock:
            return sum(
                1 for e in self._sessions.values() if e.get("role", "client") == "admin"
            )

    def find_device_by_ip(self, ip_address: str) -> str:
        with self._lock:
            for entry in reversed(list(self._sessions.values())):
                if entry.get("role", "client") != "server" and entry.get("ip_address") == ip_address:
                    return str(entry.get("device_name") or ip_address)
        return ""

    @property
    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def _next_push_seq(self) -> int:
        with self._lock:
            self._push_seq = (self._push_seq % 0xFFFFFFFF) + 1
            return self._push_seq

    @staticmethod
    def _close_socket(sock: socket.socket | None) -> None:
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def send_frame(
        self,
        sock: socket.socket,
        send_lock: threading.Lock,
        pkt_type: int,
        seq: int,
        payload_dict: dict[str, Any] | None,
    ) -> tuple[bytes, bytes]:
        frame = encode_frame(pkt_type, seq, payload_dict)
        with send_lock:
            sock.sendall(frame)
        return frame[:HEADER_SIZE], frame[HEADER_SIZE:]

    def broadcast_push(
        self,
        event_name: str,
        data: dict[str, Any],
        *,
        target_role: str | None = None,
        target_client_id: str | None = None,
        record_trace: bool = True,
    ) -> int:
        seq = self._next_push_seq()
        push_payload: dict[str, Any] = {
            "event": event_name,
            "action": data.get("action", event_name) if isinstance(data, dict) else event_name,
            "timestamp": _utc_timestamp(),
            "data": data,
        }
        frame = encode_frame(PacketType.PUSH, seq, push_payload)
        raw_header = frame[:HEADER_SIZE]
        raw_body = frame[HEADER_SIZE:]
        clean_target_cid = (target_client_id or "").strip()

        with self._lock:
            targets = [
                (
                    key,
                    e["sock"],
                    e["send_lock"],
                    e["ip_address"],
                    e["port"],
                    e["device_name"],
                    e.get("role", "client"),
                )
                for key, e in self._sessions.items()
                if (target_role is None or e.get("role", "client") == target_role)
                and (not clean_target_cid or e.get("client_id") == clean_target_cid)
            ]

        delivered = 0
        for sock_key, sock, send_lock, peer_ip, peer_port, device_name, session_role in targets:
            broken = False
            try:
                with send_lock:
                    sock.settimeout(2.0)
                    try:
                        sock.sendall(frame)
                    finally:
                        try:
                            sock.settimeout(None)
                        except OSError:
                            pass
                delivered += 1
                if record_trace:
                    net_info = _get_network_info()
                    local_ip = _resolve_socket_local_ip(sock, peer_ip, net_info["lan_ip"])
                    _record_packet_trace(
                        direction="SERVER->PUSH",
                        packet_type="PUSH",
                        seq=seq,
                        raw_header=raw_header,
                        raw_body=raw_body,
                        src_endpoint=f"{local_ip}:{_ACTIVE_TCP_PORT}",
                        dst_endpoint=f"{peer_ip}:{peer_port}",
                        action=f"PUSH:{event_name}",
                        status_code=200,
                        status="PUSH",
                        latency_ms=0.0,
                        client_ip=peer_ip,
                        device=device_name,
                        payload_summary=_summarize_push_trace(event_name, data),
                        raw_payload=push_payload,
                        role=session_role,
                        emit_push=False,
                    )
            except OSError:
                broken = True

            if broken:
                with self._lock:
                    current = self._sessions.get(sock_key)
                    if current is not None and current["sock"] is sock:
                        self._sessions.pop(sock_key, None)
                self._close_socket(sock)
        return delivered

    def disconnect_client(self, client_id: str) -> dict[str, Any] | None:
        removed_entry: dict[str, Any] | None = None
        target_items: list[tuple[socket.socket, threading.Lock, str, int, str]] = []
        with self._lock:
            for key, entry in list(self._sessions.items()):
                if entry["client_id"] == client_id:
                    removed_entry = dict(self._sessions.pop(key))
                    target_items.append(
                        (
                            entry["sock"],
                            entry["send_lock"],
                            entry["ip_address"],
                            entry["port"],
                            entry["device_name"],
                        )
                    )

        if not target_items:
            return None

        seq = self._next_push_seq()
        kick_payload = {
            "event": "kicked",
            "action": "kicked",
            "timestamp": _utc_timestamp(),
            "data": {
                "action": "kicked",
                "client_id": client_id,
                "message": "Phiên của bạn đã bị ngắt kết nối từ Server Console.",
                "timestamp": _utc_timestamp(),
            },
        }
        kick_frame = encode_frame(PacketType.PUSH, seq, kick_payload)
        for sock, send_lock, _, _, _ in target_items:
            try:
                with send_lock:
                    sock.sendall(kick_frame)
            except OSError:
                pass
            self._close_socket(sock)

        return removed_entry

    def close_all(self) -> None:
        with self._lock:
            socks = [e["sock"] for e in self._sessions.values()]
            self._sessions.clear()
        for s in socks:
            self._close_socket(s)


SESSION_BROKER = ClientSessionBroker()

_TRACE_LOCK = threading.Lock()
_SERVER_TRACES: deque[dict[str, Any]] = deque(maxlen=150)
_TRACE_SEQ = 0


def _get_recent_traces(limit: int = 40) -> list[dict[str, Any]]:
    with _TRACE_LOCK:
        return list(_SERVER_TRACES)[:limit]


def _find_trace_by_id_or_index(key: str) -> dict[str, Any] | None:
    needle = key.strip()
    if not needle:
        return None
    with _TRACE_LOCK:
        traces = list(_SERVER_TRACES)
    for item in traces:
        if item["id"] == needle:
            return item
    if needle.isdigit():
        num = int(needle)
        # Match either pkt-<num> or 1-based index in recent traces.
        for item in traces:
            if item["id"] == f"pkt-{num}":
                return item
        if 1 <= num <= len(traces):
            return traces[num - 1]
    return None


def _summarize_action_trace(
    action: str,
    payload: dict[str, Any],
    status_code: int,
    result: Any,
) -> str:
    if status_code >= 400:
        err = result.get("error") if isinstance(result, dict) else str(result or "")
        return f"ERR {status_code} · {err or 'Yêu cầu thất bại'}"

    if action == "HELLO":
        dev = payload.get("device_name") or (result.get("device_name") if isinstance(result, dict) else "Client")
        return f"Client '{dev}' bắt tay TCP HELLO thành công"
    if action == "PING":
        return "Keep-Alive PING -> PONG"
    if action == "ADD_FOOD":
        name = payload.get("food_name") or (result.get("food_name") if isinstance(result, dict) else "") or f"food#{payload.get('food_id', '?')}"
        qty = payload.get("quantity", payload.get("current_quantity", ""))
        return f"Ghi CSDL (INSERT): Nhập kho '{name}' (SL: {qty}) -> Broadcast PUSH"
    if action == "USE_FOOD":
        qty = payload.get("quantity", payload.get("quantity_used", ""))
        item_id = payload.get("item_id", "?")
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Ghi CSDL (ACID RLock): Xuất dùng lô #{item_id}{label} (SL: -{qty}) -> Broadcast PUSH"
    if action == "UPDATE_FOOD":
        return f"Ghi CSDL (UPDATE): Sửa thông tin lô #{payload.get('item_id', '?')} -> Broadcast PUSH"
    if action == "ADJUST_FOOD":
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Ghi CSDL (ADJUST): Kiểm kê lô #{payload.get('item_id', '?')}{label} -> SL: {payload.get('new_quantity', payload.get('quantity', '?'))} -> Broadcast PUSH"
    if action == "DELETE_FOOD":
        fname = result.get("food_name", "") if isinstance(result, dict) else ""
        label = f" '{fname}'" if fname else ""
        return f"Ghi CSDL (SOFT DELETE): Hủy lô #{payload.get('item_id', '?')}{label} -> Broadcast PUSH"
    if action == "GET_FEFO":
        cnt = len(result.get("items", [])) if isinstance(result, dict) else 0
        return f"Xếp hạng FEFO -> trả {cnt} lô thực phẩm"
    if action == "GET_INVENTORY":
        cnt = len(result) if isinstance(result, list) else len(result.get("items", [])) if isinstance(result, dict) else 0
        return f"Truy vấn tồn kho -> {cnt} lô"
    if action == "GET_ALERTS":
        if isinstance(result, dict):
            counts = result.get("counts", {})
            return (
                f"Quét cảnh báo kép -> {counts.get('expired', 0)} hết hạn, "
                f"{counts.get('expiring_soon', 0)} cận hạn, {counts.get('low_stock', 0)} sắp hết"
            )
        return "Quét cảnh báo hết hạn & tồn thấp"
    if action == "GET_SHOPPING_LIST":
        return "Tạo danh sách đi chợ gom 3 quầy siêu thị"
    if action == "SUGGEST_RECIPES":
        cnt = len(result) if isinstance(result, list) else 0
        return f"Gợi ý món ăn FEFO Match Score -> {cnt} công thức"
    if action == "GET_RECIPES":
        return "Tải danh sách công thức món ăn"
    if action == "GET_CATALOGS":
        return "Tải danh mục loại, đơn vị, vị trí & thực phẩm"
    if action == "GET_AUDIT_LOG":
        cnt = len(result) if isinstance(result, list) else 0
        return f"Truy xuất Audit Trail -> {cnt} bản ghi"
    if action == "SET_SIMULATION_DATE":
        new_d = payload.get("simulation_date") or payload.get("new_date") or "?"
        return f"Ghi CSDL: Đổi mốc ngày giả lập sang {new_d} -> Broadcast PUSH"
    if action == "UPDATE_SYSTEM_CONFIG":
        return "Ghi CSDL: Lưu cấu hình FEFO & hệ thống -> Broadcast PUSH"
    if action == "CREATE_SNAPSHOT":
        return "Tạo bản sao lưu SQLite Online Backup (seed_backup.db)"
    if action == "QUICK_RESET":
        return "Khôi phục CSDL mẫu 1 chạm (Quick Reset) -> Broadcast PUSH"
    if action == "RUNTIME_CONTROL":
        return "Điều khiển Runtime Server (Listener/DB/Fault)"
    if action == "DISCONNECT_CLIENT":
        return f"Ngắt phiên kết nối client_id={payload.get('client_id', '?')}"
    if action == "ADMIN_VERIFY_PIN":
        return "Admin xác thực mã PIN quản trị"
    if action == "ADMIN_OVERVIEW":
        cnt = len(result.get("clients", [])) if isinstance(result, dict) else 0
        return f"Admin tải tổng quan Client -> {cnt} thiết bị online"
    if action == "ADMIN_WARN":
        target = payload.get("target_client_id") or "Tất cả Client"
        return f"Admin phát PUSH cảnh báo tới {target}"
    if action == "ADMIN_RESTRICT_CLIENT":
        cid = payload.get("client_id", "?")
        state = "KHÓA GHI (Chỉ đọc)" if payload.get("restricted", True) else "MỞ KHÓA GHI"
        return f"Admin đổi quyền client_id={cid} -> {state}"
    if action == "ADMIN_CLEAR_NOTICES":
        return "Admin xóa lịch sử thông báo cảnh báo"
    if action == "AI_SCAN":
        if isinstance(result, dict) and result.get("recognized"):
            fields = result.get("suggested_fields") or {}
            fname = fields.get("food_name") or "Thực phẩm"
            conf = int(round(float(result.get("confidence") or 0) * 100))
            return f"Gemini AI Vision nhận diện '{fname}' ({conf}%)"
        return "AI Vision chưa nhận diện được ảnh"
    if action == "AI_SUGGEST_RECIPES":
        return "Gemini AI gợi ý món ăn bổ sung từ tồn kho"
    return f"Xử lý {action} -> {status_code}"


def _summarize_push_trace(event_name: str, data: dict[str, Any]) -> str:
    payload = data if isinstance(data, dict) else {}
    action = str(payload.get("action") or "").strip()
    if event_name == "runtime_changed":
        if action == "fault_triggered":
            fault = payload.get("fault") or "FAULT"
            target = payload.get("target_action") or ""
            return f"Kích hoạt tiêm lỗi {fault}" + (f" ({target})" if target else "")
        rc = payload.get("runtime_control") if isinstance(payload.get("runtime_control"), dict) else {}
        listener = "ON" if rc.get("server_running", True) else "OFF"
        db_state = "OK" if rc.get("db_healthy", True) else "ERR"
        fault_mode = str(rc.get("force_next_error") or "NONE").strip().upper()
        suffix = f" · Fault={fault_mode}" if fault_mode != "NONE" else ""
        return f"Cập nhật Runtime: Listener={listener} · DB={db_state}{suffix}"
    if event_name == "clients_changed":
        if action == "client_disconnected":
            return "Danh sách thiết bị cập nhật: ngắt kết nối"
        if action == "client_updated":
            return "Danh sách thiết bị cập nhật: đổi định danh"
        return "Danh sách thiết bị cập nhật: kết nối mới"
    if event_name == "inventory_updated":
        return f"Đồng bộ thay đổi tồn kho FEFO ({action})" if action else "Đồng bộ thay đổi tồn kho FEFO"
    if event_name == "admin_notice":
        notice_txt = str(payload.get("title") or payload.get("message") or "").strip()
        return f"Cảnh báo Admin: {notice_txt}" if notice_txt else "Cảnh báo Admin"
    if event_name == "client_restriction_changed":
        state = "Khóa quyền ghi (Chỉ đọc)" if payload.get("restricted", True) else "Mở khóa quyền ghi"
        return f"Cập nhật khóa quyền ghi Client: {state}"
    return f"Phát sự kiện {event_name}"


def _preview_json(obj: Any, max_len: int = 360) -> str:
    try:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)
    except Exception:
        raw = str(obj)
    if len(raw) <= max_len:
        return raw
    return raw[: max_len - 3] + "..."


def _console_print(line: str) -> None:
    with _PRINT_LOCK:
        print(line, flush=True)


def _record_packet_trace(
    *,
    direction: str,
    packet_type: str,
    seq: int,
    raw_header: bytes,
    raw_body: bytes,
    src_endpoint: str,
    dst_endpoint: str,
    action: str,
    status_code: int,
    status: str,
    latency_ms: float,
    client_ip: str,
    device: str,
    payload_summary: str,
    raw_payload: Any,
    role: str = "client",
    emit_push: bool = True,
) -> dict[str, Any]:
    global _TRACE_SEQ
    header_hex = format_header_hex(raw_header)
    byte_length = len(raw_header) + len(raw_body)
    ts = _local_timestamp()
    clean_role = (role or "client").strip().lower() or "client"

    with _TRACE_LOCK:
        _TRACE_SEQ += 1
        entry = {
            "id": f"pkt-{_TRACE_SEQ}",
            "timestamp": ts,
            "direction": direction,
            "packet_type": packet_type,
            "seq": int(seq),
            "byte_length": byte_length,
            "header_hex": header_hex,
            "src_endpoint": src_endpoint,
            "dst_endpoint": dst_endpoint,
            "action": action,
            "status_code": int(status_code),
            "status": status,
            "latency_ms": max(0, int(round(latency_ms))),
            "client_ip": client_ip,
            "device": device,
            "role": clean_role,
            "payload_summary": payload_summary,
            "raw_payload_preview": _preview_json(raw_payload),
        }
        _SERVER_TRACES.appendleft(entry)

    if _INTERACTIVE_MODE:
        hhmmss = ts.split(" ")[-1]
        lat_str = f" ({entry['latency_ms']}ms)" if direction == "SERVER->CLIENT" else ""
        _console_print(
            f"[{hhmmss}] {direction:<14} {packet_type:<4} seq={seq:<4} {byte_length:>5}B "
            f"{src_endpoint} -> {dst_endpoint} | {action} {status}{lat_str}"
        )

    if emit_push:
        SESSION_BROKER.broadcast_push("server_trace", entry, target_role="server", record_trace=False)

    return entry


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
                raise ProtocolRequestError(f"Chế độ tiêm lỗi không hợp lệ: {mode}")
            _RUNTIME_STATE["force_next_error"] = mode
        return dict(_RUNTIME_STATE)


def _maybe_inject_runtime_fault(
    canonical_action: str,
    is_mutation: bool,
    req_headers: dict[str, str],
) -> tuple[int, dict[str, Any]] | None:
    """Enforce Server Console pause, DB fault simulation, and one-shot fault injection."""
    if req_headers.get("x-client-role", "").strip().lower() == "server":
        return None
    if canonical_action in (
        "HELLO",
        "REGISTER",
        "PING",
        "GET_STATUS",
        "GET_SYNC_STATE",
        "RUNTIME_CONTROL",
        "DISCONNECT_CLIENT",
    ):
        return None

    consumed_fault: str | None = None
    with _RUNTIME_LOCK:
        if not _RUNTIME_STATE["server_running"]:
            return (
                503,
                {
                    "error": "TCP Socket Server đang tạm dừng từ Server Console. Vui lòng bật lại Server.",
                    "code": "SERVER_STOPPED",
                },
            )
        if not _RUNTIME_STATE["db_healthy"]:
            return (
                503,
                {
                    "error": "Mất kết nối CSDL SQLite (đang giả lập sự cố DB từ Server Console).",
                    "code": "DB_ERROR",
                },
            )
        fault = str(_RUNTIME_STATE["force_next_error"])
        if fault != "NONE":
            is_explicit = req_headers.get("x-explicit-action", "") == "1"
            applies = (
                (fault == "CONFLICT_STALE_STOCK" and canonical_action == "USE_FOOD")
                or (fault != "CONFLICT_STALE_STOCK" and (is_mutation or is_explicit))
            )
            if applies:
                consumed_fault = fault
                _RUNTIME_STATE["force_next_error"] = "NONE"

    if consumed_fault is None:
        return None

    SESSION_BROKER.broadcast_push(
        "runtime_changed",
        {
            "action": "fault_triggered",
            "fault": consumed_fault,
            "target_action": canonical_action,
            "runtime_control": _get_runtime_state(),
            "timestamp": _utc_timestamp(),
        },
    )
    if consumed_fault == "TIMEOUT":
        time.sleep(1.5)
        return (
            504,
            {
                "error": "Hết thời gian chờ phản hồi từ TCP Server (Request Timeout — Tiêm lỗi).",
                "code": "TIMEOUT",
            },
        )
    if consumed_fault == "NETWORK_DROP":
        return (
            502,
            {
                "error": "Mất kết nối mạng LAN tới TCP Server giữa chừng (NETWORK_DROP — Tiêm lỗi).",
                "code": "NETWORK_DROP",
            },
        )
    if consumed_fault == "DB_ERROR":
        return (
            500,
            {
                "error": "Lỗi truy vấn CSDL SQLite trên máy chủ (DB_ERROR — Tiêm lỗi).",
                "code": "DB_ERROR",
            },
        )
    if consumed_fault == "CONFLICT_STALE_STOCK":
        return (
            409,
            {
                "error": "Xung đột tồn kho: Thiết bị khác vừa xuất dùng lô này trước yêu cầu của bạn (CONFLICT_STALE_STOCK).",
                "code": "CONFLICT_STALE_STOCK",
            },
        )
    return None


def _load_core_services() -> Any:
    """Import the service facade layer (`server.core_services`)."""
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)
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
        fn = getattr(services, name, None)
        if callable(fn):
            return fn
    raise ServiceUnavailableError(
        f"Tầng nghiệp vụ chưa khai báo hàm phù hợp (đang tìm: {', '.join(candidates)})."
    )


def _call_with_query(function: Any, query: dict[str, Any]) -> Any:
    try:
        sig = inspect.signature(function)
    except (TypeError, ValueError):
        return function()
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return function(**query)
    accepted = {
        k: v
        for k, v in query.items()
        if k in params
        and params[k].kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return function(**accepted)


def _call_with_payload(function: Any, payload: dict[str, Any]) -> Any:
    try:
        sig = inspect.signature(function)
    except (TypeError, ValueError):
        return function(payload)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return function(**payload)
    if len(params) == 1:
        only = next(iter(params.values()))
        if only.name in {"payload", "data", "body", "request_data"}:
            return function(payload)
    accepted = {
        k: v
        for k, v in payload.items()
        if k in params
        and params[k].kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    required = [
        p.name
        for p in params.values()
        if p.default is inspect.Parameter.empty
        and p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    ]
    missing = [name for name in required if name not in accepted]
    if missing:
        raise ProtocolRequestError(f"Thiếu trường bắt buộc trong JSON: {', '.join(missing)}.")
    return function(**accepted)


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
        raise ProtocolRequestError("Thiếu trường simulation_date (YYYY-MM-DD).")
    return {"simulation_date": str(date_val), "new_date_str": str(date_val)}


def _build_status_enrichment() -> dict[str, Any]:
    net_info = _get_network_info()
    lan_ip = net_info["lan_ip"]
    clients = SESSION_BROKER.get_connected_clients()
    return {
        "port": _ACTIVE_TCP_PORT,
        "tcp_port": _ACTIVE_TCP_PORT,
        "udp_port": _ACTIVE_UDP_PORT,
        "protocol": "FEFO/1.0 TCP Binary Frame (14B + JSON UTF-8)",
        "wireshark_filter": f"tcp.port == {_ACTIVE_TCP_PORT}",
        "lan_ip": lan_ip,
        "wifi_ssid": net_info["wifi_ssid"],
        "server_time": _local_timestamp(),
        "sse_subscribers": len(clients),
        "online_admins": SESSION_BROKER.get_online_admin_count(),
        "connected_clients": clients,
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
    actor_device = str(payload.get("actor_device", "")).strip() if isinstance(payload, dict) else ""
    SESSION_BROKER.broadcast_push(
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


# ---------------------------------------------------------------------------
# Uniform Action & Path Alias Routing Table
# ---------------------------------------------------------------------------

_PATH_TO_ACTION: dict[str, tuple[str, str]] = {
    "/api/status": ("GET", "GET_STATUS"),
    "/api/sync-state": ("GET", "GET_SYNC_STATE"),
    "/api/catalogs": ("GET", "GET_CATALOGS"),
    "/api/fefo": ("GET", "GET_FEFO"),
    "/api/inventory": ("GET", "GET_INVENTORY"),
    "/api/alerts": ("GET", "GET_ALERTS"),
    "/api/shopping-list": ("GET", "GET_SHOPPING_LIST"),
    "/api/recipes": ("GET", "GET_RECIPES"),
    "/api/recipes/suggest": ("GET", "SUGGEST_RECIPES"),
    "/api/audit-log": ("GET", "GET_AUDIT_LOG"),
    "/api/simulation/date": ("POST", "SET_SIMULATION_DATE"),
    "/api/food/add": ("POST", "ADD_FOOD"),
    "/api/food/update": ("POST", "UPDATE_FOOD"),
    "/api/food/use": ("POST", "USE_FOOD"),
    "/api/food/adjust": ("POST", "ADJUST_FOOD"),
    "/api/food/delete": ("POST", "DELETE_FOOD"),
    "/api/catalogs/category/save": ("POST", "SAVE_CATEGORY"),
    "/api/catalogs/category/delete": ("POST", "DELETE_CATEGORY"),
    "/api/catalogs/unit/save": ("POST", "SAVE_UNIT"),
    "/api/catalogs/unit/delete": ("POST", "DELETE_UNIT"),
    "/api/catalogs/location/save": ("POST", "SAVE_LOCATION"),
    "/api/catalogs/location/delete": ("POST", "DELETE_LOCATION"),
    "/api/recipes/save": ("POST", "SAVE_RECIPE"),
    "/api/recipes/delete": ("POST", "DELETE_RECIPE"),
    "/api/system/config": ("POST", "UPDATE_SYSTEM_CONFIG"),
    "/api/system/runtime-control": ("POST", "RUNTIME_CONTROL"),
    "/api/system/disconnect-client": ("POST", "DISCONNECT_CLIENT"),
    "/api/system/snapshot": ("POST", "CREATE_SNAPSHOT"),
    "/api/system/reset": ("POST", "QUICK_RESET"),
    "/api/ai/scan": ("POST", "AI_SCAN"),
    "/api/ai/suggest-recipes": ("POST", "AI_SUGGEST_RECIPES"),
}

_CANONICAL_ALIASES: dict[str, str] = {
    "GET_METADATA": "GET_CATALOGS",
    "REGISTER": "HELLO",
}

_MUTATION_ACTIONS: set[str] = {
    "SET_SIMULATION_DATE",
    "ADD_FOOD",
    "UPDATE_FOOD",
    "USE_FOOD",
    "ADJUST_FOOD",
    "DELETE_FOOD",
    "SAVE_CATEGORY",
    "DELETE_CATEGORY",
    "SAVE_UNIT",
    "DELETE_UNIT",
    "SAVE_LOCATION",
    "DELETE_LOCATION",
    "SAVE_RECIPE",
    "DELETE_RECIPE",
    "UPDATE_SYSTEM_CONFIG",
    "CREATE_SNAPSHOT",
    "QUICK_RESET",
    "AI_SCAN",
    "AI_SUGGEST_RECIPES",
}


def _resolve_canonical_action(
    action_or_method: str,
    path_or_payload: str | dict[str, Any] | None,
    query: dict[str, Any] | None,
    payload: dict[str, Any] | None,
) -> tuple[str | None, dict[str, Any], dict[str, Any], tuple[int, dict[str, Any]] | None]:
    """Normalize either `(method, path, query, payload)` or `(action, payload, query)` calls."""
    token = str(action_or_method or "").strip()
    upper_token = token.upper()

    # Case 1: legacy 4-arg `_dispatch("GET", "/api/fefo", query, payload)`
    if upper_token in ("GET", "POST", "OPTIONS", "HEAD") and isinstance(path_or_payload, str):
        if upper_token == "OPTIONS":
            return None, {}, {}, (204, {})
        raw_path = path_or_payload.split("?", 1)[0].rstrip("/") or "/"
        route = _PATH_TO_ACTION.get(raw_path)
        if route is None:
            return None, {}, {}, (404, {"error": "Không tìm thấy API.", "path": raw_path})
        expected_method, canonical = route
        if upper_token != expected_method:
            return (
                None,
                {},
                {},
                (
                    405,
                    {
                        "error": "Phương thức không được hỗ trợ cho API này.",
                        "expected_method": expected_method,
                    },
                ),
            )
        return canonical, dict(query or {}), dict(payload or {}), None

    # Case 2: combined `"GET /api/status"` or `"POST /api/food/use"`
    eff_payload = dict(path_or_payload) if isinstance(path_or_payload, dict) else dict(payload or {})
    eff_query = dict(query or {})
    if " " in token and "/" in token:
        method_part, path_part = token.split(None, 1)
        raw_path = path_part.split("?", 1)[0].rstrip("/") or "/"
        route = _PATH_TO_ACTION.get(raw_path)
        if route is None:
            return None, {}, {}, (404, {"error": "Không tìm thấy API.", "path": raw_path})
        expected_method, canonical = route
        if method_part.upper() != expected_method:
            return (
                None,
                {},
                {},
                (
                    405,
                    {
                        "error": "Phương thức không được hỗ trợ cho API này.",
                        "expected_method": expected_method,
                    },
                ),
            )
        return canonical, eff_query, eff_payload, None

    # Case 3: path-only `"/api/status"`
    if token.startswith("/"):
        raw_path = token.split("?", 1)[0].rstrip("/") or "/"
        route = _PATH_TO_ACTION.get(raw_path)
        if route is None:
            return None, {}, {}, (404, {"error": "Không tìm thấy API.", "path": raw_path})
        return route[1], eff_query, eff_payload, None

    # Case 4: canonical action name e.g. `"USE_FOOD"`, `"GET_STATUS"`
    canonical = _CANONICAL_ALIASES.get(upper_token, upper_token)
    return canonical, eff_query, eff_payload, None


def _handle_get_status(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    fn = _find_service(services, ("get_status",))
    status_data = _call_with_query(fn, query)
    if isinstance(status_data, dict):
        status_data = dict(status_data)
        status_data.update(_build_status_enrichment())
    return 200, status_data


def _handle_get_sync_state(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    ver_fn = getattr(services, "get_data_version", None)
    current_ver = int(ver_fn()) if callable(ver_fn) else 0
    since_raw = str(query.get("since_version", payload.get("since_version", ""))).strip()
    if since_raw.isdigit() and int(since_raw) == current_ver and current_ver > 0:
        net_info = _get_network_info()
        unchanged_payload: dict[str, Any] = {
            "ok": True,
            "unchanged": True,
            "data_version": current_ver,
            "lan_ip": net_info["lan_ip"],
            "wifi_ssid": net_info["wifi_ssid"],
            "tcp_port": _ACTIVE_TCP_PORT,
            "udp_port": _ACTIVE_UDP_PORT,
            "online_admins": SESSION_BROKER.get_online_admin_count(),
            "connected_clients": SESSION_BROKER.get_connected_clients(),
            "runtime_control": _get_runtime_state(),
        }
        if req_headers.get("x-client-role", "").strip().lower() == "server":
            unchanged_payload["recent_traces"] = _get_recent_traces(40)
        return 200, unchanged_payload
    sync_fn = _find_service(services, ("get_sync_state",))
    bundle = dict(_call_with_query(sync_fn, query))
    st = dict(bundle.get("status") or {})
    st.update(_build_status_enrichment())
    bundle["status"] = st
    bundle["unchanged"] = False
    return 200, bundle


def _make_query_handler(
    candidates: tuple[str, ...],
) -> Callable[[Any, dict[str, Any], dict[str, Any], dict[str, str]], tuple[int, Any]]:
    def _handler(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
        fn = _find_service(services, candidates)
        merged = {**payload, **query}
        return 200, _call_with_query(fn, merged)
    return _handler


def _make_mutation_handler(
    candidates: tuple[str, ...],
    *,
    event_action: str | None = None,
    status_code: int = 200,
    normalizer: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    pass_raw_dict: bool = False,
) -> Callable[[Any, dict[str, Any], dict[str, Any], dict[str, str]], tuple[int, Any]]:
    def _handler(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
        fn = _find_service(services, candidates)
        effective = normalizer(payload) if normalizer is not None else payload
        result = fn(effective) if pass_raw_dict else _call_with_payload(fn, effective)
        if event_action is not None:
            _publish_inventory_update(services, event_action, result, payload, req_headers)
        return status_code, result
    return _handler


def _handle_use_food(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    fn = _find_service(services, ("use_food",))
    item_id = payload.get("item_id")
    quantity = payload.get("quantity", payload.get("quantity_used", payload.get("use_quantity")))
    reason = payload.get("reason", "Nấu ăn hàng ngày")
    actor_device = payload.get("actor_device", "Client")
    if item_id is None or quantity is None:
        raise ProtocolRequestError("JSON cần có item_id và quantity (hoặc quantity_used).")
    try:
        result = fn(int(item_id), float(quantity), str(reason), str(actor_device))
    except (TypeError, ValueError) as exc:
        raise ProtocolRequestError(str(exc)) from exc
    _publish_inventory_update(services, "food_used", result, payload, req_headers)
    return 200, result


def _handle_runtime_control(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    next_state = _update_runtime_state(payload)
    SESSION_BROKER.broadcast_push(
        "runtime_changed",
        {
            "action": "runtime_changed",
            "runtime_control": next_state,
            "timestamp": _utc_timestamp(),
        },
    )
    return 200, {"ok": True, "runtime_control": next_state}


def _handle_disconnect_client(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    cid = str(payload.get("client_id", "")).strip()
    if not cid:
        raise ProtocolRequestError("Thiếu trường client_id.")
    removed = SESSION_BROKER.disconnect_client(cid)
    if removed is not None:
        SESSION_BROKER.broadcast_push(
            "clients_changed",
            {
                "action": "client_disconnected",
                "client_id": cid,
                "device_name": removed.get("device_name", "Client"),
                "ip_address": removed.get("ip_address", ""),
                "connected_clients": SESSION_BROKER.get_connected_clients(),
                "timestamp": _utc_timestamp(),
            },
        )
    return 200, {"ok": True, "client_id": cid, "disconnected": removed is not None}


_ADMIN_LOCK = threading.Lock()
_ADMIN_NOTICES: deque[dict[str, Any]] = deque(maxlen=50)
_RESTRICTED_CLIENTS: dict[str, dict[str, Any]] = {}


def _get_admin_restriction_info(client_id: str) -> dict[str, Any] | None:
    clean = client_id.strip()
    with _ADMIN_LOCK:
        if clean and clean in _RESTRICTED_CLIENTS:
            return dict(_RESTRICTED_CLIENTS[clean])
        if "*" in _RESTRICTED_CLIENTS:
            return dict(_RESTRICTED_CLIENTS["*"])
    return None


def _get_recent_admin_notices(limit: int = 30) -> list[dict[str, Any]]:
    with _ADMIN_LOCK:
        return list(_ADMIN_NOTICES)[:limit]


def _check_client_restricted(
    canonical_action: str,
    req_headers: dict[str, str],
) -> tuple[int, dict[str, Any]] | None:
    if canonical_action not in _MUTATION_ACTIONS:
        return None
    role = str(req_headers.get("x-client-role", "client")).strip().lower()
    if role in ("admin", "server"):
        return None
    cid = str(req_headers.get("x-client-id", "")).strip()
    info = _get_admin_restriction_info(cid)
    if not info:
        return None
    reason = str(info.get("reason") or "Admin đang tạm khóa quyền ghi (chế độ chỉ đọc).")
    return (
        403,
        {
            "error": f"Thao tác ghi bị tạm khóa bởi Admin: {reason}",
            "code": "ADMIN_RESTRICTED",
            "reason": reason,
        },
    )


def _handle_admin_verify_pin(
    services: Any,
    query: dict[str, Any],
    payload: dict[str, Any],
    req_headers: dict[str, str],
) -> tuple[int, Any]:
    submitted = str(payload.get("pin", "")).strip()
    expected = _read_pairing_pin() or "4829"
    if not submitted or submitted != expected:
        return (
            401,
            {
                "ok": False,
                "authenticated": False,
                "error": "Mã PIN Admin không chính xác (mặc định là mã PIN hệ thống).",
                "code": "INVALID_ADMIN_PIN",
            },
        )
    return 200, {
        "ok": True,
        "authenticated": True,
        "role": "admin",
        "message": "Xác thực Admin App thành công.",
    }


def _handle_admin_overview(
    services: Any,
    query: dict[str, Any],
    payload: dict[str, Any],
    req_headers: dict[str, str],
) -> tuple[int, Any]:
    net_info = _get_network_info()
    clients = SESSION_BROKER.get_connected_clients()
    with _ADMIN_LOCK:
        restrictions = {cid: dict(info) for cid, info in _RESTRICTED_CLIENTS.items()}
        notices = list(_ADMIN_NOTICES)
    global_rest = restrictions.get("*")
    enriched_clients = []
    for c in clients:
        cid = str(c.get("client_id", ""))
        r_info = restrictions.get(cid) or global_rest
        enriched_clients.append(
            {
                **c,
                "restricted": bool(r_info),
                "restricted_reason": str(r_info.get("reason", "")) if r_info else "",
                "write_locked": bool(r_info),
            }
        )
    return 200, {
        "ok": True,
        "clients": enriched_clients,
        "restricted_clients": restrictions,
        "global_write_locked": bool(global_rest),
        "notices": notices,
        "online_admins": SESSION_BROKER.get_online_admin_count(),
        "runtime_control": _get_runtime_state(),
        "pairing_pin": _read_pairing_pin(),
        "lan_ip": net_info["lan_ip"],
        "wifi_ssid": net_info["wifi_ssid"],
        "tcp_port": _ACTIVE_TCP_PORT,
        "udp_port": _ACTIVE_UDP_PORT,
        "recent_traces": _get_recent_traces(40),
    }


def _handle_admin_warn(
    services: Any,
    query: dict[str, Any],
    payload: dict[str, Any],
    req_headers: dict[str, str],
) -> tuple[int, Any]:
    message = str(payload.get("message", "")).strip()
    if not message:
        raise ProtocolRequestError("Nội dung cảnh báo Admin không được để trống.")
    title = str(payload.get("title", "Cảnh báo từ Quản trị viên")).strip() or "Cảnh báo từ Quản trị viên"
    severity = str(payload.get("severity", "warning")).strip().lower()
    if severity not in ("info", "warning", "critical"):
        severity = "warning"
    target_client_id = str(payload.get("target_client_id", "")).strip()
    sender = str(payload.get("sender", "FEFO-Admin")).strip() or "FEFO-Admin"
    notice = {
        "id": f"adm-{uuid.uuid4().hex[:8]}",
        "title": title,
        "message": message,
        "severity": severity,
        "target_client_id": target_client_id,
        "sender": sender,
        "created_at": _local_timestamp(),
        "timestamp": _utc_timestamp(),
    }
    with _ADMIN_LOCK:
        _ADMIN_NOTICES.appendleft(notice)
    delivered = SESSION_BROKER.broadcast_push(
        "admin_notice",
        notice,
        target_client_id=target_client_id or None,
    )
    SESSION_BROKER.broadcast_push(
        "admin_state_changed",
        {"action": "admin_notice_sent", "notice": notice, "timestamp": _utc_timestamp()},
    )
    return 200, {"ok": True, "notice": notice, "delivered": delivered}


def _handle_admin_restrict_client(
    services: Any,
    query: dict[str, Any],
    payload: dict[str, Any],
    req_headers: dict[str, str],
) -> tuple[int, Any]:
    cid = str(payload.get("client_id", "")).strip()
    if not cid:
        raise ProtocolRequestError("Thiếu trường client_id cần phân quyền.")
    restricted = bool(payload.get("restricted", True))
    reason = str(payload.get("reason", "Admin tạm khóa quyền ghi (chế độ chỉ đọc).")).strip()
    if restricted and not reason:
        reason = "Admin tạm khóa quyền ghi (chế độ chỉ đọc)."
    updated_at = _local_timestamp()
    with _ADMIN_LOCK:
        if restricted:
            _RESTRICTED_CLIENTS[cid] = {
                "client_id": cid,
                "restricted": True,
                "reason": reason,
                "updated_at": updated_at,
            }
        else:
            _RESTRICTED_CLIENTS.pop(cid, None)
    event_data = {
        "client_id": cid,
        "restricted": restricted,
        "reason": reason if restricted else "",
        "updated_at": updated_at,
        "timestamp": _utc_timestamp(),
    }
    SESSION_BROKER.broadcast_push(
        "client_restriction_changed",
        event_data,
        target_client_id=None if cid == "*" else cid,
    )
    SESSION_BROKER.broadcast_push(
        "admin_state_changed",
        {"action": "client_restriction_changed", **event_data},
    )
    return 200, {"ok": True, **event_data}


def _handle_admin_clear_notices(
    services: Any,
    query: dict[str, Any],
    payload: dict[str, Any],
    req_headers: dict[str, str],
) -> tuple[int, Any]:
    with _ADMIN_LOCK:
        cleared = len(_ADMIN_NOTICES)
        _ADMIN_NOTICES.clear()
    SESSION_BROKER.broadcast_push(
        "admin_state_changed",
        {"action": "admin_notices_cleared", "cleared": cleared, "timestamp": _utc_timestamp()},
    )
    return 200, {"ok": True, "cleared": cleared}


def _handle_ai_scan(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    fn = _find_service(services, ("scan_food_image",))
    image_b64 = str(payload.get("image_base64") or "").strip()
    if not image_b64:
        raise ProtocolRequestError("Thiếu trường image_base64 để nhận diện AI Vision.")
    result = fn(
        image_base64=image_b64,
        mime_type=str(payload.get("mime_type") or payload.get("image_mime_type") or "image/jpeg"),
        file_name=str(payload.get("file_name") or ""),
        system_date=payload.get("system_date"),
    )
    return 200, result


def _handle_ai_suggest_recipes(services: Any, query: dict[str, Any], payload: dict[str, Any], req_headers: dict[str, str]) -> tuple[int, Any]:
    fn = _find_service(services, ("suggest_ai_recipes",))
    result = fn(
        focus_food_name=str(payload.get("focus_food_name") or ""),
        system_date=payload.get("system_date"),
    )
    return 200, result


_ACTION_HANDLERS: dict[
    str,
    Callable[[Any, dict[str, Any], dict[str, Any], dict[str, str]], tuple[int, Any]],
] = {
    "GET_STATUS": _handle_get_status,
    "GET_SYNC_STATE": _handle_get_sync_state,
    "GET_CATALOGS": _make_query_handler(("get_catalogs", "get_metadata")),
    "GET_FEFO": _make_query_handler(("get_fefo_recommendations", "get_fefo_items", "get_fefo_list", "get_fefo")),
    "GET_INVENTORY": _make_query_handler(("get_inventory", "get_all_inventory", "list_food_items", "get_food_items")),
    "GET_ALERTS": _make_query_handler(("get_alerts", "get_inventory_alerts", "scan_alerts")),
    "GET_SHOPPING_LIST": _make_query_handler(("get_shopping_list",)),
    "GET_RECIPES": _make_query_handler(("get_recipes", "get_all_recipes")),
    "SUGGEST_RECIPES": _make_query_handler(("suggest_recipes",)),
    "GET_AUDIT_LOG": _make_query_handler(("get_audit_log", "get_audit_logs", "list_inventory_transactions")),
    "SET_SIMULATION_DATE": _make_mutation_handler(
        ("set_simulation_date", "set_system_date", "update_simulation_date"),
        event_action="simulation_date",
        normalizer=_normalize_date_payload,
    ),
    "ADD_FOOD": _make_mutation_handler(
        ("add_food_item", "add_food", "create_food_item"),
        event_action="food_added",
        status_code=201,
        normalizer=_normalize_add_payload,
    ),
    "UPDATE_FOOD": _make_mutation_handler(
        ("update_food_item", "update_food"),
        event_action="food_updated",
        normalizer=_normalize_add_payload,
    ),
    "USE_FOOD": _handle_use_food,
    "ADJUST_FOOD": _make_mutation_handler(
        ("adjust_food", "adjust_food_quantity", "adjust_inventory"),
        event_action="food_adjusted",
        normalizer=_normalize_adjust_payload,
    ),
    "DELETE_FOOD": _make_mutation_handler(
        ("delete_food_item", "soft_delete_food", "delete_food"),
        event_action="food_deleted",
    ),
    "SAVE_CATEGORY": _make_mutation_handler(("save_category",), event_action="catalog_updated"),
    "DELETE_CATEGORY": _make_mutation_handler(("delete_category",), event_action="catalog_updated"),
    "SAVE_UNIT": _make_mutation_handler(("save_unit",), event_action="catalog_updated"),
    "DELETE_UNIT": _make_mutation_handler(("delete_unit",), event_action="catalog_updated"),
    "SAVE_LOCATION": _make_mutation_handler(("save_location",), event_action="catalog_updated"),
    "DELETE_LOCATION": _make_mutation_handler(("delete_location",), event_action="catalog_updated"),
    "SAVE_RECIPE": _make_mutation_handler(("save_recipe",), event_action="recipe_updated"),
    "DELETE_RECIPE": _make_mutation_handler(("delete_recipe",), event_action="recipe_updated"),
    "UPDATE_SYSTEM_CONFIG": _make_mutation_handler(
        ("update_system_config",),
        event_action="config_updated",
        pass_raw_dict=True,
    ),
    "RUNTIME_CONTROL": _handle_runtime_control,
    "DISCONNECT_CLIENT": _handle_disconnect_client,
    "ADMIN_VERIFY_PIN": _handle_admin_verify_pin,
    "ADMIN_OVERVIEW": _handle_admin_overview,
    "ADMIN_WARN": _handle_admin_warn,
    "ADMIN_RESTRICT_CLIENT": _handle_admin_restrict_client,
    "ADMIN_CLEAR_NOTICES": _handle_admin_clear_notices,
    "CREATE_SNAPSHOT": _make_mutation_handler(("create_snapshot",), event_action=None),
    "QUICK_RESET": _make_mutation_handler(("quick_reset",), event_action="system_reset"),
    "AI_SCAN": _handle_ai_scan,
    "AI_SUGGEST_RECIPES": _handle_ai_suggest_recipes,
}


def _dispatch(
    action_or_method: str,
    path_or_payload: str | dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    req_headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    """Dispatch canonical actions or path aliases strictly to `server.core_services`."""
    canonical, eff_query, eff_payload, early_err = _resolve_canonical_action(
        action_or_method, path_or_payload, query, payload
    )
    if early_err is not None or canonical is None:
        return early_err or (404, {"error": "Không tìm thấy lệnh."})

    if canonical == "PING":
        return 200, {"ok": True, "pong": True, "server_time": _local_timestamp()}

    if canonical == "HELLO":
        return 200, {"ok": True, "message": "FEFO TCP Socket Session Ready", **_build_status_enrichment()}

    handler = _ACTION_HANDLERS.get(canonical)
    if handler is None:
        return 404, {"error": f"Không hỗ trợ lệnh TCP '{canonical}'.", "action": canonical}

    headers_dict = dict(req_headers or {})
    restricted_hit = _check_client_restricted(canonical, headers_dict)
    if restricted_hit is not None:
        return restricted_hit

    services = _load_core_services()
    return handler(services, eff_query, eff_payload, headers_dict)


def _wrap_wire_response(status_code: int, result: Any) -> dict[str, Any]:
    """Ensure every FEFO RES frame body is a JSON object (`dict`)."""
    if status_code >= 400:
        if isinstance(result, dict):
            out = {"ok": False, "status_code": int(status_code), **result}
            out.setdefault("error", "Yêu cầu không thành công.")
            return out
        return {"ok": False, "status_code": int(status_code), "error": str(result or "Yêu cầu không thành công.")}

    if isinstance(result, dict):
        out = dict(result)
        out.setdefault("ok", True)
        out["status_code"] = int(status_code)
        return out

    if isinstance(result, list):
        return {
            "ok": True,
            "status_code": int(status_code),
            "total": len(result),
            "data": result,
        }

    return {"ok": True, "status_code": int(status_code), "data": result}


def _extract_envelope(envelope: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, str]]:
    action = str(envelope.get("action") or "").strip()
    if not action:
        raise ProtocolRequestError("Thiếu trường 'action' trong gói tin REQ.")

    raw_payload = envelope.get("payload")
    if raw_payload is None:
        reserved = {"action", "query", "headers"}
        payload = {k: v for k, v in envelope.items() if k not in reserved}
    elif isinstance(raw_payload, dict):
        payload = dict(raw_payload)
    else:
        raise ProtocolRequestError("Trường 'payload' phải là một JSON object.")

    raw_query = envelope.get("query")
    query = dict(raw_query) if isinstance(raw_query, dict) else {}

    raw_headers = envelope.get("headers")
    headers: dict[str, str] = {}
    if isinstance(raw_headers, dict):
        for k, v in raw_headers.items():
            headers[str(k).strip().lower()] = str(v)

    return action, payload, query, headers


def _handle_tcp_client(client_sock: socket.socket, client_address: tuple[str, int]) -> None:
    """Handle one persistent FEFO TCP socket client until EOF or disconnect."""
    peer_ip, peer_port = str(client_address[0]), int(client_address[1])
    src_endpoint = f"{peer_ip}:{peer_port}"
    send_lock = threading.Lock()
    session = SESSION_BROKER.register(
        client_sock=client_sock,
        client_address=client_address,
        send_lock=send_lock,
    )
    announced_connect = False

    try:
        try:
            client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        client_sock.settimeout(None)

        while True:
            pkt_type, seq, req_obj, raw_header, raw_body = recv_frame(client_sock)
            started = time.perf_counter()
            SESSION_BROKER.touch(client_sock)
            net_info = _get_network_info()
            local_ip = _resolve_socket_local_ip(client_sock, peer_ip, net_info["lan_ip"])
            dst_endpoint = f"{local_ip}:{_ACTIVE_TCP_PORT}"

            if pkt_type == PacketType.PING:
                session = SESSION_BROKER.get_session(client_sock) or session
                _record_packet_trace(
                    direction="CLIENT->SERVER",
                    packet_type="PING",
                    seq=seq,
                    raw_header=raw_header,
                    raw_body=raw_body,
                    src_endpoint=src_endpoint,
                    dst_endpoint=dst_endpoint,
                    action="PING",
                    status_code=200,
                    status="OK",
                    latency_ms=0.0,
                    client_ip=peer_ip,
                    device=session["device_name"],
                    payload_summary="Giữ kết nối TCP (Heartbeat PING)",
                    raw_payload=req_obj,
                    role=session.get("role", "client"),
                )
                pong_payload = {"ok": True, "pong": True, "server_time": _local_timestamp()}
                res_hdr, res_body = SESSION_BROKER.send_frame(
                    client_sock, send_lock, PacketType.PONG, seq, pong_payload
                )
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                _record_packet_trace(
                    direction="SERVER->CLIENT",
                    packet_type="PONG",
                    seq=seq,
                    raw_header=res_hdr,
                    raw_body=res_body,
                    src_endpoint=dst_endpoint,
                    dst_endpoint=src_endpoint,
                    action="PONG",
                    status_code=200,
                    status="OK",
                    latency_ms=elapsed_ms,
                    client_ip=peer_ip,
                    device=session["device_name"],
                    payload_summary="Phản hồi giữ kết nối (PONG)",
                    raw_payload=pong_payload,
                    role=session.get("role", "client"),
                )
                continue

            if pkt_type != PacketType.REQ:
                err_payload = _wrap_wire_response(
                    400, {"error": f"Server chỉ nhận REQ hoặc PING, nhận được {packet_type_name(pkt_type)}."}
                )
                SESSION_BROKER.send_frame(client_sock, send_lock, PacketType.RES, seq, err_payload)
                continue

            request_id = uuid.uuid4().hex[:12]
            status_code = 200
            raw_result: Any = {}
            action_label = "UNKNOWN"
            canonical_action = "UNKNOWN"
            payload: dict[str, Any] = {}
            req_headers: dict[str, str] = {}

            try:
                action_label, payload, query, req_headers = _extract_envelope(req_obj)
                canonical, eff_query, eff_payload, early_err = _resolve_canonical_action(
                    action_label, None, query, payload
                )
                canonical_action = canonical or action_label.upper()

                if canonical_action == "HELLO":
                    cid = str(
                        eff_payload.get("client_id")
                        or req_headers.get("x-client-id")
                        or session["client_id"]
                    ).strip()
                    dev = str(
                        eff_payload.get("device_name")
                        or eff_payload.get("actor_device")
                        or ""
                    ).strip()
                    role = str(
                        eff_payload.get("role")
                        or req_headers.get("x-client-role")
                        or session.get("role", "client")
                    ).strip().lower()
                    session = SESSION_BROKER.register(
                        client_sock=client_sock,
                        client_address=client_address,
                        client_id=cid,
                        device_name=dev,
                        role=role,
                        send_lock=send_lock,
                    )
                    identity_changed = bool(session.pop("_identity_changed", False))
                    if session.get("role") == "admin":
                        if not announced_connect or identity_changed:
                            announced_connect = True
                            SESSION_BROKER.broadcast_push(
                                "admin_state_changed",
                                {
                                    "action": "admin_connected",
                                    "client_id": session["client_id"],
                                    "device_name": session["device_name"],
                                    "online_admins": SESSION_BROKER.get_online_admin_count(),
                                    "timestamp": _utc_timestamp(),
                                },
                            )
                    elif session.get("role") != "server" and (not announced_connect or identity_changed):
                        action_kind = "client_updated" if announced_connect else "client_connected"
                        announced_connect = True
                        SESSION_BROKER.broadcast_push(
                            "clients_changed",
                            {
                                "action": action_kind,
                                "client_id": session["client_id"],
                                "device_name": session["device_name"],
                                "ip_address": peer_ip,
                                "port": peer_port,
                                "online_admins": SESSION_BROKER.get_online_admin_count(),
                                "connected_clients": SESSION_BROKER.get_connected_clients(),
                                "timestamp": _utc_timestamp(),
                            },
                        )

                session = SESSION_BROKER.get_session(client_sock) or session
                req_headers.setdefault("x-client-role", str(session.get("role", "client")))
                req_headers.setdefault("x-client-id", str(session.get("client_id", "")))

                if early_err is not None:
                    status_code, raw_result = early_err
                else:
                    fault_hit = _maybe_inject_runtime_fault(
                        canonical_action,
                        canonical_action in _MUTATION_ACTIONS,
                        req_headers,
                    )
                    if fault_hit is not None:
                        status_code, raw_result = fault_hit
                    elif canonical_action == "HELLO":
                        services = _load_core_services()
                        ver_fn = getattr(services, "get_data_version", None)
                        data_ver = int(ver_fn()) if callable(ver_fn) else 0
                        r_info = (
                            None
                            if session["role"] in ("admin", "server")
                            else _get_admin_restriction_info(session["client_id"])
                        )
                        hello_data: dict[str, Any] = {
                            "ok": True,
                            "request_id": request_id,
                            "client_id": session["client_id"],
                            "device_name": session["device_name"],
                            "role": session["role"],
                            "data_version": data_ver,
                            "restricted": bool(r_info),
                            "restricted_reason": str(r_info.get("reason", "")) if r_info else "",
                            "active_notices": _get_recent_admin_notices(10),
                            **_build_status_enrichment(),
                        }
                        status_code, raw_result = 200, hello_data
                    else:
                        status_code, raw_result = _dispatch(
                            canonical_action,
                            None,
                            eff_query,
                            eff_payload,
                            req_headers=req_headers,
                        )

            except ProtocolRequestError as exc:
                status_code = exc.status
                raw_result = {"error": str(exc), "request_id": request_id}
            except ValueError as exc:
                status_code = 400
                raw_result = {"error": str(exc), "request_id": request_id}
            except ServiceUnavailableError as exc:
                status_code = 503
                raw_result = {"error": str(exc), "request_id": request_id}
            except Exception:
                LOGGER.exception("%s request failed (%s)", src_endpoint, action_label)
                status_code = 500
                raw_result = {"error": "Lỗi nội bộ máy chủ.", "request_id": request_id}

            wire_response = _wrap_wire_response(status_code, raw_result)
            res_hdr, res_body = SESSION_BROKER.send_frame(
                client_sock, send_lock, PacketType.RES, seq, wire_response
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0

            client_role = req_headers.get("x-client-role", "client").strip().lower()
            is_explicit = req_headers.get("x-explicit-action") == "1"
            is_unchanged_sync = (
                canonical_action == "GET_SYNC_STATE"
                and isinstance(raw_result, dict)
                and raw_result.get("unchanged") is True
            )
            is_bg_status = canonical_action in ("GET_STATUS", "ADMIN_OVERVIEW")
            is_server_full_sync_poll = (
                client_role in ("server", "admin") and canonical_action == "GET_SYNC_STATE"
            )
            skip_trace = (
                status_code < 400
                and not is_explicit
                and (is_unchanged_sync or is_bg_status or is_server_full_sync_poll)
            )
            if not skip_trace:
                _record_packet_trace(
                    direction="CLIENT->SERVER",
                    packet_type="REQ",
                    seq=seq,
                    raw_header=raw_header,
                    raw_body=raw_body,
                    src_endpoint=src_endpoint,
                    dst_endpoint=dst_endpoint,
                    action=canonical_action,
                    status_code=200,
                    status="OK",
                    latency_ms=0.0,
                    client_ip=peer_ip,
                    device=session["device_name"],
                    payload_summary=f"Yêu cầu xử lý {canonical_action}",
                    raw_payload=req_obj,
                    role=session.get("role", "client"),
                )
                summary = _summarize_action_trace(canonical_action, payload, status_code, raw_result)
                _record_packet_trace(
                    direction="SERVER->CLIENT",
                    packet_type="RES",
                    seq=seq,
                    raw_header=res_hdr,
                    raw_body=res_body,
                    src_endpoint=dst_endpoint,
                    dst_endpoint=src_endpoint,
                    action=canonical_action,
                    status_code=status_code,
                    status="ERROR" if status_code >= 400 else "OK",
                    latency_ms=elapsed_ms,
                    client_ip=peer_ip,
                    device=session["device_name"],
                    payload_summary=summary,
                    raw_payload=wire_response,
                    role=session.get("role", "client"),
                )

    except (ConnectionError, OSError, PacketProtocolError) as exc:
        LOGGER.debug("TCP client disconnected %s: %s", src_endpoint, exc)
    finally:
        removed = SESSION_BROKER.unregister(client_sock)
        try:
            client_sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            client_sock.close()
        except OSError:
            pass
        if removed is not None and removed.get("role", "client") not in ("server", "admin"):
            SESSION_BROKER.broadcast_push(
                "clients_changed",
                {
                    "action": "client_disconnected",
                    "client_id": removed["client_id"],
                    "device_name": removed["device_name"],
                    "ip_address": removed["ip_address"],
                    "online_admins": SESSION_BROKER.get_online_admin_count(),
                    "connected_clients": SESSION_BROKER.get_connected_clients(),
                    "timestamp": _utc_timestamp(),
                },
            )
        elif removed is not None and removed.get("role") == "admin":
            SESSION_BROKER.broadcast_push(
                "admin_state_changed",
                {
                    "action": "admin_disconnected",
                    "client_id": removed["client_id"],
                    "device_name": removed["device_name"],
                    "online_admins": SESSION_BROKER.get_online_admin_count(),
                    "timestamp": _utc_timestamp(),
                },
            )


# ---------------------------------------------------------------------------
# Dynamic LAN IP & Wi-Fi SSID Detection + UDP :9001 Discovery Listener
# ---------------------------------------------------------------------------

_NET_CACHE_LOCK = threading.Lock()
_NET_CACHE: dict[str, Any] = {"lan_ip": "127.0.0.1", "wifi_ssid": "", "ts": 0.0}
_NET_CACHE_TTL_SECONDS = 3.0


def _detect_lan_ip() -> str:
    """Detect current active LAN/Wi-Fi IPv4 address dynamically."""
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


def _detect_wifi_ssid() -> str:
    """Detect current connected Wi-Fi SSID on Windows (best-effort, fast)."""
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


def _read_pairing_pin() -> str:
    try:
        services = _load_core_services()
        fn = getattr(services, "get_status", None)
        if callable(fn):
            st = fn()
            if isinstance(st, dict) and st.get("pairing_pin"):
                return str(st["pairing_pin"])
    except Exception:
        pass
    return "4829"


def _udp_discovery_loop(
    host: str,
    udp_port: int,
    stop_event: threading.Event,
    bound_event: threading.Event | None = None,
) -> None:
    """Respond to UDP `FEFO_DISCOVER` broadcasts with LAN IP and TCP port."""
    global _ACTIVE_UDP_PORT
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_sock:
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        udp_sock.bind((host, udp_port))
        udp_sock.settimeout(0.5)
        _ACTIVE_UDP_PORT = int(udp_sock.getsockname()[1])
        if bound_event is not None:
            bound_event.set()
        LOGGER.info("UDP LAN Discovery listener active on %s:%s", host, _ACTIVE_UDP_PORT)

        while not stop_event.is_set():
            try:
                raw_msg, addr = udp_sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break

            if raw_msg.strip() != UDP_DISCOVERY_REQUEST:
                continue

            net_info = _get_network_info()
            reply = {
                "app": "FEFO",
                "lan_ip": net_info["lan_ip"],
                "tcp_port": _ACTIVE_TCP_PORT,
                "udp_port": _ACTIVE_UDP_PORT,
                "wifi_ssid": net_info["wifi_ssid"],
                "pairing_pin": _read_pairing_pin(),
            }
            encoded = json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            try:
                udp_sock.sendto(encoded, addr)
            except OSError:
                pass


def _network_watcher_loop(stop_event: threading.Event) -> None:
    """Watch active LAN IP / Wi-Fi SSID changes and push `network_changed`."""
    last = _get_network_info(force_refresh=True)
    while not stop_event.wait(4.0):
        try:
            current = _get_network_info(force_refresh=True)
            if current["lan_ip"] != last["lan_ip"] or current["wifi_ssid"] != last["wifi_ssid"]:
                last = current
                SESSION_BROKER.broadcast_push(
                    "network_changed",
                    {
                        "action": "network_changed",
                        "lan_ip": current["lan_ip"],
                        "wifi_ssid": current["wifi_ssid"],
                        "tcp_port": _ACTIVE_TCP_PORT,
                        "udp_port": _ACTIVE_UDP_PORT,
                        "timestamp": _utc_timestamp(),
                    },
                )
        except Exception:
            LOGGER.debug("Network watcher poll skipped", exc_info=True)


# ---------------------------------------------------------------------------
# Interactive Terminal Console Commands
# ---------------------------------------------------------------------------

def _execute_console_command(raw_line: str, stop_event: threading.Event) -> bool:
    """Execute one interactive `fefo-server>` command. Returns False to exit."""
    line = raw_line.strip()
    if not line:
        return True
    parts = line.split()
    cmd = parts[0].lower()
    args = parts[1:]

    if cmd in ("quit", "exit"):
        _console_print("Đang tắt TCP Socket Server...")
        stop_event.set()
        return False

    if cmd == "help":
        _console_print(
            "\n".join(
                [
                    "LỆNH QUẢN TRỊ SERVER CONSOLE (fefo-server>):",
                    "  help                      - Hiển thị danh sách lệnh",
                    "  status                    - Trạng thái TCP :9000, UDP :9001, IP LAN, CSDL",
                    "  clients                   - Bảng Client đang kết nối qua TCP Socket",
                    "  packets [N]               - Xem N gói tin TCP gần nhất (mặc định 15)",
                    "  hex <trace_id_or_index>   - Soi chi tiết 14B Header Hex + Payload JSON",
                    "  pause | resume            - Tạm dừng hoặc mở lại xử lý Client",
                    "  fault <MODE>              - Tiêm lỗi: NONE|TIMEOUT|NETWORK_DROP|DB_ERROR|CONFLICT_STALE_STOCK",
                    "  date <YYYY-MM-DD>         - Đổi ngày giả lập hệ thống & phát PUSH",
                    "  snapshot                  - Tạo bản sao lưu CSDL Online Backup",
                    "  reset                     - Khôi phục dữ liệu mẫu (Quick Reset) & phát PUSH",
                    "  kick <client_id>          - Ngắt kết nối một Client cụ thể",
                    "  quit                      - Dừng Server an toàn",
                ]
            )
        )
        return True

    if cmd == "status":
        _, st = _dispatch("GET_STATUS", {})
        rt = st.get("runtime_control", {})
        _console_print(
            "\n".join(
                [
                    f"  TCP Socket   : 0.0.0.0:{st.get('tcp_port')} (LAN: {st.get('lan_ip')}:{st.get('tcp_port')})",
                    f"  UDP Discovery: 0.0.0.0:{st.get('udp_port')}",
                    f"  Wi-Fi SSID   : {st.get('wifi_ssid') or '(LAN/Ethernet)'}",
                    f"  Wireshark    : {st.get('wireshark_filter')}",
                    f"  Database     : {st.get('database')} (ver={st.get('data_version')})",
                    f"  Sim Date     : {st.get('simulation_date')} | Pairing PIN: {st.get('pairing_pin')}",
                    f"  Runtime      : running={rt.get('server_running')} db_healthy={rt.get('db_healthy')} fault={rt.get('force_next_error')}",
                    f"  Clients      : {len(st.get('connected_clients', []))} thiết bị đang kết nối",
                ]
            )
        )
        return True

    if cmd == "clients":
        clients = SESSION_BROKER.get_connected_clients()
        if not clients:
            _console_print("  (Chưa có Client nào đang kết nối TCP Socket)")
            return True
        _console_print(f"  {'CLIENT_ID':<16} {'THIẾT BỊ':<24} {'NGUỒN IP:PORT':<22} {'KẾT NỐI LÚC'}")
        _console_print("  " + "-" * 80)
        for c in clients:
            _console_print(
                f"  {c['client_id']:<16} {str(c['device_name'])[:22]:<24} "
                f"{c['src_endpoint']:<22} {c['connected_at']}"
            )
        return True

    if cmd == "packets":
        limit = 15
        if args and args[0].isdigit():
            limit = max(1, min(150, int(args[0])))
        traces = _get_recent_traces(limit)
        if not traces:
            _console_print("  (Chưa ghi nhận gói tin TCP nào)")
            return True
        _console_print(f"  {'ID':<9} {'CHIỀU':<14} {'TYPE':<5} {'SEQ':<5} {'BYTES':<6} {'HÀNH ĐỘNG':<20} {'TRẠNG THÁI'}")
        _console_print("  " + "-" * 80)
        for t in traces:
            _console_print(
                f"  {t['id']:<9} {t['direction']:<14} {t['packet_type']:<5} "
                f"{t['seq']:<5} {t['byte_length']:<6} {t['action'][:18]:<20} "
                f"{t['status_code']} {t['status']} ({t['latency_ms']}ms)"
            )
        return True

    if cmd == "hex":
        if not args:
            _console_print("  Cách dùng: hex <trace_id_or_index>")
            return True
        trace = _find_trace_by_id_or_index(args[0])
        if trace is None:
            _console_print(f"  Không tìm thấy gói tin '{args[0]}'.")
            return True
        _console_print(
            "\n".join(
                [
                    f"  Trace ID    : {trace['id']} ({trace['timestamp']})",
                    f"  Direction   : {trace['direction']} [{trace['packet_type']}] seq={trace['seq']} total={trace['byte_length']}B",
                    f"  Endpoints   : {trace['src_endpoint']} -> {trace['dst_endpoint']} ({trace['device']})",
                    f"  Action      : {trace['action']} -> {trace['status_code']} {trace['status']} ({trace['latency_ms']}ms)",
                    f"  Header (14B): {trace['header_hex']}",
                    f"  Summary     : {trace['payload_summary']}",
                    f"  Payload JSON: {trace['raw_payload_preview']}",
                ]
            )
        )
        return True

    if cmd == "pause":
        _, res = _dispatch("RUNTIME_CONTROL", {"server_running": False})
        _console_print(f"  Đã TẠM DỪNG xử lý Client: {res.get('runtime_control')}")
        return True

    if cmd == "resume":
        _, res = _dispatch("RUNTIME_CONTROL", {"server_running": True})
        _console_print(f"  Đã BẬT LẠI xử lý Client: {res.get('runtime_control')}")
        return True

    if cmd == "fault":
        if not args:
            _console_print("  Cách dùng: fault <NONE|TIMEOUT|NETWORK_DROP|DB_ERROR|CONFLICT_STALE_STOCK>")
            return True
        try:
            _, res = _dispatch("RUNTIME_CONTROL", {"force_next_error": args[0].upper()})
            _console_print(f"  Đã cập nhật Fault Injection: {res.get('runtime_control')}")
        except ProtocolRequestError as exc:
            _console_print(f"  Lỗi: {exc}")
        return True

    if cmd == "date":
        if not args:
            _console_print("  Cách dùng: date <YYYY-MM-DD>")
            return True
        try:
            _, res = _dispatch("SET_SIMULATION_DATE", {"simulation_date": args[0]})
            _console_print(f"  Đã đổi ngày giả lập -> {res.get('simulation_date', args[0])}")
        except Exception as exc:
            _console_print(f"  Lỗi: {exc}")
        return True

    if cmd == "snapshot":
        try:
            _, res = _dispatch("CREATE_SNAPSHOT", {})
            _console_print(f"  Đã tạo Snapshot: {res}")
        except Exception as exc:
            _console_print(f"  Lỗi: {exc}")
        return True

    if cmd == "reset":
        try:
            _, res = _dispatch("QUICK_RESET", {"force_from_seed": True})
            _console_print(f"  Đã Quick Reset CSDL: {res}")
        except Exception as exc:
            _console_print(f"  Lỗi: {exc}")
        return True

    if cmd == "kick":
        if not args:
            _console_print("  Cách dùng: kick <client_id>")
            return True
        _, res = _dispatch("DISCONNECT_CLIENT", {"client_id": args[0]})
        _console_print(f"  Kick client_id={args[0]} -> disconnected={res.get('disconnected')}")
        return True

    _console_print(f"  Lệnh không hợp lệ '{cmd}'. Gõ 'help' để xem hướng dẫn.")
    return True


def _interactive_console_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            with _PRINT_LOCK:
                sys.stdout.write("fefo-server> ")
                sys.stdout.flush()
            line = sys.stdin.readline()
            if not line:
                # EOF on stdin (e.g. non-interactive subprocess pipe) -> wait without spinning.
                stop_event.wait()
                break
            if not _execute_console_command(line, stop_event):
                break
        except (EOFError, OSError):
            break
        except KeyboardInterrupt:
            stop_event.set()
            break


def serve_forever(
    host: str = HOST,
    port: int = TCP_PORT,
    *,
    udp_port: int = UDP_PORT,
    interactive: bool = False,
    stop_event: threading.Event | None = None,
    ready_callback: Callable[[int, int], None] | None = None,
) -> None:
    """Bind Pure TCP (:9000) & UDP Discovery (:9001) sockets and serve clients."""
    global _ACTIVE_TCP_PORT, _ACTIVE_UDP_PORT, _INTERACTIVE_MODE
    _INTERACTIVE_MODE = bool(interactive)
    shutdown_event = stop_event or threading.Event()
    udp_bound_event = threading.Event()

    # Ensure core services & SQLite WAL DB initialize cleanly on boot.
    _load_core_services()
    net_info = _get_network_info(force_refresh=True)
    lan_ip = net_info["lan_ip"]
    wifi_ssid = net_info["wifi_ssid"]

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_sock:
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind((host, int(port)))
        server_sock.listen(BACKLOG)
        server_sock.settimeout(0.5)
        _ACTIVE_TCP_PORT = int(server_sock.getsockname()[1])

        udp_thread = threading.Thread(
            target=_udp_discovery_loop,
            args=(host, int(udp_port), shutdown_event, udp_bound_event),
            name="fefo-udp-discovery",
            daemon=True,
        )
        udp_thread.start()
        udp_bound_event.wait(timeout=2.0)

        watcher = threading.Thread(
            target=_network_watcher_loop,
            args=(shutdown_event,),
            name="fefo-network-watcher",
            daemon=True,
        )
        watcher.start()

        if ready_callback is not None:
            ready_callback(_ACTIVE_TCP_PORT, _ACTIVE_UDP_PORT)

        LOGGER.info(
            "Pure FEFO TCP server listening on %s:%s (UDP discovery :%s)",
            host,
            _ACTIVE_TCP_PORT,
            _ACTIVE_UDP_PORT,
        )
        _console_print("=" * 76)
        _console_print("  MAISON FEFO — PURE PYTHON TCP SOCKET SERVER (ZERO HTTP)")
        _console_print(f"  - TCP Socket Listener  : {host}:{_ACTIVE_TCP_PORT} (LAN: {lan_ip}:{_ACTIVE_TCP_PORT})")
        _console_print(f"  - UDP LAN Discovery    : {host}:{_ACTIVE_UDP_PORT} (Broadcast: FEFO_DISCOVER)")
        if wifi_ssid:
            _console_print(f"  - Mang Wi-Fi hien tai  : {wifi_ssid}")
        _console_print(f"  - Binary Wire Protocol : 14B FEFO Header (!4sBBII) + JSON UTF-8")
        _console_print(f"  - Wireshark Filter     : tcp.port == {_ACTIVE_TCP_PORT}")
        if interactive:
            _console_print("  - Lenh tuong tac       : help, status, clients, packets, hex, pause, resume, fault, date, snapshot, reset, kick, quit")
        _console_print("=" * 76)

        if interactive:
            console_thread = threading.Thread(
                target=_interactive_console_loop,
                args=(shutdown_event,),
                name="fefo-interactive-console",
                daemon=True,
            )
            console_thread.start()

        try:
            while not shutdown_event.is_set():
                try:
                    client_sock, client_address = server_sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                worker = threading.Thread(
                    target=_handle_tcp_client,
                    args=(client_sock, client_address),
                    name=f"fefo-client-{client_address[0]}-{client_address[1]}",
                    daemon=True,
                )
                worker.start()
        except KeyboardInterrupt:
            _console_print("\nĐã dừng máy chủ TCP Socket.")
        finally:
            shutdown_event.set()
            SESSION_BROKER.close_all()


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(
        description="Pure Python TCP Socket Server (:9000) + UDP LAN Discovery (:9001)"
    )
    parser.add_argument("--host", default=HOST, help="Bind IP (mac dinh 0.0.0.0)")
    parser.add_argument("--port", type=int, default=TCP_PORT, help="TCP port (mac dinh 9000)")
    parser.add_argument("--udp-port", type=int, default=UDP_PORT, help="UDP discovery port (mac dinh 9001)")
    parser.add_argument(
        "--no-interactive",
        action="store_true",
        help="Tat giao dien nhap lenh tuong tac fefo-server>",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    serve_forever(
        host=args.host,
        port=args.port,
        udp_port=args.udp_port,
        interactive=not args.no_interactive,
    )


if __name__ == "__main__":
    main()
