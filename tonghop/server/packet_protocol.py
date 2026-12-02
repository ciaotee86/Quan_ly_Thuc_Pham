"""
server/packet_protocol.py
============================================================================
Binary Packet Framing (14-byte FEFO Header + JSON UTF-8 Payload) & Pure TCP/UDP
Client Transport Helpers (100% Python Standard Library).

Frame Wire Format (Network Byte Order `!4sBBII` — 14 bytes):
  - magic   (4B): b"FEFO" (0x46 0x45 0x46 0x4F)
  - version (1B): 1
  - type    (1B): 1=REQ, 2=RES, 3=PUSH, 4=PING, 5=PONG
  - seq     (4B): uint32 sequence number matching REQ->RES / PING->PONG
  - length  (4B): uint32 byte length of UTF-8 JSON body (max 4 MiB)
============================================================================
"""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
import uuid
from enum import IntEnum
from typing import Any, Callable

MAGIC = b"FEFO"
PROTOCOL_VERSION = 1
HEADER_FORMAT = "!4sBBII"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 14 bytes
MAX_BODY_BYTES = 4 * 1024 * 1024

DEFAULT_TCP_PORT = 9000
DEFAULT_UDP_PORT = 9001
UDP_DISCOVERY_REQUEST = b"FEFO_DISCOVER"


class PacketType(IntEnum):
    REQ = 1
    RES = 2
    PUSH = 3
    PING = 4
    PONG = 5


PACKET_TYPE_NAMES: dict[int, str] = {
    PacketType.REQ: "REQ",
    PacketType.RES: "RES",
    PacketType.PUSH: "PUSH",
    PacketType.PING: "PING",
    PacketType.PONG: "PONG",
}


class PacketProtocolError(ValueError):
    """Raised when an incoming FEFO binary frame violates wire format rules."""


def packet_type_name(pkt_type: int) -> str:
    return PACKET_TYPE_NAMES.get(int(pkt_type), f"UNKNOWN({pkt_type})")


def format_header_hex(raw_header_bytes: bytes) -> str:
    """Format raw 14-byte header as uppercase hex byte pairs (e.g. '46 45 46 4F ...')."""
    return " ".join(f"{b:02X}" for b in raw_header_bytes)


def recv_exact(sock: socket.socket, n: int) -> bytes:
    """Read exactly `n` bytes from a blocking TCP socket, handling partial recv() chunks."""
    if n < 0:
        raise ValueError(f"recv_exact length must be non-negative, got {n}")
    if n == 0:
        return b""
    chunks = bytearray()
    while len(chunks) < n:
        chunk = sock.recv(n - len(chunks))
        if not chunk:
            raise ConnectionError(
                f"TCP connection closed by peer (received {len(chunks)}/{n} bytes)."
            )
        chunks.extend(chunk)
    return bytes(chunks)


def encode_frame(
    pkt_type: int,
    seq: int,
    payload_dict: dict[str, Any] | None = None,
) -> bytes:
    """Serialize a FEFO 14-byte header + UTF-8 JSON body frame."""
    ptype = int(pkt_type)
    if ptype not in PACKET_TYPE_NAMES:
        raise PacketProtocolError(f"Unsupported PacketType: {pkt_type}")

    if payload_dict is None:
        body_bytes = b""
    else:
        if not isinstance(payload_dict, dict):
            raise PacketProtocolError("Frame payload must be a dict or None.")
        body_bytes = json.dumps(
            payload_dict,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")

    body_len = len(body_bytes)
    if body_len > MAX_BODY_BYTES:
        raise PacketProtocolError(
            f"Frame body ({body_len} bytes) exceeds MAX_BODY_BYTES ({MAX_BODY_BYTES})."
        )

    header = struct.pack(
        HEADER_FORMAT,
        MAGIC,
        PROTOCOL_VERSION,
        ptype,
        int(seq) & 0xFFFFFFFF,
        body_len,
    )
    return header + body_bytes


def recv_frame(sock: socket.socket) -> tuple[int, int, dict[str, Any], bytes, bytes]:
    """Read and decode one complete FEFO frame from `sock`.

    Returns:
        (pkt_type, seq, payload_dict, raw_header_bytes, raw_body_bytes)
    """
    raw_header = recv_exact(sock, HEADER_SIZE)
    magic, version, pkt_type, seq, length = struct.unpack(HEADER_FORMAT, raw_header)

    if magic != MAGIC:
        raise PacketProtocolError(f"Invalid FEFO magic header: {magic!r}")
    if version != PROTOCOL_VERSION:
        raise PacketProtocolError(f"Unsupported FEFO protocol version: {version}")
    if pkt_type not in PACKET_TYPE_NAMES:
        raise PacketProtocolError(f"Unknown FEFO packet type: {pkt_type}")
    if length > MAX_BODY_BYTES:
        raise PacketProtocolError(
            f"Frame length {length} exceeds MAX_BODY_BYTES ({MAX_BODY_BYTES})."
        )

    raw_body = recv_exact(sock, length) if length > 0 else b""
    if length == 0:
        payload_dict: dict[str, Any] = {}
    else:
        try:
            decoded = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PacketProtocolError(f"Invalid UTF-8 JSON frame body: {exc}") from exc
        if not isinstance(decoded, dict):
            raise PacketProtocolError("Frame JSON body must decode to a JSON object.")
        payload_dict = decoded

    return pkt_type, seq, payload_dict, raw_header, raw_body


def _build_request_envelope(
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    query: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "action": str(action).strip(),
        "payload": dict(payload) if payload is not None else {},
    }
    if query:
        envelope["query"] = dict(query)
    if headers:
        envelope["headers"] = dict(headers)
    return envelope


class TcpJsonClient:
    """Persistent pure-TCP client speaking FEFO 14-byte binary frames.

    Runs a background reader thread that demultiplexes `RES`/`PONG` replies by
    `seq` via `threading.Event` and forwards asynchronous `PUSH` frames to an
    optional callback.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_TCP_PORT,
        *,
        client_id: str = "",
        device_name: str = "Python TCP Client",
        role: str = "client",
        timeout: float = 10.0,
        on_push: Callable[[dict[str, Any]], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.client_id = client_id.strip() or f"tcp-{uuid.uuid4().hex[:8]}"
        self.device_name = device_name
        self.role = role
        self.timeout = float(timeout)
        self._on_push = on_push
        self._on_disconnect = on_disconnect

        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._pending: dict[int, dict[str, Any]] = {}
        self._seq = 0
        self._closing = False
        self._reader_thread: threading.Thread | None = None
        self.last_trace: dict[str, Any] = {}
        self.server_hello: dict[str, Any] = {}

    @property
    def is_connected(self) -> bool:
        with self._state_lock:
            return self._sock is not None and not self._closing

    def set_push_callback(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        self._on_push = callback

    def connect(self, send_hello: bool = True) -> dict[str, Any] | None:
        """Open a persistent TCP socket connection and start the background reader."""
        self.close()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.host, self.port))
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            # Persistent reader blocks indefinitely waiting for incoming frames.
            sock.settimeout(None)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

        with self._state_lock:
            self._sock = sock
            self._closing = False
            self._pending = {}

        reader = threading.Thread(
            target=self._reader_loop,
            args=(sock,),
            name=f"fefo-tcp-reader-{self.client_id}",
            daemon=True,
        )
        self._reader_thread = reader
        reader.start()

        if send_hello:
            try:
                hello_res = self.request(
                    "HELLO",
                    {
                        "client_id": self.client_id,
                        "device_name": self.device_name,
                        "role": self.role,
                    },
                )
            except Exception:
                self.close()
                raise
            self.server_hello = hello_res
            return hello_res
        return None

    def close(self) -> None:
        """Close the TCP socket and wake all pending request waiters."""
        with self._state_lock:
            self._closing = True
            sock = self._sock
            self._sock = None
            reader = self._reader_thread
            self._reader_thread = None

        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

        self._fail_all_pending(ConnectionError("TCP client connection closed."))

        if reader is not None and reader.is_alive() and threading.current_thread() is not reader:
            reader.join(timeout=1.0)

    def _fail_all_pending(self, exc: Exception) -> None:
        with self._state_lock:
            waiters = list(self._pending.values())
            self._pending.clear()
        for entry in waiters:
            entry["error"] = exc
            entry["event"].set()

    def _next_seq(self) -> int:
        with self._state_lock:
            self._seq = (self._seq % 0xFFFFFFFF) + 1
            return self._seq

    def _send_raw(self, sock: socket.socket, frame_bytes: bytes) -> None:
        with self._send_lock:
            sock.sendall(frame_bytes)

    def _reader_loop(self, sock: socket.socket) -> None:
        disconnect_reason = "Connection closed by server."
        try:
            while True:
                pkt_type, seq, payload, raw_header, raw_body = recv_frame(sock)
                if pkt_type in (PacketType.RES, PacketType.PONG):
                    with self._state_lock:
                        waiter = self._pending.pop(seq, None)
                    if waiter is not None:
                        waiter["payload"] = payload
                        waiter["res_header"] = raw_header
                        waiter["res_body"] = raw_body
                        waiter["pkt_type"] = pkt_type
                        waiter["event"].set()
                elif pkt_type == PacketType.PUSH:
                    cb = self._on_push
                    if cb is not None:
                        try:
                            cb(payload)
                        except Exception:
                            pass
                elif pkt_type == PacketType.PING:
                    try:
                        pong = encode_frame(PacketType.PONG, seq, {"ts": time.time()})
                        self._send_raw(sock, pong)
                    except OSError:
                        break
        except (ConnectionError, OSError, PacketProtocolError) as exc:
            disconnect_reason = str(exc)
        finally:
            was_closing = False
            with self._state_lock:
                was_closing = self._closing
                if self._sock is sock:
                    self._sock = None
            try:
                sock.close()
            except OSError:
                pass
            self._fail_all_pending(ConnectionError(disconnect_reason))
            if not was_closing and self._on_disconnect is not None:
                try:
                    self._on_disconnect(disconnect_reason)
                except Exception:
                    pass

    def _exchange_frame(
        self,
        pkt_type: int,
        payload_dict: dict[str, Any] | None,
        timeout: float | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        wait_timeout = self.timeout if timeout is None else float(timeout)
        with self._state_lock:
            sock = self._sock
            if sock is None or self._closing:
                raise ConnectionError("Not connected to TCP server.")
            self._seq = (self._seq % 0xFFFFFFFF) + 1
            seq = self._seq
            event = threading.Event()
            waiter: dict[str, Any] = {"event": event, "payload": None, "error": None}
            self._pending[seq] = waiter

        frame = encode_frame(pkt_type, seq, payload_dict)
        req_header = frame[:HEADER_SIZE]
        started = time.perf_counter()
        try:
            self._send_raw(sock, frame)
        except Exception as exc:
            with self._state_lock:
                self._pending.pop(seq, None)
            raise ConnectionError(f"Failed sending FEFO frame: {exc}") from exc

        if not event.wait(wait_timeout):
            with self._state_lock:
                self._pending.pop(seq, None)
            raise TimeoutError(
                f"Timed out after {wait_timeout:.1f}s waiting for seq={seq} reply."
            )

        rtt_ms = (time.perf_counter() - started) * 1000.0
        if waiter["error"] is not None:
            raise waiter["error"]

        res_payload: dict[str, Any] = waiter["payload"]
        res_header: bytes = waiter["res_header"]
        res_body: bytes = waiter["res_body"]
        meta = {
            "seq": seq,
            "req_bytes": len(frame),
            "res_bytes": len(res_header) + len(res_body),
            "req_header_hex": format_header_hex(req_header),
            "res_header_hex": format_header_hex(res_header),
            "rtt_ms": round(rtt_ms, 2),
        }
        self.last_trace = meta
        return res_payload, meta

    _AI_ACTIONS = frozenset(
        {
            "AI_SCAN",
            "AI_SUGGEST_RECIPES",
            "POST /api/ai/scan",
            "POST /api/ai/suggest-recipes",
        }
    )

    def request_with_meta(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        query: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Send a REQ frame and return `(response_payload, frame_trace_meta)`."""
        effective_timeout = timeout
        if effective_timeout is None:
            normalized_action = str(action).strip()
            if normalized_action in self._AI_ACTIONS or normalized_action.upper() in (
                "AI_SCAN",
                "AI_SUGGEST_RECIPES",
            ):
                effective_timeout = max(self.timeout, 30.0)
        envelope = _build_request_envelope(action, payload, query=query, headers=headers)
        return self._exchange_frame(PacketType.REQ, envelope, timeout=effective_timeout)

    def request(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        query: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send a REQ frame and return the decoded JSON RES payload."""
        res_payload, _ = self.request_with_meta(
            action,
            payload,
            query=query,
            headers=headers,
            timeout=timeout,
        )
        return res_payload

    def ping(self, timeout: float | None = None) -> dict[str, Any]:
        """Send a binary PING frame and wait for the matching PONG frame."""
        res_payload, meta = self._exchange_frame(
            PacketType.PING,
            {"ts": time.time()},
            timeout=timeout,
        )
        return {"payload": res_payload, **meta}

    def __enter__(self) -> "TcpJsonClient":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def send_one_shot_with_meta(
    host: str,
    port: int,
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    query: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Open a single TCP connection, send one REQ frame, receive RES, and close."""
    envelope = _build_request_envelope(action, payload, query=query, headers=headers)
    seq = 1
    frame = encode_frame(PacketType.REQ, seq, envelope)
    started = time.perf_counter()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(float(timeout))
        sock.connect((host, int(port)))
        sock.sendall(frame)
        while True:
            pkt_type, res_seq, res_payload, res_header, res_body = recv_frame(sock)
            if pkt_type == PacketType.PUSH:
                continue
            if pkt_type == PacketType.RES and res_seq == seq:
                rtt_ms = (time.perf_counter() - started) * 1000.0
                meta = {
                    "seq": seq,
                    "req_bytes": len(frame),
                    "res_bytes": len(res_header) + len(res_body),
                    "req_header_hex": format_header_hex(frame[:HEADER_SIZE]),
                    "res_header_hex": format_header_hex(res_header),
                    "rtt_ms": round(rtt_ms, 2),
                }
                return res_payload, meta
            raise PacketProtocolError(
                f"Unexpected frame type={pkt_type} seq={res_seq} in one-shot request."
            )


def send_one_shot(
    host: str,
    port: int,
    action: str,
    payload: dict[str, Any] | None = None,
    *,
    query: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send a single one-shot FEFO REQ frame and return the RES payload dict."""
    res_payload, _ = send_one_shot_with_meta(
        host,
        port,
        action,
        payload,
        query=query,
        headers=headers,
        timeout=timeout,
    )
    return res_payload


def discover_lan_servers(
    udp_port: int = DEFAULT_UDP_PORT,
    timeout: float = 1.5,
) -> list[dict[str, Any]]:
    """Broadcast UDP `FEFO_DISCOVER` on LAN and collect FEFO TCP server announcements."""
    servers: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int]] = set()
    started = time.perf_counter()
    deadline = started + max(0.2, float(timeout))

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_sock:
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp_sock.settimeout(0.25)

        for target_host in ("255.255.255.255", "127.0.0.1"):
            try:
                udp_sock.sendto(UDP_DISCOVERY_REQUEST, (target_host, int(udp_port)))
            except OSError:
                continue

        while time.perf_counter() < deadline:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            udp_sock.settimeout(min(0.25, remaining))
            try:
                raw_data, addr = udp_sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                info = json.loads(raw_data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(info, dict) or info.get("app") != "FEFO":
                continue

            lan_ip = str(info.get("lan_ip") or addr[0])
            tcp_port = int(info.get("tcp_port") or DEFAULT_TCP_PORT)
            key = (lan_ip, tcp_port)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            info["source_ip"] = addr[0]
            info["source_port"] = addr[1]
            info["rtt_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
            servers.append(info)

    return servers
