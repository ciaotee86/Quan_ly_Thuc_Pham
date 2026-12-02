<!-- Sync Impact Report: v2.1.0 constitution updated per user confirmation: Drop localhost:8080 HTTP completely -> 100% Pure Python TCP Socket (:9000) + UDP LAN Discovery (:9001) + Interactive Terminal Console + Concept A Local Control UI -->

# Project Constitution: Hệ Thống Quản Lý Thực Phẩm Gia Đình FEFO (Pure Python TCP Socket Client–Server LAN)

**Version**: 2.1.0  
**Ratification Date**: 2026-11-11  
**Last Amended Date**: 2026-12-02  

## Core Governance Principles

### Principle I: 100% Pure Python TCP Socket Architecture (Zero HTTP / Zero Port 8080 / Zero Render)
Hệ thống PHẢI vận hành hoàn toàn theo chuẩn **Lập trình mạng Client–Server bằng TCP Socket thuần** dùng **100% thư viện chuẩn Python**:
- **Core TCP Socket Server (`tonghop/server/tcp_socket_server.py`)**: Lắng nghe TCP Socket thuần (`AF_INET`, `SOCK_STREAM`) trên `0.0.0.0:9000`, giữ kết nối liên tục (persistent socket), giao tiếp bằng **Binary Packet Frame 14-byte (`FEFO` Magic + Version + PacketType + Seq + Length) + JSON UTF-8 Payload**.
- **UDP LAN Auto-Discovery (`0.0.0.0:9001`)**: Kênh `SOCK_DGRAM` nhẹ đi kèm trên Server để Client trong mạng LAN gửi broadcast tìm ra `<IP_LAN>:9000` tự động.
- **Zero HTTP / Zero Port 8080 / Zero Cloud Render**: Không chạy bất kỳ HTTP Web Server (`:8080`), REST API server, Render Cloud (`onrender.com`), hay Turso HTTP nào. Toàn bộ lưu lượng mạng giữa Server và mọi Client đều là TCP Socket thuần trên cổng `9000` (dễ dàng bắt và phân tích 100% bằng Wireshark filter `tcp.port == 9000`).

### Principle II: Dual Operation Mode for Server (Terminal Console + Concept A Control UI)
- **Interactive Server Terminal Console**: Chạy `python server/tcp_socket_server.py` (hoặc `run_server.bat`) mở cửa sổ lệnh trực tiếp để in log gói tin thời gian thực (`src_ip:src_port -> dst_ip:9000`, `Type`, `Seq`, `Bytes`, `Hex Header`) và nhận lệnh thao tác trực tiếp từ bàn phím (`status`, `clients`, `packets`, `hex`, `pause`, `resume`, `fault`, `date`, `snapshot`, `reset`, `kick`).
- **Concept A Control UI (`desktop-exe/server_desktop_app.py`)**: Nạp giao diện điều khiển **Maison FEFO (Concept A)** trực tiếp từ tài nguyên tĩnh cục bộ trong `pywebview` (0 cổng HTTP) và giao tiếp với Server qua Python `socket.socket()` nối tới `127.0.0.1:9000` (`js_api` + push callback).

### Principle III: Strict 4-Layer Server Isolation & SQLite ACID Integrity
Chỉ duy nhất `tcp_socket_server.py` (`:9000`) được gọi tầng nghiệp vụ & CSDL:
`Clients (Console / Stress / Desktop EXE / Android APK)` ⇄ `TCP Socket (:9000)` → `server/core_services.py` → `server/models/*` → `server/database.py` → `database/food_management.db` (SQLite 3NF WAL + `RLock`).
`server/database.py` chỉ sở hữu kết nối SQLite cục bộ, WAL mode, transaction và `RLock`. `tcp_socket_server.py` và `core_services.py` không chứa SQL thô hay import `sqlite3`.

### Principle IV: Client Honesty & Native Socket Transport
- `client/tcp_client.py` và `tests/stress_test_concurrency.py`: Kết nối TCP Socket thuần tới `<IP>:9000` qua `packet_protocol.py` (14-byte Frame).
- `desktop-exe/client_desktop_app.py`: Nạp UI Concept A nội bộ qua `pywebview`, giao tiếp qua Python `socket.socket()` tới `<IP_LAN>:9000` (tìm qua UDP `:9001` hoặc nhập tay IP:9000).
- `android-app/MainActivity.java`: Nạp Mobile UI từ `android_asset/`, giao tiếp qua `java.net.Socket(<IP_LAN>, 9000)` + UDP Discovery `:9001`.

### Principle V: Mandatory Role Separation & Verification Gates
Thực thi theo pha `tasks.md` với subagents chuyên trách (`backend-engineer`, `frontend-engineer`, `desktop-engineer`, `mobile-engineer`, `qa-test-engineer`, `code-reviewer`). Main Agent không tự viết cả production code và test files trên task lớn.

## Governance & Amendment Policy
- **Amendments**: Baseline đã được người dùng duyệt theo lựa chọn **Bỏ hẳn `:8080` + Cửa sổ lệnh Server + Giao diện Concept A**.
- **Compliance**: Đối soát 100% ở pha `speckit-converge`.
