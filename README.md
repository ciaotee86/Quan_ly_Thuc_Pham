# Hệ Thống Quản Lý Thực Phẩm Gia Đình & Gợi Ý Tiêu Thụ FEFO (Pure Python TCP Client–Server)

> **Môn học**: Lập Trình Mạng — GVHD: **TS. Đặng Hùng Vĩ** (ĐH Kiến trúc Đà Nẵng)  
> **Nhóm thực hiện**: **Nhóm Thầy Bùa Mao Sơn** (Nguyễn Việt Quang, Trần Lê Quốc Thịnh, Nguyễn Thiện Quân, Nguyễn Hữu Nhân, Lê Bạch Tấn Khang)  
> **Đề tài**: Hệ thống quản lý thực phẩm gia đình theo nguyên tắc **FEFO** (*First Expired, First Out*) với kiến trúc **Client–Server TCP Socket thuần Python (`0.0.0.0:9000`)**, **UDP LAN Auto-Discovery (`0.0.0.0:9001`)**, khung gói tin nhị phân **14-byte `FEFO` Header + JSON UTF-8**, CSDL **SQLite 3NF (WAL + RLock ACID)**, đồng bộ **Realtime TCP PUSH**, **Cửa sổ lệnh Server tương tác**, **Giao diện Điều khiển Concept A** và **Android APK**.

---

## 🔌 Kiến Trúc Mạng Client–Server Chuẩn Lập Trình Mạng (Zero HTTP :8080 / Zero Cloud)

- **Server TCP Socket Thuần (`tonghop/server/tcp_socket_server.py`)**:
  - Lắng nghe **TCP `0.0.0.0:9000`** (`AF_INET, SOCK_STREAM`, kết nối persistent, đa luồng) và **UDP `0.0.0.0:9001`** (`FEFO_DISCOVER` tự động tìm IP Server trong mạng LAN).
  - Giao thức **Binary Frame 14-byte (`!4sBBII`) + JSON UTF-8**:
    `[4B Magic: "FEFO"] [1B Version: 0x01] [1B Type: REQ/RES/PUSH/PING/PONG] [4B Seq] [4B Length] + [N bytes JSON UTF-8]`.
  - **Không dùng HTTP server (`localhost:8080` đã gỡ bỏ hoàn toàn), không TLS, không Render/Turso Cloud**: toàn bộ gói tin chạy sạch trên TCP cổng `9000` để **bắt & phân tích trực tiếp trên Wireshark** bằng bộ lọc **`tcp.port == 9000`**.
- **Vận hành Song song 2 Chế độ trên Máy chủ**:
  1. **Cửa sổ lệnh Server (`fefo-server>`)**: In luồng gói tin TCP thời gian thực (`src_ip:src_port -> dst_ip:9000`, `Seq`, `Bytes`, `Header Hex`) và nhận lệnh gõ trực tiếp (`status`, `clients`, `packets`, `hex <id>`, `pause`, `resume`, `fault <MODE>`, `date <YYYY-MM-DD>`, `snapshot`, `reset`, `kick <id>`, `help`).
  2. **Giao diện Điều khiển Concept A (`desktop-exe/server_desktop_app.py`)**: Nạp giao diện **Maison FEFO Telemetry** nội bộ qua `pywebview` (0 cổng HTTP), kết nối TCP tới `127.0.0.1:9000` để xem **Packet Hex Inspector**, danh sách Client thật (`IP:Port`) và QR ghép nối LAN `:9000`.

---

## 🚀 Chạy Nhanh 1-Click Trên Windows (`tonghop/`)

Chỉ cần **Python 3.10+** (100% thư viện chuẩn Python cho Server/Console/Stress Test; `pywebview` có sẵn cho Desktop UI):

0. **[`tonghop/0_MO_DEMO_BAO_CAO.bat`](./tonghop/0_MO_DEMO_BAO_CAO.bat)** *(Khuyên dùng khi thuyết trình)* — Tự động mở **Cửa sổ lệnh Server TCP (`:9000` + UDP `:9001`)**, chờ cổng `9000` sẵn sàng, rồi mở song song **Giao diện Điều khiển Server Concept A** và **Desktop Client App**.
1. **[`tonghop/run_server.bat`](./tonghop/run_server.bat)** — Khởi động Máy chủ TCP Socket đa luồng tại cổng **`9000`** + UDP Discovery **`9001`** kèm **Cửa sổ lệnh tương tác `fefo-server>`**.
2. **[`tonghop/2_CHAY_CLIENT_CONSOLE.bat`](./tonghop/2_CHAY_CLIENT_CONSOLE.bat)** — Chạy Python TCP Socket Console Client (hỗ trợ tự dò UDP `:9001`, hiển thị `Seq`, `Bytes`, `Header Hex 14B` và độ trễ **RTT**).
3. **[`tonghop/4_KIEM_THU_TRANH_CHAP.bat`](./tonghop/4_KIEM_THU_TRANH_CHAP.bat)** — Chạy Stress Test tranh chấp **20 luồng Client TCP đồng thời** (`threading.Barrier(20)`) qua Binary Frame `FEFO` cổng `9000`, chứng minh chống Race Condition & âm kho.
4. **[`tonghop/5_CHAY_UNIT_TEST_KIEN_TRUC.bat`](./tonghop/5_CHAY_UNIT_TEST_KIEN_TRUC.bat)** — Chạy bộ kiểm thử tự động kiến trúc 4 tầng, Zero-HTTP/Zero-Render, TCP fragmentation/coalescing, Model OOP và UDP Discovery.
5. **[`tonghop/MO_FIREWALL_LAN_9000.bat`](./tonghop/MO_FIREWALL_LAN_9000.bat)** *(Chạy với quyền Admin nếu máy/điện thoại khác trong LAN không kết nối được)* — Mở Windows Firewall cho **TCP `9000`** và **UDP `9001`**.
6. **[`tonghop/9_DUNG_VA_DON_DEP_HE_THONG.bat`](./tonghop/9_DUNG_VA_DON_DEP_HE_THONG.bat)** — Dừng toàn bộ tiến trình đang giữ cổng `9000`/`9001` và dọn cache tạm.

### Chạy bằng Terminal (từ thư mục `tonghop/`)

```powershell
cd tonghop

# 1. Khởi động Máy chủ TCP Socket (:9000) + UDP Discovery (:9001) + Terminal Console
python server/tcp_socket_server.py

# 2. Mở Giao diện Điều khiển Server Concept A (kết nối TCP 127.0.0.1:9000, không HTTP)
python desktop-exe/server_desktop_app.py

# 3. Mở Desktop Client App (tự dò UDP :9001 -> kết nối TCP <IP_LAN>:9000)
python desktop-exe/client_desktop_app.py

# 4. Chạy Console Client (kết nối trực tiếp hoặc tự dò LAN qua UDP :9001)
python client/tcp_client.py
python client/tcp_client.py --discover
python client/tcp_client.py --host 192.168.1.10 --port 9000

# 5. Chạy Stress Test 20 luồng đồng thời trên TCP :9000 (khi Server đang chạy)
python tests/stress_test_concurrency.py

# 6. Chạy bộ kiểm thử tự động (25/25 unit + protocol integration tests)
python -m unittest discover -s tests -v
```

### Phân tích Gói tin bằng Wireshark
- Chọn giao diện mạng **Wi-Fi / Ethernet** (hoặc **Npcap Loopback Adapter** nếu test cùng máy `127.0.0.1`).
- Nhập bộ lọc: **`tcp.port == 9000`** (hoặc **`udp.port == 9001`** để xem gói tin Broadcast Discovery `FEFO_DISCOVER`).
- Quan sát trực tiếp TCP 3-way handshake, 4 byte Magic `46 45 46 4F` (`FEFO`), `Version`, `Type`, `Seq`, `Length` và chuỗi JSON UTF-8 rõ nét không bị mã hóa TLS hay bọc HTTP.

---

## 🏗️ Kiến Trúc & Cấu Trúc Thư Mục

Backend tuân thủ **kiến trúc 4 tầng tách biệt hoàn toàn**:  
`Client (Console / Stress / Desktop EXE / Android APK)` ⇄ `TCP Socket (:9000, Binary Frame 14B)` → `server/tcp_socket_server.py (Controller & Packet Tracer)` → `server/core_services.py (Service Facade)` → `server/models/* (Domain Models OOP)` → `server/database.py (SQLite 3NF WAL + RLock)`

```text
Quan_ly_Thuc_Pham/
├── README.md                              # Tài liệu tổng quan dự án (file này)
├── .specify/ & specs/002-dual-python-server-lan/  # Đặc tả & kế hoạch chuẩn hóa TCP :9000
└── tonghop/                               # Gói tích hợp hoàn chỉnh toàn hệ thống
    ├── 0_MO_DEMO_BAO_CAO.bat              # 1-Click bật Server Console + Concept A Server/Client UI
    ├── run_server.bat                     # Khởi động TCP Socket Server (:9000) + UDP (:9001) + Terminal
    ├── 2_CHAY_CLIENT_CONSOLE.bat          # Chạy Console Client (đo RTT, ByteLength, Header Hex)
    ├── 4_KIEM_THU_TRANH_CHAP.bat          # Stress Test 20 luồng TCP đồng thời (:9000)
    ├── 5_CHAY_UNIT_TEST_KIEN_TRUC.bat     # Chạy toàn bộ Unit Test kiến trúc & giao thức TCP
    ├── MO_FIREWALL_LAN_9000.bat           # Mở Firewall TCP 9000 & UDP 9001 cho LAN
    ├── 9_DUNG_VA_DON_DEP_HE_THONG.bat     # Dừng tiến trình & dọn dẹp hệ thống
    ├── requirements.txt                   # Server chỉ dùng Python stdlib
    │
    ├── server/                            # BACKEND PYTHON THUẦN
    │   ├── packet_protocol.py             # Binary 14-byte Frame Codec (!4sBBII), TcpJsonClient & UDP Discovery
    │   ├── tcp_socket_server.py           # Core TCP Server (:9000) + UDP (:9001) + Packet Hex Tracer + Terminal Console
    │   ├── tcp_server.py                  # Wrapper tương thích gọi tcp_socket_server (Zero HTTP)
    │   ├── core_services.py               # Service Facade điều phối nghiệp vụ
    │   ├── database.py                    # SQLite 3NF WAL, RLock, ACID, Snapshot & Quick Reset
    │   ├── ai_vision.py                   # Dịch vụ nhận diện ảnh/hóa đơn thực phẩm qua Gemini Vision
    │   └── models/                        # Domain Models OOP (4 model tách biệt)
    │
    ├── database/                          # CƠ SỞ DỮ LIỆU SQLITE 3NF CỤC BỘ
    │   ├── schema.sql                     # 8 bảng (6 bảng 3NF + cấu hình/công thức), 5 Index, 2 View
    │   └── seed_data.sql                  # Dữ liệu mẫu khởi tạo
    │
    ├── client/                            # GIAO DIỆN NỘI BỘ & CONSOLE CLIENT
    │   ├── index.html & assets/           # Concept A Desktop UI bundle (nạp nội bộ qua pywebview, không HTTP)
    │   ├── mobile/                        # Concept A Mobile UI bundle (nạp vào Android assets/)
    │   └── tcp_client.py                  # Client Console TCP Socket thuần :9000 + UDP :9001 + đo RTT
    │
    ├── android-app/                       # Mã nguồn Android (Java Socket :9000 + UDP :9001 + local assets)
    ├── desktop-exe/                       # Wrapper Python pywebview + Socket (:9000) cho Server & Client
    ├── giaodiendukien/                    # Mã nguồn React + Vite + TypeScript (Concept A + Native Socket Bridge)
    ├── tests/                             # Kiểm thử tự động (test_architecture_and_models.py, test_tcp_protocol_and_server.py, stress_test_concurrency.py)
    └── Documents/                         # Báo cáo đồ án, Bộ 7 tài liệu công việc, Sơ đồ & Thiết kế Figma
```

---

## 📡 Danh Sách Lệnh Giao Thức TCP (`:9000`)

Mọi yêu cầu được đóng gói trong Frame `REQ` (`0x01`) với payload JSON `{"action": "<ACTION>", "payload": {...}, "query": {...}, "headers": {...}}`, và nhận phản hồi ở Frame `RES` (`0x02`) khớp `seq`, kèm sự kiện bất đồng bộ ở Frame `PUSH` (`0x03`):

| Nhóm | Action TCP | Chức năng |
|---|---|---|
| **Bắt tay / Keep-Alive** | `HELLO`, `PING` / `PONG` | Đăng ký phiên Client (`client_id`, `device_name`, `role`), đo RTT & giữ socket |
| **Truy vấn & Đồng bộ** | `GET_STATUS`, `GET_SYNC_STATE`, `GET_CATALOGS`, `GET_FEFO`, `GET_INVENTORY`, `GET_ALERTS`, `GET_SHOPPING_LIST`, `GET_RECIPES`, `SUGGEST_RECIPES`, `GET_AUDIT_LOG` | Truy vấn tồn kho, xếp hạng FEFO 3 cấp + FIFO, cảnh báo 4 cấp, đi chợ 3 quầy, công thức +30% cận hạn, vết gói tin & Audit Trail |
| **Ghi Kho (ACID + RLock)** | `ADD_FOOD`, `UPDATE_FOOD`, `USE_FOOD`, `ADJUST_FOOD`, `DELETE_FOOD` | Nhập/cập nhật/xuất dùng nguyên tử (chống âm kho), kiểm kê & xóa mềm; tự động phát `PUSH inventory_updated` |
| **Danh mục & Công thức** | `SAVE_CATEGORY`, `DELETE_CATEGORY`, `SAVE_UNIT`, `DELETE_UNIT`, `SAVE_LOCATION`, `DELETE_LOCATION`, `SAVE_RECIPE`, `DELETE_RECIPE` | Quản trị danh mục nền & công thức món ăn |
| **AI Vision (Tùy chọn)** | `AI_SCAN`, `AI_SUGGEST_RECIPES` | Phân tích ảnh thực phẩm/hóa đơn hoặc gợi ý món qua Gemini khi cấu hình `GEMINI_API_KEY` |
| **Hệ thống & Quản trị** | `SET_SIMULATION_DATE`, `UPDATE_SYSTEM_CONFIG`, `RUNTIME_CONTROL`, `DISCONNECT_CLIENT`, `CREATE_SNAPSHOT`, `QUICK_RESET` | Đổi ngày giả lập, lưu cấu hình LAN/FEFO, tạm dừng/bật Listener, tiêm lỗi mạng, ngắt Client, Snapshot & Quick Reset |
