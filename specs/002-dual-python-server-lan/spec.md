# Specification: Kiến Trúc Pure Python TCP Socket (:9000) + UDP Discovery (:9001) + Terminal Console & Concept A UI (Zero HTTP :8080 / Zero Render)

**Feature Directory**: `specs/002-dual-python-server-lan`  
**Version**: 2.0.0 | **Date**: 2026-12-02 | **Status**: APPROVED (Updated per user decision: drop `localhost:8080` completely)  
**Constitution**: [.specify/memory/constitution.md](../../.specify/memory/constitution.md)

---

## 1. Mục tiêu & Tóm tắt Bài toán (Project Brief)

### 1.1. Kiến trúc Chốt (100% Pure TCP Socket Client–Server LAN)
Theo xác nhận của người dùng:
1. **Bỏ hẳn `localhost:8080` (HTTP Server / Web Gateway) và bỏ hẳn Render Cloud / Turso HTTP**.
2. **Server duy nhất chuẩn Lập trình mạng (100% Python stdlib)**:
   - **TCP Socket Server (`0.0.0.0:9000`)**: Giao tiếp bằng **Binary Packet Frame 14-byte (`FEFO` Magic + Version + PacketType + Seq + Length) + JSON UTF-8**, giữ kết nối persistent, quản lý client session, xử lý nghiệp vụ qua `core_services` → `models/*` → SQLite (`database/food_management.db`), phát `PUSH` frame và lưu vết gói tin thô (Hex Header 14B, IP:Port nguồn/đích, Bytes, RTT).
   - **UDP Broadcast Discovery (`0.0.0.0:9001`)**: Tự động trả lời gói `FEFO_DISCOVER` trong mạng LAN với IP LAN thực và Port `9000` của Server.
3. **Vận hành Song song Cửa sổ lệnh & Giao diện Điều khiển Concept A**:
   - **Cửa sổ lệnh Server (`tcp_socket_server.py` / `run_server.bat`)**: In trực tiếp log gói tin TCP real-time và hỗ trợ gõ lệnh tương tác (`status`, `clients`, `packets`, `hex`, `pause`, `resume`, `fault`, `date`, `snapshot`, `reset`, `kick`).
   - **Giao diện Điều khiển Concept A (`desktop-exe/server_desktop_app.py`)**: Mở cửa sổ **Maison FEFO Telemetry (Concept A)** từ HTML/JS tĩnh đóng gói cục bộ trong `pywebview` (không qua HTTP `:8080`), kết nối tới Server TCP `:9000` qua Python `socket.socket()` (`127.0.0.1:9000`).
4. **Mọi Client đều kết nối trực tiếp bằng TCP Socket tới `<IP_LAN>:9000`**:
   - Console Client (`client/tcp_client.py`) & Stress Test 20 luồng (`tests/stress_test_concurrency.py`).
   - Desktop Client App (`desktop-exe/client_desktop_app.py` — UI Concept A nội bộ qua `pywebview` + Python `socket.socket()` tới `<IP_LAN>:9000`).
   - Mobile Android App (`android-app/.../MainActivity.java` — UI Mobile nội bộ trong `assets/mobile/` + `java.net.Socket` tới `<IP_LAN>:9000`).

---

## 2. Tác nhân, Personas & User Stories

### 2.1. Actors & Personas
- **Quản trị viên Máy chủ (`Desktop Server Operator`)**: Bật Server Python (`0.0.0.0:9000` + UDP `:9001`), vừa quan sát và gõ lệnh trên **Cửa sổ lệnh Server**, vừa theo dõi trực quan trên **Giao diện Điều khiển Concept A (`FEFO-Server`)**, kiểm tra Packet Hex 14B, danh sách Client kết nối thật (`IP:Port`) và điều khiển Runtime/Snapshot/Quick Reset.
- **Thành viên Gia đình (`LAN Client User`)**: Mở `FEFO-Client` trên PC hoặc `FEFO-Mobile.apk` trên Android; app tự dò Server qua UDP `:9001` (hoặc nhập IP LAN + Port `9000`) và đồng bộ kho thực phẩm, FEFO, công thức, cảnh báo tức thời qua TCP Socket `:9000`.
- **Người kiểm thử Mạng (`Network & Wireshark Analyst`)**: Mở `tcp_client.py`, `stress_test_concurrency.py` và **Wireshark (`tcp.port == 9000`)** để bắt trọn 100% gói tin TCP thuần (không dính gói HTTP, không TLS).

### 2.2. Core User Stories
- **US-01 (P1 — Pure Python TCP Server :9000 + UDP Discovery :9001)**: Khởi chạy Server Python thuần tại `0.0.0.0:9000` (TCP) và `0.0.0.0:9001` (UDP), không mở cổng HTTP `8080`, không gọi Render/Turso.
- **US-02 (P1 — Cửa sổ lệnh Server Quan sát & Thao tác trực tiếp)**: Terminal Server in real-time mọi kết nối, ngắt kết nối, frame `REQ/RES/PUSH/PING` kèm IP:Port, Bytes, Header Hex, RTT và nhận lệnh tương tác từ bàn phím.
- **US-03 (P1 — Giao diện Điều khiển Concept A không qua HTTP :8080)**: `server_desktop_app.py` và `client_desktop_app.py` nạp UI Maison FEFO Concept A nội bộ qua `pywebview`, mọi lệnh và sự kiện PUSH chạy qua Python `socket.socket()` tới `:9000`.
- **US-04 (P1 — Nâng cấp Console, Stress Test & Android APK sang Socket TCP :9000)**: `tcp_client.py`, `stress_test_concurrency.py` và `MainActivity.java` + `ExpiryCheckReceiver.java` dùng Binary Frame 14B qua TCP `:9000` + UDP `:9001`.
- **US-05 (P1 — Packet Trace Inspector & Wireshark Parity)**: Giao diện Concept A (`DSK-01`) hiển thị chính xác `src_ip:src_port -> dst_ip:9000`, `Seq`, `ByteLength`, `Header Hex 14B`, `Payload JSON` và hướng dẫn lọc Wireshark `tcp.port == 9000`.

### 2.3. Use Case Overview Diagram
```mermaid
flowchart LR
    subgraph Actors ["Tác nhân"]
        Admin["Quản trị Máy chủ"]
        DesktopCli["Desktop Client EXE"]
        AndroidCli["Android Mobile APK"]
        ConsoleCli["Console & Stress Test"]
        Wireshark["Wireshark Analyst"]
    end

    subgraph Sys ["Hệ thống Pure TCP Socket (:9000 + UDP :9001)"]
        UC01["UC01: Khởi chạy Core TCP Server :9000 & UDP Discovery :9001"]
        UC02["UC02: Quan sát & Thao tác trên Cửa sổ lệnh Server"]
        UC03["UC03: Giao tiếp Frame 14B FEFO qua Persistent TCP Socket"]
        UC04["UC04: Xử lý Nghiệp vụ FEFO & Ghi SQLite WAL"]
        UC05["UC05: Phát gói PUSH đồng bộ Realtime qua Socket :9000"]
        UC06["UC06: Điều khiển & Soi Packet Hex trên Concept A UI"]
        UC07["UC07: Bắt gói tin sạch trên Wireshark tcp.port == 9000"]
    end

    Admin --> UC01
    Admin --> UC02
    Admin --> UC06
    DesktopCli --> UC03
    AndroidCli --> UC03
    ConsoleCli --> UC03
    Wireshark --> UC07

    UC01 -.->|include| UC03
    UC03 -.->|include| UC04
    UC04 -.->|extend| UC05
    UC06 -.->|include| UC03
```

---

## 3. Functional Decomposition Tree (Cây Phân Rã Chức Năng)

> Tất cả nút lá cấp 3 (`N.x.y`) tuân thủ **Atomicity Test** (1 động từ + 1 đối tượng, không gộp hành động bằng `"/"`, `"&"`, `"và"`).

### Subsystem 1: Core TCP Socket Server (`:9000`) & UDP Discovery (`:9001`) (16 atomic functions)
├── 1.1 Quản lý TCP Socket & Kết nối Persistent
│   ├── 1.1.1 Khởi tạo TCP socket lắng nghe trên cổng 9000
│   ├── 1.1.2 Chấp nhận kết nối TCP mới bằng luồng riêng
│   ├── 1.1.3 Đăng ký phiên Client kèm IP và cổng nguồn
│   ├── 1.1.4 Xử lý gói tin PING giữ kết nối liên tục
│   └── 1.1.5 Thu hồi socket khi Client ngắt kết nối
├── 1.2 Đóng gói & Bóc tách Frame 14-byte FEFO
│   ├── 1.2.1 Đọc chính xác 14 byte header từ luồng TCP
│   ├── 1.2.2 Kiểm tra mã định danh Magic FEFO và phiên bản
│   ├── 1.2.3 Đọc đủ số byte payload JSON theo trường Length
│   ├── 1.2.4 Giải mã chuỗi JSON UTF-8 thành lệnh nghiệp vụ
│   └── 1.2.5 Đóng gói phản hồi nhị phân kèm mã Seq tương ứng
├── 1.3 Điều phối Nghiệp vụ, Push & UDP Discovery
│   ├── 1.3.1 Ánh xạ mã lệnh TCP sang hàm core_services
│   ├── 1.3.2 Áp dụng kiểm soát lỗi giả lập và trạng thái Listener
│   ├── 1.3.3 Phát gói tin PUSH tới các phiên đang kết nối
│   └── 1.3.4 Trả lời gói tin UDP Discovery trên cổng 9001
└── 1.4 Ghi nhận Packet Hex Trace
    ├── 1.4.1 Trích xuất chuỗi byte Hex của header 14 byte
    └── 1.4.2 Lưu vết gói tin gồm IP cổng nguồn đích và RTT

### Subsystem 2: Cửa sổ Lệnh Server Tương tác (Terminal Console) (6 atomic functions)
├── 2.1 Quan sát Lưu lượng Mạng Thời gian thực
│   ├── 2.1.1 In nhật ký gói tin TCP kèm IP cổng nguồn đích lên Terminal
│   └── 2.1.2 In bảng danh sách Client đang kết nối qua lệnh clients
└── 2.2 Thao tác Quản trị Server từ Bàn phím
    ├── 2.2.1 Hiển thị trạng thái Server và IP LAN qua lệnh status
    ├── 2.2.2 Soi chi tiết Header Hex 14 byte qua lệnh packets
    ├── 2.2.3 Bật hoặc tạm dừng tiếp nhận Client qua lệnh pause và resume
    └── 2.2.4 Ngắt kết nối một Client cụ thể qua lệnh kick

### Subsystem 3: Loại bỏ `:8080`/Render & Chuẩn hóa Clients TCP Socket Thuần (14 atomic functions)
├── 3.1 Gỡ bỏ HTTP `:8080`, Render & Turso Cloud
│   ├── 3.1.1 Xóa bỏ cấu hình Render và kết nối Turso HTTP khỏi hệ thống
│   ├── 3.1.2 Loại bỏ toàn bộ HTTP Server cổng 8080 khỏi server và scripts
│   └── 3.1.3 Thiết lập cấu hình mặc định chỉ dùng SQLite cục bộ WAL
├── 3.2 Giao diện Concept A Nội bộ qua Cầu nối Socket Python (`desktop-exe/`)
│   ├── 3.2.1 Nạp giao diện Concept A cục bộ không qua HTTP trong Server App
│   ├── 3.2.2 Kết nối Server App tới cổng 9000 qua Python socket js_api
│   ├── 3.2.3 Khởi chạy song song Cửa sổ lệnh Server và Cửa sổ Concept A
│   ├── 3.2.4 Nạp giao diện Concept A cục bộ không qua HTTP trong Client App
│   ├── 3.2.5 Tự động dò tìm Server LAN qua UDP broadcast cổng 9001
│   └── 3.2.6 Kết nối Client App tới Server IP cổng 9000 qua Python socket
├── 3.3 Console Client, Stress Test & Android Socket (`:9000`)
│   ├── 3.3.1 Chuyển Console Client sang gửi Frame 14-byte tới cổng 9000
│   ├── 3.3.2 Chuyển Stress Test 20 luồng sang TCP thuần cổng 9000
│   ├── 3.3.3 Nạp giao diện Mobile nội bộ từ thư mục assets trên Android APK
│   ├── 3.3.4 Kết nối Android APK tới cổng 9000 qua Java Socket và UDP 9001
│   └── 3.3.5 Bổ sung Unit Test kiểm chứng Zero HTTP và Frame 14-byte TCP

### Subsystem 4: Giao diện Điều khiển Concept A — Packet Inspector & LAN Connect (8 atomic functions)
├── 4.1 Màn hình Giám sát Server Concept A (`DSK-01`)
│   ├── 4.1.1 Hiển thị KPI trạng thái TCP Socket Server cổng 9000 và UDP 9001
│   ├── 4.1.2 Hiển thị thông tin bắt gói tin Wireshark tcp.port == 9000
│   └── 4.1.3 Hiển thị bảng Client kèm IP và cổng nguồn TCP thực tế
├── 4.2 Trình Phân tích Gói tin Hex (`Packet Trace Inspector`)
│   ├── 4.2.1 Hiển thị luồng gói tin kèm loại REQ RES PUSH PING và Seq
│   ├── 4.2.2 Mở rộng xem chuỗi Hex 14 byte Header và Payload JSON
│   └── 4.2.3 Lọc gói tin theo loại Frame và thao tác nghiệp vụ
└── 4.3 Màn hình Cài đặt & Kết nối TCP LAN (`DSK-07`, `MOB-00`)
    ├── 4.3.1 Hiển thị cấu hình IP LAN cổng TCP 9000 và mã QR kết nối
    └── 4.3.2 Chuyển cầu nối Frontend từ fetch HTTP sang TCP Socket Bridge

───────────────────────────────────────
TỔNG KẾT PHÂN RÃ CHỨC NĂNG:
  Subsystem 1: Core TCP Server (:9000) & UDP (:9001)  — 16 functions
  Subsystem 2: Cửa sổ Lệnh Server Tương tác            —  6 functions
  Subsystem 3: Gỡ :8080/Render & Clients Socket thuần  — 14 functions
  Subsystem 4: Giao diện Điều khiển Concept A          —  8 functions
  ─────────────────────────────────────────────────────────────────
  TỔNG CỘNG:                                            44 atomic functions
```

---

## 4. Đặc tả Khung Gói tin & Sơ đồ Kiến trúc

### 4.1. Binary Packet Frame (`!4sBBII`, 14 bytes Header + N bytes JSON UTF-8)
- `Magic` (4B): `b"FEFO"` (`0x46 0x45 0x46 0x4F`)
- `Version` (1B): `0x01`
- `Type` (1B): `0x01=REQ`, `0x02=RES`, `0x03=PUSH`, `0x04=PING`, `0x05=PONG`
- `Seq` (4B uint32): Số thứ tự gói tin khớp Request–Response
- `Length` (4B uint32): Độ dài byte của JSON UTF-8 Payload theo sau

### 4.2. System Context Diagram (Zero HTTP / Zero Port 8080)
```mermaid
flowchart TB
    subgraph ServerHost ["Máy chủ LAN (PC Server)"]
        Terminal["Cửa sổ lệnh Server (Interactive Terminal)"]
        ServerUI["Giao diện Điều khiển Concept A (pywebview local -> socket :9000)"]
        TcpSrv["Core TCP Socket Server (0.0.0.0:9000)"]
        UdpSrv["UDP LAN Discovery (0.0.0.0:9001)"]
        Core["core_services.py -> models/*"]
        SQLite[("database/food_management.db (WAL + RLock)")]
    end

    subgraph LanClients ["Các Client trong mạng LAN"]
        Console["Console Client (tcp_client.py)"]
        Stress["Stress Test (20 Threads)"]
        DesktopApp["FEFO-Client (pywebview local -> Python Socket)"]
        AndroidApp["FEFO-Mobile.apk (assets WebView -> Java Socket)"]
    end

    Console -->|"TCP Frame 14B :9000"| TcpSrv
    Stress -->|"TCP Frame 14B :9000"| TcpSrv
    DesktopApp -->|"UDP Broadcast :9001"| UdpSrv
    DesktopApp -->|"TCP Frame 14B :9000"| TcpSrv
    AndroidApp -->|"UDP Broadcast :9001"| UdpSrv
    AndroidApp -->|"TCP Frame 14B :9000"| TcpSrv
    ServerUI -->|"TCP Frame 14B (127.0.0.1:9000)"| TcpSrv

    Terminal --> TcpSrv
    TcpSrv --> Core
    Core --> SQLite
```

---

## 5. Success Criteria (Tiêu chí Nghiệm thu)
- **SC-01**: Không còn bất kỳ tiến trình hay file nào chạy HTTP server trên cổng `8080` hoặc trỏ tới `onrender.com` / `turso.io`.
- **SC-02**: Chạy `run_server.bat` hoặc `0_MO_DEMO_BAO_CAO.bat` mở ra **Cửa sổ lệnh Server** (log real-time + nhập lệnh tương tác) VÀ **Giao diện Điều khiển Concept A**, chỉ lắng nghe `TCP 0.0.0.0:9000` và `UDP 0.0.0.0:9001`.
- **SC-03**: Chạy `tcp_client.py`, `client_desktop_app.py` và `stress_test_concurrency.py` đều kết nối TCP thuần tới `<IP>:9000` bằng Frame 14-byte `FEFO`, Stress Test 20 luồng pass 5/20 thành công, tồn cuối = `0.0`.
- **SC-04**: Wireshark lọc `tcp.port == 9000` bắt sạch sẽ các gói tin `FEFO` (`46 45 46 4F`) và JSON UTF-8 không dính HTTP.
- **SC-05**: Toàn bộ Unit Tests Python + Vitest Frontend + `vite build` pass 100%, và `code-reviewer` nghiệm thu sạch sẽ.
