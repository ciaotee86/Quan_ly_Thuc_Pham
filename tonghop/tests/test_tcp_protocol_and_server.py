"""
tests/test_tcp_protocol_and_server.py
============================================================================
Unit, Wire-Framing, Concurrency/Streaming, and Live TCP/UDP Integration Tests
for `server.packet_protocol` and `server.tcp_socket_server` (:9000 TCP / :9001 UDP).

All live server tests bind ephemeral ports (`port=0`, `udp_port=0`) on `127.0.0.1`
and redirect SQLite storage to an isolated temporary database so
`database/food_management.db` is never touched.
============================================================================
"""

from __future__ import annotations

import importlib.util
import json
import queue
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.packet_protocol import (
    HEADER_FORMAT,
    HEADER_SIZE,
    MAGIC,
    PROTOCOL_VERSION,
    PacketProtocolError,
    PacketType,
    TcpJsonClient,
    UDP_DISCOVERY_REQUEST,
    encode_frame,
    format_header_hex,
    recv_frame,
)

DATABASE_DIR = PROJECT_ROOT / "database"
SCHEMA_SQL_PATH = DATABASE_DIR / "schema.sql"
SEED_SQL_PATH = DATABASE_DIR / "seed_data.sql"
REPO_SEED_DB_PATH = DATABASE_DIR / "food_management.db"


class TestFefoBinaryFrameWireFormat(unittest.TestCase):
    """Exact 14-byte FEFO binary header & stream framing unit tests."""

    def test_encode_frame_exact_14_byte_header_and_hex(self) -> None:
        payload = {"action": "PING", "n": 1}
        seq = 0x01020304  # 16909060

        frame = encode_frame(PacketType.REQ, seq, payload)
        expected_body = b'{"action":"PING","n":1}'
        expected_header = (
            b"FEFO"
            + bytes([1, 1])
            + bytes([0x01, 0x02, 0x03, 0x04])
            + bytes([0x00, 0x00, 0x00, len(expected_body)])
        )

        self.assertEqual(HEADER_SIZE, 14)
        self.assertEqual(len(frame), 14 + len(expected_body))
        self.assertEqual(frame[:14], expected_header)
        self.assertEqual(frame[14:], expected_body)
        self.assertEqual(
            format_header_hex(frame[:14]),
            "46 45 46 4F 01 01 01 02 03 04 00 00 00 17",
        )

        # Verify unpack matches hardcoded fields
        magic, ver, ptype, decoded_seq, body_len = struct.unpack(HEADER_FORMAT, frame[:14])
        self.assertEqual(magic, b"FEFO")
        self.assertEqual(ver, 1)
        self.assertEqual(ptype, 1)
        self.assertEqual(decoded_seq, 0x01020304)
        self.assertEqual(body_len, 23)

    def test_recv_frame_rejects_invalid_magic_version_type_and_bad_json(self) -> None:
        bad_headers = [
            struct.pack(HEADER_FORMAT, b"HTTP", 1, 1, 1, 0),  # wrong magic
            struct.pack(HEADER_FORMAT, MAGIC, 2, 1, 1, 0),    # wrong version
            struct.pack(HEADER_FORMAT, MAGIC, 1, 99, 1, 0),   # unknown type
        ]
        for hdr in bad_headers:
            c_sock, s_sock = socket.socketpair()
            try:
                c_sock.sendall(hdr)
                with self.assertRaises(PacketProtocolError):
                    recv_frame(s_sock)
            finally:
                c_sock.close()
                s_sock.close()

        # Non-object JSON body must be rejected
        c_sock, s_sock = socket.socketpair()
        try:
            arr_body = b"[1,2,3]"
            hdr = struct.pack(HEADER_FORMAT, MAGIC, PROTOCOL_VERSION, PacketType.REQ, 5, len(arr_body))
            c_sock.sendall(hdr + arr_body)
            with self.assertRaises(PacketProtocolError):
                recv_frame(s_sock)
        finally:
            c_sock.close()
            s_sock.close()

    def test_tcp_fragmentation_reassembles_1_byte_and_3_byte_chunks(self) -> None:
        payload = {
            "action": "ADD_FOOD",
            "payload": {"food_name": "Cá hồi Na Uy", "quantity": 2.5, "notes": "Fragmentation QA"},
        }
        seq = 77
        frame = encode_frame(PacketType.REQ, seq, payload)

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = int(listener.getsockname()[1])

        sender = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        receiver, _ = listener.accept()
        receiver.settimeout(5.0)

        def send_fragmented() -> None:
            # First split header in 1-byte chunks, then body in 3-byte chunks.
            for idx in range(HEADER_SIZE):
                sender.sendall(frame[idx : idx + 1])
                time.sleep(0.001)
            for idx in range(HEADER_SIZE, len(frame), 3):
                sender.sendall(frame[idx : idx + 3])
                time.sleep(0.001)

        t = threading.Thread(target=send_fragmented, daemon=True)
        try:
            t.start()
            pkt_type, recv_seq, decoded, raw_hdr, raw_body = recv_frame(receiver)
            t.join(timeout=5.0)
        finally:
            sender.close()
            receiver.close()
            listener.close()

        self.assertEqual(pkt_type, PacketType.REQ)
        self.assertEqual(recv_seq, 77)
        self.assertEqual(decoded, payload)
        self.assertEqual(raw_hdr, frame[:14])
        self.assertEqual(raw_body, frame[14:])

    def test_tcp_coalescing_decodes_two_frames_from_single_sendall(self) -> None:
        p1 = {"action": "GET_STATUS", "payload": {}}
        p2 = {"action": "USE_FOOD", "payload": {"item_id": 1, "quantity": 0.25}}
        frame1 = encode_frame(PacketType.REQ, 101, p1)
        frame2 = encode_frame(PacketType.REQ, 102, p2)

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = int(listener.getsockname()[1])

        sender = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        receiver, _ = listener.accept()
        receiver.settimeout(5.0)

        try:
            sender.sendall(frame1 + frame2)
            t1, s1, d1, h1, _ = recv_frame(receiver)
            t2, s2, d2, h2, _ = recv_frame(receiver)
        finally:
            sender.close()
            receiver.close()
            listener.close()

        self.assertEqual((t1, s1, d1), (PacketType.REQ, 101, p1))
        self.assertEqual((t2, s2, d2), (PacketType.REQ, 102, p2))
        self.assertTrue(h1.startswith(b"FEFO\x01\x01"))
        self.assertTrue(h2.startswith(b"FEFO\x01\x01"))


class TestLiveTcpAndUdpServerIntegration(unittest.TestCase):
    """Live `tcp_socket_server.serve_forever` integration tests on ephemeral TCP/UDP ports."""

    def setUp(self) -> None:
        self._repo_db_stat_before = (
            REPO_SEED_DB_PATH.stat().st_mtime_ns if REPO_SEED_DB_PATH.exists() else None
        )
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        shutil.copy2(SCHEMA_SQL_PATH, self.temp_path / "schema.sql")
        shutil.copy2(SEED_SQL_PATH, self.temp_path / "seed_data.sql")
        self.temp_db_path = self.temp_path / "live_test_food_management.db"

        import server.database as database_mod
        from server import tcp_socket_server

        self.db_manager = database_mod.db
        self.db_manager.configure(db_path=str(self.temp_db_path))

        # Reset in-memory server telemetry/runtime state cleanly for this isolated server run.
        tcp_socket_server._update_runtime_state(
            {"server_running": True, "db_healthy": True, "force_next_error": "NONE"}
        )
        with tcp_socket_server._TRACE_LOCK:
            tcp_socket_server._SERVER_TRACES.clear()

        self.stop_event = threading.Event()
        self.ready_event = threading.Event()
        self.bound_ports: dict[str, int] = {}

        def on_ready(tcp_p: int, udp_p: int) -> None:
            self.bound_ports["tcp"] = tcp_p
            self.bound_ports["udp"] = udp_p
            self.ready_event.set()

        self.server_thread = threading.Thread(
            target=tcp_socket_server.serve_forever,
            kwargs={
                "host": "127.0.0.1",
                "port": 0,
                "udp_port": 0,
                "interactive": False,
                "stop_event": self.stop_event,
                "ready_callback": on_ready,
            },
            daemon=True,
        )
        self.server_thread.start()
        self.assertTrue(
            self.ready_event.wait(timeout=5.0),
            "Timed out waiting for live tcp_socket_server to bind ephemeral ports",
        )
        self.tcp_port = self.bound_ports["tcp"]
        self.udp_port = self.bound_ports["udp"]

    def tearDown(self) -> None:
        from server import tcp_socket_server

        self.stop_event.set()
        self.server_thread.join(timeout=5.0)
        tcp_socket_server._update_runtime_state(
            {"server_running": True, "db_healthy": True, "force_next_error": "NONE"}
        )
        with tcp_socket_server._TRACE_LOCK:
            tcp_socket_server._SERVER_TRACES.clear()

        if self._repo_db_stat_before is not None and REPO_SEED_DB_PATH.exists():
            self.assertEqual(
                REPO_SEED_DB_PATH.stat().st_mtime_ns,
                self._repo_db_stat_before,
                "Repository database/food_management.db must remain untouched by tests",
            )
        self.db_manager.close()
        self.temp_dir.cleanup()

    def test_ping_pong_hello_crud_push_broadcast_and_trace_hex(self) -> None:
        push_queue: queue.Queue[dict[str, Any]] = queue.Queue()

        client_a = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="qa-client-a",
            device_name="QA Client A",
            role="client",
            timeout=5.0,
        )
        client_b = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="qa-client-b",
            device_name="QA Client B",
            role="client",
            timeout=5.0,
            on_push=push_queue.put,
        )

        try:
            hello_b = client_b.connect(send_hello=True)
            self.assertIsNotNone(hello_b)
            self.assertTrue(hello_b["ok"])
            self.assertEqual(hello_b["client_id"], "qa-client-b")
            self.assertEqual(hello_b["tcp_port"], self.tcp_port)
            self.assertEqual(hello_b["udp_port"], self.udp_port)

            hello_a = client_a.connect(send_hello=True)
            self.assertIsNotNone(hello_a)
            self.assertTrue(hello_a["ok"])
            self.assertEqual(hello_a["client_id"], "qa-client-a")

            # 1. PING -> PONG binary keep-alive check
            pong = client_a.ping()
            self.assertTrue(pong["payload"]["ok"])
            self.assertTrue(pong["payload"]["pong"])
            self.assertTrue(pong["req_header_hex"].startswith("46 45 46 4F 01 04 "))
            self.assertTrue(pong["res_header_hex"].startswith("46 45 46 4F 01 05 "))
            self.assertEqual(
                pong["res_header_hex"].split()[6:10],
                pong["req_header_hex"].split()[6:10],
            )

            # Drain any initial clients_changed push events before mutation assertions
            while not push_queue.empty():
                push_queue.get_nowait()

            # 2. ADD_FOOD -> RES seq match + PUSH inventory_updated to client_b
            add_res, add_meta = client_a.request_with_meta(
                "ADD_FOOD",
                {
                    "food_name": "Sườn non heo",
                    "category_id": 1,
                    "location_id": 3,
                    "unit_id": 1,
                    "quantity": 3.0,
                    "expiration_date": "2026-12-05",
                    "min_threshold": 0.5,
                    "notes": "Live TCP test",
                },
            )
            self.assertTrue(add_res["ok"])
            self.assertEqual(add_res["status_code"], 201)
            new_item_id = add_res["item_id"]
            self.assertEqual(new_item_id, 26)
            self.assertEqual(
                add_meta["res_header_hex"].split()[6:10],
                add_meta["req_header_hex"].split()[6:10],
            )

            push_added = self._wait_for_push_event(push_queue, "inventory_updated", "food_added")
            self.assertEqual(push_added["data"]["data"]["item_id"], 26)

            # 3. USE_FOOD -> RES seq match + PUSH inventory_updated to client_b
            use_res, use_meta = client_a.request_with_meta(
                "USE_FOOD",
                {
                    "item_id": 26,
                    "quantity": 1.25,
                    "reason": "Nấu canh sườn",
                    "actor_device": "QA Client A",
                },
            )
            self.assertTrue(use_res["ok"])
            self.assertEqual(use_res["status_code"], 200)
            self.assertEqual(use_res["remaining_quantity"], 1.75)
            self.assertEqual(
                use_meta["res_header_hex"].split()[6:10],
                use_meta["req_header_hex"].split()[6:10],
            )

            push_used = self._wait_for_push_event(push_queue, "inventory_updated", "food_used")
            self.assertEqual(push_used["data"]["data"]["remaining_quantity"], 1.75)

            # 4. GET_STATUS -> recent_traces includes FEFO 14-byte header hex ('46 45 46 4F ...')
            st_res = client_a.request("GET_STATUS")
            self.assertTrue(st_res["ok"])
            self.assertEqual(st_res["status_code"], 200)
            self.assertEqual(st_res["tcp_port"], self.tcp_port)
            self.assertEqual(st_res["udp_port"], self.udp_port)
            traces = st_res["recent_traces"]
            self.assertGreater(len(traces), 0)
            for tr in traces[:10]:
                self.assertTrue(
                    tr["header_hex"].startswith("46 45 46 4F "),
                    f"Trace header_hex must start with '46 45 46 4F ': {tr}",
                )
        finally:
            client_a.close()
            client_b.close()

    def test_udp_discovery_returns_bound_tcp_port_and_fefo_app(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_sock:
            udp_sock.settimeout(3.0)
            udp_sock.sendto(UDP_DISCOVERY_REQUEST, ("127.0.0.1", self.udp_port))
            raw_data, _ = udp_sock.recvfrom(4096)

        info = json.loads(raw_data.decode("utf-8"))
        self.assertEqual(info["app"], "FEFO")
        self.assertEqual(info["tcp_port"], self.tcp_port)
        self.assertEqual(info["udp_port"], self.udp_port)
        self.assertTrue(bool(info["lan_ip"]))

    def test_runtime_control_pause_returns_503_and_resume_restores_200(self) -> None:
        server_ctrl = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="qa-server-ui",
            device_name="Server Control UI",
            role="server",
            timeout=5.0,
        )
        lan_client = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="qa-lan-client",
            device_name="QA LAN Client",
            role="client",
            timeout=5.0,
        )

        try:
            server_ctrl.connect(send_hello=True)
            lan_client.connect(send_hello=True)

            # Pause server processing via RUNTIME_CONTROL
            pause_res = server_ctrl.request("RUNTIME_CONTROL", {"server_running": False})
            self.assertTrue(pause_res["ok"])
            self.assertFalse(pause_res["runtime_control"]["server_running"])

            # Client role requests must be rejected with 503 SERVER_STOPPED
            paused_fefo = lan_client.request("GET_FEFO")
            self.assertFalse(paused_fefo["ok"])
            self.assertEqual(paused_fefo["status_code"], 503)
            self.assertEqual(paused_fefo["code"], "SERVER_STOPPED")

            # Resume server processing
            resume_res = server_ctrl.request("RUNTIME_CONTROL", {"server_running": True})
            self.assertTrue(resume_res["ok"])
            self.assertTrue(resume_res["runtime_control"]["server_running"])

            # Client role requests succeed again with 200
            resumed_fefo = lan_client.request("GET_FEFO")
            self.assertTrue(resumed_fefo["ok"])
            self.assertEqual(resumed_fefo["status_code"], 200)
            self.assertEqual(resumed_fefo["count"], 25)
        finally:
            lan_client.close()
            server_ctrl.close()

    def test_admin_pin_overview_warn_push_and_client_write_restriction(self) -> None:
        client_pushes: queue.Queue[dict[str, Any]] = queue.Queue()

        admin_app = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="dsk-adm-qa",
            device_name="FEFO-Admin (QA)",
            role="admin",
            timeout=5.0,
        )
        lan_client = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="dsk-cli-qa",
            device_name="FEFO-Client (QA)",
            role="client",
            timeout=5.0,
            on_push=client_pushes.put,
        )

        try:
            admin_hello = admin_app.connect(send_hello=True)
            self.assertIsNotNone(admin_hello)
            self.assertTrue(admin_hello["ok"])

            cli_hello = lan_client.connect(send_hello=True)
            self.assertIsNotNone(cli_hello)
            self.assertTrue(cli_hello["ok"])
            self.assertFalse(cli_hello["restricted"])

            # 1. Verify Admin PIN
            bad_pin = admin_app.request("ADMIN_VERIFY_PIN", {"pin": "0000"})
            self.assertFalse(bad_pin["ok"])
            self.assertEqual(bad_pin["status_code"], 401)
            self.assertEqual(bad_pin["code"], "INVALID_ADMIN_PIN")

            good_pin = admin_app.request("ADMIN_VERIFY_PIN", {"pin": "4829"})
            self.assertTrue(good_pin["ok"])
            self.assertTrue(good_pin["authenticated"])

            # 2. Admin overview sees lan_client but excludes admin_app from user clients
            ov = admin_app.request("ADMIN_OVERVIEW")
            self.assertTrue(ov["ok"])
            self.assertGreaterEqual(ov["online_admins"], 1)
            cids = [c["client_id"] for c in ov["clients"]]
            self.assertIn("dsk-cli-qa", cids)
            self.assertNotIn("dsk-adm-qa", cids)

            # 3. Admin sends targeted PUSH warning -> client receives admin_notice PUSH
            warn_res = admin_app.request(
                "ADMIN_WARN",
                {
                    "title": "Nhắc kiểm kê",
                    "message": "Kiểm tra lại hạn sữa tươi",
                    "severity": "warning",
                    "target_client_id": "dsk-cli-qa",
                },
            )
            self.assertTrue(warn_res["ok"])
            self.assertEqual(warn_res["delivered"], 1)
            pushed_notice = self._wait_for_push_event(client_pushes, "admin_notice", "admin_notice")
            self.assertEqual(pushed_notice["data"]["message"], "Kiểm tra lại hạn sữa tươi")

            # 4. Admin restricts client write access -> client gets PUSH & 403 ADMIN_RESTRICTED on ADD_FOOD
            lock_res = admin_app.request(
                "ADMIN_RESTRICT_CLIENT",
                {"client_id": "dsk-cli-qa", "restricted": True, "reason": "Đang khóa kiểm kê"},
            )
            self.assertTrue(lock_res["ok"])
            self.assertTrue(lock_res["restricted"])
            self._wait_for_push_event(
                client_pushes, "client_restriction_changed", "client_restriction_changed"
            )

            blocked_add = lan_client.request(
                "ADD_FOOD",
                {
                    "food_name": "Bị khóa ghi",
                    "category_id": 1,
                    "location_id": 1,
                    "unit_id": 4,
                    "quantity": 1,
                    "expiration_date": "2026-12-10",
                },
            )
            self.assertFalse(blocked_add["ok"])
            self.assertEqual(blocked_add["status_code"], 403)
            self.assertEqual(blocked_add["code"], "ADMIN_RESTRICTED")

            # Read operations remain allowed, and Admin App itself can still write
            cli_read = lan_client.request("GET_FEFO")
            self.assertTrue(cli_read["ok"])
            adm_add = admin_app.request(
                "ADD_FOOD",
                {
                    "food_name": "Admin Thêm Được",
                    "category_id": 1,
                    "location_id": 1,
                    "unit_id": 4,
                    "quantity": 2,
                    "expiration_date": "2026-12-10",
                },
            )
            self.assertTrue(adm_add["ok"])

            # 5. Unlock client + clear notices
            unlock_res = admin_app.request(
                "ADMIN_RESTRICT_CLIENT",
                {"client_id": "dsk-cli-qa", "restricted": False},
            )
            self.assertTrue(unlock_res["ok"])
            self.assertFalse(unlock_res["restricted"])

            allowed_add = lan_client.request(
                "ADD_FOOD",
                {
                    "food_name": "Đã mở khóa ghi",
                    "category_id": 1,
                    "location_id": 1,
                    "unit_id": 4,
                    "quantity": 1,
                    "expiration_date": "2026-12-12",
                },
            )
            self.assertTrue(allowed_add["ok"])

            clr = admin_app.request("ADMIN_CLEAR_NOTICES")
            self.assertTrue(clr["ok"])
            self.assertGreaterEqual(clr["cleared"], 1)
        finally:
            lan_client.close()
            admin_app.close()

    def test_loopback_role_traces_payload_summary_and_online_admins_lifecycle(self) -> None:
        server_pushes: queue.Queue[dict[str, Any]] = queue.Queue()
        admin_pushes: queue.Queue[dict[str, Any]] = queue.Queue()

        server_ctrl = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="dsk-srv-qa-trace",
            device_name="Server Control UI",
            role="server",
            timeout=5.0,
            on_push=server_pushes.put,
        )
        admin_app = TcpJsonClient(
            host="127.0.0.1",
            port=self.tcp_port,
            client_id="dsk-adm-qa-trace",
            device_name="Quang (Admin)",
            role="admin",
            timeout=5.0,
            on_push=admin_pushes.put,
        )

        try:
            srv_hello = server_ctrl.connect(send_hello=True)
            self.assertIsNotNone(srv_hello)
            self.assertTrue(srv_hello["ok"])
            self.assertEqual(srv_hello["online_admins"], 0)
            self.assertEqual(srv_hello["connected_clients"], [])

            adm_hello = admin_app.connect(send_hello=True)
            self.assertIsNotNone(adm_hello)
            self.assertTrue(adm_hello["ok"])
            self.assertEqual(adm_hello["role"], "admin")
            self.assertEqual(adm_hello["device_name"], "Quang (Admin)")
            self.assertEqual(adm_hello["online_admins"], 1)
            self.assertEqual(adm_hello["connected_clients"], [])

            while not server_pushes.empty():
                server_pushes.get_nowait()
            while not admin_pushes.empty():
                admin_pushes.get_nowait()

            # Trigger RUNTIME_CONTROL push (runtime_changed)
            rc_res = server_ctrl.request("RUNTIME_CONTROL", {"server_running": False})
            self.assertTrue(rc_res["ok"])
            self.assertFalse(rc_res["runtime_control"]["server_running"])

            self._wait_for_push_event(admin_pushes, "runtime_changed", "runtime_changed")
            self._wait_for_push_event(server_pushes, "runtime_changed", "runtime_changed")

            status_res = server_ctrl.request("GET_STATUS")
            self.assertTrue(status_res["ok"])
            self.assertEqual(status_res["online_admins"], 1)
            self.assertEqual(status_res["connected_clients"], [])

            traces = status_res["recent_traces"]
            push_traces = [tr for tr in traces if tr["action"] == "PUSH:runtime_changed"]
            self.assertGreaterEqual(len(push_traces), 2)

            roles_seen = {tr["role"] for tr in push_traces}
            self.assertEqual(roles_seen, {"server", "admin"})

            for tr in push_traces:
                self.assertTrue(
                    tr["src_endpoint"].startswith("127.0.0.1:"),
                    f"Loopback PUSH src_endpoint must use 127.0.0.1:port, got {tr['src_endpoint']}",
                )
                self.assertTrue(
                    tr["dst_endpoint"].startswith("127.0.0.1:"),
                    f"Loopback PUSH dst_endpoint must use 127.0.0.1:port, got {tr['dst_endpoint']}",
                )
                self.assertEqual(tr["payload_summary"], "Cập nhật Runtime: Listener=OFF · DB=OK")
                self.assertNotIn("127.0.0.1:", tr["payload_summary"])
                self.assertNotIn(tr["device"], tr["payload_summary"])

            rc_traces = [tr for tr in traces if tr["action"] == "RUNTIME_CONTROL"]
            self.assertGreaterEqual(len(rc_traces), 2)
            for tr in rc_traces:
                self.assertEqual(tr["role"], "server")
                self.assertTrue(tr["src_endpoint"].startswith("127.0.0.1:"))
                self.assertTrue(tr["dst_endpoint"].startswith("127.0.0.1:"))
                self.assertNotIn("127.0.0.1:", tr["payload_summary"])
                self.assertNotIn(tr["device"], tr["payload_summary"])

            # Restore server_running=True and verify online_admins drops to 0 on admin disconnect
            restore_res = server_ctrl.request("RUNTIME_CONTROL", {"server_running": True})
            self.assertTrue(restore_res["ok"])
            admin_app.close()

            deadline = time.monotonic() + 2.0
            final_online_admins = 1
            while time.monotonic() < deadline:
                after_disconnect = server_ctrl.request("GET_STATUS")
                final_online_admins = after_disconnect["online_admins"]
                if final_online_admins == 0:
                    self.assertEqual(after_disconnect["connected_clients"], [])
                    break
                time.sleep(0.05)
            self.assertEqual(final_online_admins, 0)
        finally:
            admin_app.close()
            server_ctrl.close()

    @staticmethod
    def _wait_for_push_event(
        q: queue.Queue[dict[str, Any]],
        event_name: str,
        action_name: str,
        timeout: float = 3.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                msg = q.get(timeout=remaining)
            except queue.Empty as exc:
                raise AssertionError(
                    f"Timed out waiting for PUSH event={event_name} action={action_name}"
                ) from exc
            if msg.get("event") == event_name and msg.get("action") == action_name:
                return msg
        raise AssertionError(f"Did not receive PUSH event={event_name} action={action_name}")


class TestDesktopDeviceLabelFormatting(unittest.TestCase):
    """Verify desktop client/admin device label helper formats role suffixes accurately."""

    def test_build_device_label_for_admin_and_client_roles(self) -> None:
        client_app_path = PROJECT_ROOT / "desktop-exe" / "client_desktop_app.py"
        spec = importlib.util.spec_from_file_location("client_desktop_app_qa", client_app_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertEqual(module._build_device_label("Quang", role="admin"), "Quang (Admin)")
        empty_admin_label = module._build_device_label("", role="admin")
        self.assertTrue(
            empty_admin_label.startswith("FEFO-Admin (") and empty_admin_label.endswith(")"),
            f"Unexpected empty admin label: {empty_admin_label}",
        )
        self.assertEqual(module._build_device_label("Quang", role="client"), "Quang (PC Desktop)")


if __name__ == "__main__":
    unittest.main()
