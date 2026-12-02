"""
client/tcp_client.py
=============================================================================
CLIENT TCP SOCKET THUẦN (PYTHON CONSOLE CLIENT — FEFO 14-BYTE BINARY FRAME)
Đề tài: Quản lý thực phẩm gia đình & Đề xuất tiêu thụ FEFO
Môn học: Lập trình Mạng - GVHD: TS. Đặng Hùng Vĩ (ĐH Kiến trúc Đà Nẵng)

Chức năng:
- Kết nối TCP Socket thuần tới Máy chủ (mặc định 127.0.0.1:9000) qua
  `server.packet_protocol.TcpJsonClient` (14-byte FEFO Header + JSON UTF-8).
- Tự động dò tìm Server trong mạng LAN qua UDP Broadcast :9001 (`FEFO_DISCOVER`).
- Hiển thị đầy đủ Seq, Bytes, Header Hex (14B), và RTT (ms) trên mỗi gói tin.
=============================================================================
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from server.packet_protocol import (
    DEFAULT_TCP_PORT,
    DEFAULT_UDP_PORT,
    TcpJsonClient,
    discover_lan_servers,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SERVER_HOST = "127.0.0.1"
SERVER_PORT = DEFAULT_TCP_PORT
UDP_PORT = DEFAULT_UDP_PORT

_CLIENT: Optional[TcpJsonClient] = None


def _handle_push_event(push_payload: Dict[str, Any]) -> None:
    event_name = str(push_payload.get("event") or "")
    data = push_payload.get("data") or {}
    if event_name == "kicked":
        msg = data.get("message") if isinstance(data, dict) else "Bị ngắt kết nối bởi Server."
        print(f"\n⚠️  [PUSH KICKED] {msg}")


def _close_client() -> None:
    global _CLIENT
    if _CLIENT is not None:
        _CLIENT.close()
        _CLIENT = None


def _ensure_client() -> TcpJsonClient:
    global _CLIENT
    if (
        _CLIENT is not None
        and _CLIENT.is_connected
        and _CLIENT.host == SERVER_HOST
        and _CLIENT.port == SERVER_PORT
    ):
        return _CLIENT
    _close_client()
    client = TcpJsonClient(
        host=SERVER_HOST,
        port=SERVER_PORT,
        device_name="Python Console Client",
        role="client",
        timeout=10.0,
        on_push=_handle_push_event,
    )
    client.connect(send_hello=True)
    _CLIENT = client
    return client


def send_tcp_request(
    action: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    query: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, Any], Dict[str, Any]]:
    """Send a FEFO binary REQ frame over persistent TCP socket and return `(status_code, data, meta)`."""
    try:
        client = _ensure_client()
        res_data, meta = client.request_with_meta(
            action,
            payload,
            query=query,
            headers={"X-Explicit-Action": "1"},
        )
        status_code = int(res_data.get("status_code", 200 if res_data.get("ok", True) else 500))
        return status_code, res_data, meta
    except Exception as exc:
        _close_client()
        return (
            0,
            {"ok": False, "error": f"Lỗi kết nối TCP Socket tới {SERVER_HOST}:{SERVER_PORT}: {exc}"},
            {
                "seq": 0,
                "req_bytes": 0,
                "res_bytes": 0,
                "req_header_hex": "",
                "res_header_hex": "",
                "rtt_ms": 0.0,
            },
        )


def print_wire_telemetry(meta: Dict[str, Any]) -> None:
    seq = meta.get("seq", 0)
    req_b = meta.get("req_bytes", 0)
    res_b = meta.get("res_bytes", 0)
    rtt = meta.get("rtt_ms", 0.0)
    req_hex = meta.get("req_header_hex", "")
    res_hex = meta.get("res_header_hex", "")
    print(
        f"📡 [FEFO Frame] Seq=#{seq} | Bytes: REQ {req_b}B -> RES {res_b}B | RTT: {rtt:.2f}ms"
    )
    if req_hex:
        print(f"   Header Hex (REQ 14B): {req_hex}")
    if res_hex:
        print(f"   Header Hex (RES 14B): {res_hex}")


def print_banner() -> None:
    conn_state = "Đã kết nối" if (_CLIENT is not None and _CLIENT.is_connected) else "Chưa kết nối (sẽ tự kết nối)"
    print("\n" + "=" * 78)
    print("    HỆ THỐNG QUẢN LÝ THỰC PHẨM GIA ĐÌNH & GỢI Ý TIÊU THỤ FEFO")
    print(f"    [PURE TCP SOCKET CLIENT - FEFO 14B FRAME | PORT {SERVER_PORT} | {conn_state}]")
    print("=" * 78)


def show_fefo_recommendations() -> None:
    print("\n⏳ Đang gửi lệnh GET_FEFO qua TCP Socket (:9000)...")
    status, res, meta = send_tcp_request("GET_FEFO")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    items = res.get("items", [])
    ref_date = res.get("reference_date", "")
    counts = res.get("counts_by_priority", {})

    print(
        f"\n✅ Nhận {len(items)} mặt hàng (RTT: {meta['rtt_ms']:.2f}ms | Mốc tính ngày: {ref_date})"
    )
    print(
        f"📊 Thống kê: [Cao: {counts.get('Cao', 0)}] | [Trung bình: {counts.get('Trung bình', 0)}] | [Thấp: {counts.get('Thấp', 0)}]"
    )
    print("-" * 78)
    print(f"{'Hạng':<5}{'Tên thực phẩm':<24}{'Vị trí':<18}{'Hạn dùng':<12}{'Còn':<6}{'Ưu tiên'}")
    print("-" * 78)

    for item in items[:15]:
        rank = f"#{item.get('rank', 0)}"
        name = str(item.get("food_name", ""))[:22]
        loc = str(item.get("location_name", ""))[:16]
        exp = str(item.get("expiry_date", ""))
        days = f"{item.get('days_remaining', 0)}d"
        prio = str(item.get("priority_level", ""))
        print(f"{rank:<5}{name:<24}{loc:<18}{exp:<12}{days:<6}{prio}")

    if len(items) > 15:
        print(f"... và còn {len(items) - 15} mặt hàng khác.")
    print("-" * 78)


def show_inventory() -> None:
    print("\n⏳ Đang gửi lệnh GET_INVENTORY qua TCP Socket (:9000)...")
    status, res, meta = send_tcp_request("GET_INVENTORY")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    items = res if isinstance(res, list) else res.get("data", [])
    print(f"\n✅ Tồn kho thực tế: {len(items)} mặt hàng (RTT: {meta['rtt_ms']:.2f}ms)")
    print("-" * 78)
    print(f"{'ID':<5}{'Tên thực phẩm':<25}{'Số lượng':<12}{'Vị trí lưu trữ':<20}{'Hạn dùng'}")
    print("-" * 78)
    for it in items[:15]:
        item_id = str(it.get("item_id", ""))
        name = str(it.get("food_name", ""))[:23]
        qty = f"{it.get('current_quantity', 0)} {it.get('unit_name', '')}"
        loc = str(it.get("location_name", ""))[:18]
        exp = str(it.get("expiration_date", ""))
        print(f"{item_id:<5}{name:<25}{qty:<12}{loc:<20}{exp}")
    if len(items) > 15:
        print(f"... và còn {len(items) - 15} mặt hàng khác.")
    print("-" * 78)


def show_alerts() -> None:
    print("\n⏳ Đang quét cảnh báo kép qua GET_ALERTS...")
    status, res, meta = send_tcp_request("GET_ALERTS")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    counts = res.get("counts", {})
    expiring = res.get("expiring_soon_items", [])
    low_stock = res.get("low_stock_items", [])

    print(f"\n🚨 KẾT QUẢ CẢNH BÁO (RTT: {meta['rtt_ms']:.2f}ms):")
    print(f"  • Quá hạn (Hỏng):       {counts.get('expired', 0)} món")
    print(f"  • Cận hạn (≤ 3 ngày):   {counts.get('expiring_soon', 0)} món")
    print(f"  • Chạm ngưỡng tồn kho:  {counts.get('low_stock', 0)} món")

    if expiring:
        print("\n⚠️  DANH SÁCH SẮP HẾT HẠN CẦN NẤU GẤP:")
        for it in expiring:
            print(
                f"   - {it.get('food_name')} (Còn {it.get('days_remaining')} ngày, "
                f"HSD: {it.get('expiry_date')}, Vị trí: {it.get('location_name')})"
            )

    if low_stock:
        print("\n🛒 DANH SÁCH CHẠM NGƯỠNG TỒN (CẦN MUA THÊM):")
        for it in low_stock:
            print(
                f"   - {it.get('food_name')}: còn {it.get('current_quantity')} {it.get('unit_name')} "
                f"(Ngưỡng min: {it.get('min_threshold')})"
            )


def use_food_item() -> None:
    try:
        item_id_str = input("\nNhập item_id thực phẩm cần dùng: ").strip()
        if not item_id_str:
            return
        item_id = int(item_id_str)
        qty_str = input("Nhập số lượng sử dụng: ").strip()
        qty = float(qty_str)
        reason = input("Lý do xuất dùng [Nấu ăn gia đình]: ").strip() or "Nấu ăn gia đình"

        payload = {
            "item_id": item_id,
            "quantity": qty,
            "reason": reason,
            "actor_device": "Python Console Client",
        }
        print("⏳ Đang gửi lệnh USE_FOOD qua TCP Socket...")
        status, res, meta = send_tcp_request("USE_FOOD", payload)
        print_wire_telemetry(meta)
        if status in (200, 201):
            print(f"✅ Thành công (RTT: {meta['rtt_ms']:.2f}ms): {res.get('message', 'Đã trừ kho')}")
            rem = res.get("new_quantity", res.get("remaining_quantity", "?"))
            print(f"   Thực phẩm: {res.get('food_name')}, Còn lại: {rem} {res.get('unit_name', '')}")
        else:
            print(f"❌ Thất bại ({status}): {res.get('error')}")
    except ValueError:
        print("❌ Dữ liệu nhập vào phải là số hợp lệ!")


def change_simulation_date() -> None:
    new_date = input("\nNhập ngày giả lập mới (YYYY-MM-DD): ").strip()
    if not new_date:
        return
    status, res, meta = send_tcp_request("SET_SIMULATION_DATE", {"simulation_date": new_date})
    print_wire_telemetry(meta)
    if status in (200, 201):
        print(f"✅ Đã chuyển ngày giả lập sang: {new_date} (RTT: {meta['rtt_ms']:.2f}ms)")
    else:
        print(f"❌ Thất bại ({status}): {res.get('error')}")


def show_audit_log() -> None:
    status, res, meta = send_tcp_request("GET_AUDIT_LOG")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    logs = res if isinstance(res, list) else res.get("data", [])
    print(f"\n📜 NHẬT KÝ BIẾN ĐỘNG KHO (AUDIT LOG - {len(logs)} giao dịch | RTT: {meta['rtt_ms']:.2f}ms):")
    print("-" * 78)
    for log in logs[:10]:
        t = log.get("transaction_time", "")
        action = log.get("action_type", "")
        name = str(log.get("food_name", ""))[:18]
        change = log.get("change_quantity", 0)
        reason = log.get("reason", "")
        print(f"[{t}] {action:<10} | {name:<20} | Thay đổi: {change:+g} | Lý do: {reason}")
    print("-" * 78)


def show_recipe_suggestions() -> None:
    print("\n⏳ Đang gửi lệnh SUGGEST_RECIPES qua TCP Socket...")
    status, res, meta = send_tcp_request("SUGGEST_RECIPES")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    recipes = res if isinstance(res, list) else res.get("data", [])
    print(f"\n🍳 GỢI Ý MÓN ĂN THEO MATCH SCORE ({len(recipes)} công thức | RTT: {meta['rtt_ms']:.2f}ms):")
    print("-" * 78)
    for idx, r in enumerate(recipes[:10], 1):
        score = r.get("match_score", 0)
        can_cook = "Nấu ngay!" if r.get("can_cook_now") else "Thiếu NL"
        urgent_items = r.get("urgent_rescue_items", [])
        urgent = f" [Cứu hạn: {', '.join(urgent_items)}]" if urgent_items else ""
        print(f"  {idx}. {r.get('recipe_name')} — Match: {score}% ({can_cook}){urgent}")
        if r.get("missing_items"):
            print(f"     Thiếu: {', '.join(r.get('missing_items', []))}")
    print("-" * 78)


def show_shopping_list() -> None:
    print("\n⏳ Đang gửi lệnh GET_SHOPPING_LIST qua TCP Socket...")
    status, res, meta = send_tcp_request("GET_SHOPPING_LIST")
    print_wire_telemetry(meta)
    if status != 200:
        print(f"❌ Lỗi ({status}): {res.get('error')}")
        return

    aisles = res.get("aisles", [])
    total = res.get("total_items", 0)
    print(f"\n🛒 DANH SÁCH ĐI CHỢ THÔNG MINH ({total} mặt hàng | RTT: {meta['rtt_ms']:.2f}ms):")
    print("-" * 78)
    for aisle in aisles:
        aisle_items = aisle.get("items", [])
        print(f"\n  📦 {aisle.get('aisle_label')} ({len(aisle_items)} món):")
        if not aisle_items:
            print("     (Chưa cần mua thêm)")
        for it in aisle_items:
            print(
                f"     - {it.get('food_name')}: đề xuất mua {it.get('suggested_buy_quantity')} "
                f"{it.get('unit_name')} (tồn: {it.get('current_quantity')})"
            )
    print("-" * 78)


def trigger_quick_reset() -> None:
    confirm = input("\n⚠️ Xác nhận khôi phục toàn bộ CSDL về dữ liệu mẫu ban đầu? (y/N): ").strip().lower()
    if confirm != "y":
        print("Đã hủy thao tác reset.")
        return
    status, res, meta = send_tcp_request("QUICK_RESET", {"force_from_seed": True})
    print_wire_telemetry(meta)
    if status in (200, 201):
        print(f"✅ {res.get('message', 'Đã reset CSDL mẫu thành công!')} (RTT: {meta['rtt_ms']:.2f}ms)")
    else:
        print(f"❌ Thất bại ({status}): {res.get('error')}")


def scan_and_select_lan_server(auto_select_first: bool = False) -> None:
    global SERVER_HOST, SERVER_PORT
    print(f"\n📡 Đang phát gói UDP Broadcast `FEFO_DISCOVER` tới cổng {UDP_PORT}...")
    servers = discover_lan_servers(udp_port=UDP_PORT, timeout=1.5)
    if not servers:
        print("❌ Không tìm thấy FEFO Server nào phản hồi trên mạng LAN.")
        return

    print(f"✅ Tìm thấy {len(servers)} FEFO Server:")
    print("-" * 78)
    for idx, srv in enumerate(servers, 1):
        print(
            f"  [{idx}] IP LAN: {srv.get('lan_ip')}:{srv.get('tcp_port')} | "
            f"Wi-Fi: {srv.get('wifi_ssid') or '(LAN)'} | "
            f"PIN: {srv.get('pairing_pin', '4829')} | RTT: {srv.get('rtt_ms', 0):.1f}ms"
        )
    print("-" * 78)

    chosen = servers[0]
    if not auto_select_first and len(servers) > 1:
        pick = input(f"Chọn số thứ tự Server muốn kết nối [1-{len(servers)}] (Enter = 1): ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(servers):
            chosen = servers[int(pick) - 1]
    elif not auto_select_first:
        confirm = input(
            f"Kết nối tới {chosen.get('lan_ip')}:{chosen.get('tcp_port')}? (Y/n): "
        ).strip().lower()
        if confirm == "n":
            return

    SERVER_HOST = str(chosen.get("lan_ip") or SERVER_HOST)
    SERVER_PORT = int(chosen.get("tcp_port") or SERVER_PORT)
    _close_client()
    try:
        client = _ensure_client()
        print(f"🔗 Đã kết nối TCP tới {SERVER_HOST}:{SERVER_PORT} (client_id={client.client_id})")
    except Exception as exc:
        print(f"❌ Không thể kết nối tới {SERVER_HOST}:{SERVER_PORT}: {exc}")


def main() -> None:
    global SERVER_HOST, SERVER_PORT, UDP_PORT
    parser = argparse.ArgumentParser(description="Pure TCP Socket Console Client - Quan Ly Thuc Pham FEFO")
    parser.add_argument("--host", default=SERVER_HOST, help="Dia chi IP may chu (mac dinh 127.0.0.1)")
    parser.add_argument("--port", type=int, default=SERVER_PORT, help="Cong TCP may chu (mac dinh 9000)")
    parser.add_argument("--udp-port", type=int, default=UDP_PORT, help="Cong UDP Discovery (mac dinh 9001)")
    parser.add_argument("--discover", action="store_true", help="Tu dong quet tim Server LAN qua UDP :9001")
    args, _ = parser.parse_known_args()
    SERVER_HOST = args.host
    SERVER_PORT = args.port
    UDP_PORT = args.udp_port

    if args.discover:
        scan_and_select_lan_server(auto_select_first=True)

    try:
        while True:
            print_banner()
            print(f"  Máy chủ đích: {SERVER_HOST}:{SERVER_PORT} (UDP Discovery: {UDP_PORT})")
            print("-" * 78)
            print("  [1] 📋 Đề xuất FEFO ưu tiên tiêu thụ (Hạn dùng gần nhất)")
            print("  [2] 🧊 Danh sách tồn kho thực phẩm trong tủ lạnh")
            print("  [3] 🚨 Quét cảnh báo kép (Hết hạn, Cận hạn, Chạm ngưỡng)")
            print("  [4] 🥢 Xuất dùng thực phẩm (Nấu ăn / Trừ kho)")
            print("  [5] 📅 Đổi ngày giả lập hệ thống (Test nhảy hạn realtime)")
            print("  [6] 📜 Xem nhật ký giao dịch kho (Audit Trail)")
            print("  [7] 🍳 Gợi ý công thức món ăn (Match Score +30% cận hạn)")
            print("  [8] 🛒 Danh sách đi chợ thông minh (Gom nhóm 3 quầy)")
            print("  [9] 🔄 Khôi phục dữ liệu mẫu 1 chạm (Quick Reset)")
            print(" [10] 📡 Quét tìm Server LAN (UDP :9001)")
            print("  [0] 🚪 Thoát ứng dụng")
            print("=" * 78)

            choice = input("👉 Chọn chức năng (0-10): ").strip()
            if choice == "1":
                show_fefo_recommendations()
            elif choice == "2":
                show_inventory()
            elif choice == "3":
                show_alerts()
            elif choice == "4":
                use_food_item()
            elif choice == "5":
                change_simulation_date()
            elif choice == "6":
                show_audit_log()
            elif choice == "7":
                show_recipe_suggestions()
            elif choice == "8":
                show_shopping_list()
            elif choice == "9":
                trigger_quick_reset()
            elif choice == "10":
                scan_and_select_lan_server(auto_select_first=False)
            elif choice == "0":
                print("\n👋 Tạm biệt! Kết thúc phiên kết nối TCP Socket Client.")
                break
            else:
                print("⚠️ Lựa chọn không hợp lệ, vui lòng chọn lại.")

            input("\n[Nhấn Enter để tiếp tục...]")
    finally:
        _close_client()


if __name__ == "__main__":
    main()
