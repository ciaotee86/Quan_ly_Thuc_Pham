"""
tests/stress_test_concurrency.py
=============================================================================
KỊCH BẢN KIỂM THỬ TẢI TRANH CHẤP MẠNG ĐỒNG THỜI (CONCURRENCY STRESS TEST)
Môn học: Lập trình Mạng - GVHD: TS. Đặng Hùng Vĩ (ĐH Kiến trúc Đà Nẵng)

Mục tiêu kiểm thử (Pure Python TCP Socket :9000 + FEFO 14-byte Binary Frame):
- Giả lập 20 luồng Client kết nối TCP Socket thuần đồng thời (`TcpJsonClient`).
- Giao tiếp hoàn toàn bằng Frame nhị phân 14-byte (`!4sBBII`, Magic `FEFO`) + JSON UTF-8.
- Tranh chấp xuất dùng 1 lô hàng chỉ có 5 đơn vị tồn kho.
- Chứng minh hệ thống ngăn chặn triệt để hiện tượng Race Condition:
  + Đúng 5 yêu cầu thành công (status_code == 200).
  + Đúng 15 yêu cầu bị từ chối an toàn (status_code == 400).
  + Tồn kho cuối cùng chính xác là 0.0 (KHÔNG BAO GIỜ BỊ ÂM KHO).
  + CSDL và Audit Trail bảo toàn 100% tính toàn vẹn (ACID Transaction).
=============================================================================
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from server.packet_protocol import (
    DEFAULT_TCP_PORT,
    TcpJsonClient,
    send_one_shot_with_meta,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HOST = "127.0.0.1"
PORT = DEFAULT_TCP_PORT
NUM_THREADS = 20
INITIAL_QTY = 5.0
USE_QTY_PER_THREAD = 1.0


def _extract_status_code(res: Dict[str, Any]) -> int:
    if "status_code" in res:
        return int(res["status_code"])
    return 200 if res.get("ok", True) else 400


def run_stress_test(host: str = HOST, port: int = PORT) -> bool:
    print("\n" + "=" * 78)
    print("      BẮT ĐẦU KIỂM THỬ TRANH CHẤP MẠNG ĐỒNG THỜI (CONCURRENCY STRESS TEST)")
    print(f"      Máy chủ TCP đích: {host}:{port} (14-byte FEFO Binary Frame)")
    print("=" * 78)

    # 1. Kiểm tra kết nối máy chủ qua Frame FEFO GET_STATUS
    try:
        status_res, status_meta = send_one_shot_with_meta(host, port, "GET_STATUS")
        status_code = _extract_status_code(status_res)
        if status_code != 200 or not status_res.get("ok"):
            print(
                f"❌ Lỗi: Máy chủ trả về mã {status_code}: {status_res}. "
                "Hãy bật run_server.bat trước!"
            )
            return False
    except Exception as exc:
        print(f"❌ Không thể kết nối TCP tới {host}:{port} - {exc}")
        print("👉 Vui lòng bật máy chủ TCP Socket (:9000) trước khi chạy stress test!")
        return False

    print(
        f"✔ Bước 1: Máy chủ TCP Socket trực tuyến (RTT={status_meta['rtt_ms']:.2f}ms | "
        f"REQ={status_meta['req_header_hex']})."
    )

    # 2. Khởi tạo lô hàng kiểm thử bằng ADD_FOOD
    add_payload = {
        "food_id": 1,
        "location_id": 1,
        "unit_id": 4,
        "quantity": INITIAL_QTY,
        "expiration_date": "2026-11-28",
        "min_threshold": 1.0,
        "notes": "Lô hàng kiểm thử tranh chấp đa luồng (Stress Test TCP :9000)",
    }
    add_res, add_meta = send_one_shot_with_meta(host, port, "ADD_FOOD", add_payload)
    add_status = _extract_status_code(add_res)
    if add_status not in (200, 201) or not add_res.get("ok"):
        print(f"❌ Không thể tạo lô hàng mẫu ({add_status}): {add_res}")
        return False

    test_item_id = add_res.get("item_id")
    if test_item_id is None:
        print(f"❌ Phản hồi ADD_FOOD thiếu item_id: {add_res}")
        return False

    print(
        f"✔ Bước 2: Đã tạo lô hàng thử nghiệm item_id={test_item_id} "
        f"với số lượng ban đầu = {INITIAL_QTY} hộp (Seq={add_meta['seq']})."
    )

    # 3. Chuẩn bị 20 luồng TcpJsonClient giữ kết nối TCP đồng thời & kích nổ bằng Barrier
    barrier = threading.Barrier(NUM_THREADS, timeout=15.0)
    results: List[Dict[str, Any]] = []
    results_lock = threading.Lock()

    def worker(thread_idx: int) -> None:
        client = TcpJsonClient(
            host=host,
            port=port,
            client_id=f"stress-{thread_idx:02d}",
            device_name=f"StressWorker-{thread_idx:02d}",
            role="client",
            timeout=15.0,
        )
        try:
            client.connect(send_hello=True)
            barrier.wait()
            res_data, meta = client.request_with_meta(
                "USE_FOOD",
                {
                    "item_id": test_item_id,
                    "quantity": USE_QTY_PER_THREAD,
                    "reason": f"Tranh chấp luồng #{thread_idx:02d}",
                    "actor_device": f"StressWorker-{thread_idx:02d}",
                },
            )
            status = _extract_status_code(res_data)
            rtt = float(meta["rtt_ms"])
        except Exception as exc:
            try:
                barrier.abort()
            except Exception:
                pass
            status = 500
            rtt = 0.0
            res_data = {"ok": False, "error": str(exc)}
        finally:
            client.close()

        with results_lock:
            results.append(
                {
                    "thread_idx": thread_idx,
                    "status": status,
                    "rtt": rtt,
                    "data": res_data,
                }
            )

    threads = [threading.Thread(target=worker, args=(i + 1,)) for i in range(NUM_THREADS)]

    print(
        f"\n⚡ Bước 3: Đang kích nổ {NUM_THREADS} luồng TcpJsonClient đồng thời "
        f"bắn USE_FOOD vào item_id={test_item_id}..."
    )
    t_start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    total_time_ms = (time.perf_counter() - t_start) * 1000.0

    print(f"✔ Hoàn thành {NUM_THREADS} yêu cầu trong {total_time_ms:.1f}ms.")

    # 4. Phân tích kết quả
    success_count = sum(1 for r in results if r["status"] == 200)
    rejected_count = sum(1 for r in results if r["status"] == 400)
    other_errors = [r for r in results if r["status"] not in (200, 400)]
    avg_rtt = sum(r["rtt"] for r in results) / len(results) if results else 0.0

    print("\n" + "-" * 78)
    print("                      KẾT QUẢ PHÂN TÍCH TRANH CHẤP MẠNG")
    print("-" * 78)
    print(f"  • Tổng số luồng Client TCP Socket:    {NUM_THREADS}")
    print(
        f"  • Số lượng yêu cầu thành công (200):  {success_count} / {int(INITIAL_QTY)} "
        "(Đúng số lượng có trong kho)"
    )
    print(
        f"  • Số lượng bị từ chối an toàn (400):  {rejected_count} / "
        f"{NUM_THREADS - int(INITIAL_QTY)} (Hết hàng, ngăn âm kho)"
    )
    print(f"  • Độ trễ mạng trung bình (RTT):       {avg_rtt:.1f} ms/request")
    if other_errors:
        print(f"  • Lỗi ngoài dự kiến:                  {other_errors}")
    print("-" * 78)

    # 5. Kiểm tra tính toàn vẹn tồn kho trong CSDL qua GET_INVENTORY
    inv_res, _ = send_one_shot_with_meta(host, port, "GET_INVENTORY")
    items = inv_res if isinstance(inv_res, list) else inv_res.get("data", [])
    matching = next((it for it in items if it.get("item_id") == test_item_id), None)
    final_qty = float(matching.get("current_quantity")) if matching else 0.0

    print(f"  • Tồn kho thực tế sau tranh chấp:     {final_qty} hộp")

    # 6. Dọn dẹp lô hàng test
    try:
        send_one_shot_with_meta(
            host,
            port,
            "DELETE_FOOD",
            {"item_id": test_item_id, "reason": "Dọn dẹp sau stress test"},
        )
    except Exception:
        pass

    # 7. Đánh giá Pass/Fail
    is_success = (
        len(other_errors) == 0
        and success_count == int(INITIAL_QTY)
        and rejected_count == NUM_THREADS - int(INITIAL_QTY)
        and final_qty == 0.0
    )
    print("=" * 78)
    if is_success:
        print("  🏆 KẾT LUẬN: BÀI KIỂM THỬ ĐẠT ĐIỂM TUYỆT ĐỐI (PASSED 100%!)")
        print("  - Giao thức 14-byte FEFO Binary Frame qua Pure TCP Socket ổn định tuyệt đối.")
        print("  - Cơ chế đa luồng (threading.RLock) và SQLite Transaction ngăn chặn hoàn toàn Race Condition.")
        print("  - Không có hiện tượng âm kho hay sai lệch dữ liệu.")
    else:
        print("  ❌ KẾT LUẬN: BÀI KIỂM THỬ KHÔNG ĐẠT (FAILED)")
    print("=" * 78 + "\n")

    return is_success


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Concurrency Stress Test (20 Threads) via Pure TCP Socket (:9000)"
    )
    parser.add_argument("--host", default=HOST, help="TCP server host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=PORT, help="TCP server port (default: 9000)")
    args = parser.parse_args(argv)
    ok = run_stress_test(host=args.host, port=args.port)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
