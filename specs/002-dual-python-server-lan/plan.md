---
status: APPROVED
version: 2.0.0
selected_tech_stack: "Pure Python TCP Socket Server (:9000) + UDP Discovery (:9001) + Local Concept A Bridge (Zero HTTP :8080)"
selected_ui_concept: "Concept A: Maison FEFO Telemetry — Packet Inspector"
last_updated: "2026-12-02"
---

# Implementation Plan — Pure Python TCP Socket (:9000) + Interactive Console + Concept A UI

**Version**: 2.0.0 | **Date**: 2026-12-02 | **Status**: APPROVED  
**Related**: [spec.md](./spec.md) | [constitution.md](../../.specify/memory/constitution.md)

---

## 0. Tổng quan dự án (Executive Summary)

| Thông tin | Giá trị |
|:---|:---|
| **Kiến trúc đã duyệt** | 100% Pure Python TCP Socket Client–Server LAN (bỏ hẳn `localhost:8080`, bỏ hẳn Render & Turso) |
| **Kênh Mạng** | `TCP 0.0.0.0:9000` (Binary 14-byte Frame `FEFO` + JSON UTF-8) + `UDP 0.0.0.0:9001` (LAN Auto-Discovery) |
| **Vận hành Server** | Song song **Cửa sổ lệnh Server** (quan sát & gõ lệnh trực tiếp) + **Giao diện điều khiển Concept A** |
| **Cơ chế UI không HTTP** | `pywebview` nạp HTML/JS Concept A từ ổ đĩa nội bộ + `window.pywebview.api` gọi `socket.socket()` tới `:9000`; Android nạp `android_asset/` + `AndroidBridge` gọi `java.net.Socket` tới `:9000` |
| **Tổng số chức năng** | **44 atomic functions** (0 chưa phân bổ) |

```mermaid
flowchart LR
    P0["P0: Packet Codec & Core TCP Server (:9000 + UDP :9001 + Terminal Console)"] --> P1["P1: Gỡ Render/Turso/8080 & Nâng cấp Console/Stress TCP :9000"]
    P1 --> P2["P2: Frontend Concept A Socket Bridge + Desktop EXE + Android APK"]
    P2 --> P3["P3: QA Integration Tests + Code Review Audit"]
```

---

## 1. Technical Baseline & Dependency Lock

| Thành phần | Công nghệ / Thư viện | Chuẩn | Trạng thái | Ràng buộc |
|---|---|---|---|---|
| **Core TCP Server & UDP** | Python 3.10+ stdlib (`socket`, `threading`, `struct`, `json`, `sqlite3`, `select`, `queue`) | Stdlib only | `Required` | Không `pip install` thư viện ngoài cho `server/` |
| **Desktop Wrapper** | `pywebview` + `socket` | Đã cài sẵn | `Required` | Nạp HTML/JS nội bộ (inline hoặc file path), CẤM chạy HTTP server `:8080` |
| **Frontend UI** | React + Vite + TypeScript (`tonghop/giaodiendukien/`) | Hiện có | `Required` | Build ra `tonghop/client/` và copy bản mobile vào `android-app/.../assets/mobile/` |
| **Android App** | Java `java.net.Socket` + `DatagramSocket` + `WebView` | JDK 21 / Android | `Required` | Kết nối trực tiếp TCP `:9000` & UDP `:9001` |
| **Prohibited** | `render.yaml`, `onrender.com`, `TURSO_*`, HTTP port `8080` | Any | `Prohibited` | CẤM giữ cổng `8080` hoặc endpoint Render/Turso |

---

## 2. UI Concept Đã Chọn & Wireframe Cập nhật

- **Selected UI Concept**: **Concept A — "Maison FEFO Telemetry — Packet Inspector"** (Warm Ivory `#F5F1E8`, Deep Emerald Velvet `#082421`, Champagne Gold `#C99F49`, Console Dark `#081B19`, Font `'Playfair Display'` + `'Be Vietnam Pro'` + `'JetBrains Mono'`).

### Wireframe `DSK-01` (Concept A — Pure TCP :9000 + Packet Hex Inspector)
```text
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ [Logo] Maison FEFO · Trung tâm Điều phối TCP Socket Server (Concept A)                   │
│        TCP Socket: <IP_LAN>:9000 (0.0.0.0:9000) | UDP Discovery: :9001 | Wireshark: tcp.port == 9000 │
│        [ ■ Tạm dừng TCP :9000 ]   [ 🖥 Mở Client App ]                                   │
├────────────────────┬────────────────────┬────────────────────┬───────────────────────────┤
│ KPI 1: TCP SOCKET  │ KPI 2: UDP LAN     │ KPI 3: CLIENTS     │ KPI 4: CSDL & GÓI TIN     │
│ ● Listening :9000  │ ● Discovery :9001  │   3 thiết bị       │ SQLite 3NF (WAL Local)    │
│ Frame: FEFO 14B    │ Auto-Find Ready    │ (Console+PC+APK)   │ Connected · 142 gói TCP   │
├────────────────────┴────────────────────┴────────────────────┴───────────────────────────┤
│ ┌─ TRÁI: CLIENT KẾT NỐI & QR :9000 ────────┐ ┌─ PHẢI: PACKET TRACE INSPECTOR (:9000) ──┐ │
│ │ [QR CODE]  LAN: 192.168.1.10:9000        │ │ Filter: [Tất cả] [REQ/RES] [PUSH] [Lỗi] │ │
│ │ PIN: 4829  | UDP Auto-Discovery: :9001   │ │ Wireshark: tcp.port == 9000  [Copy]     │ │
│ ├──────────────────────────────────────────┤ ├─────────────────────────────────────────┤ │
│ │ Thiết bị       | Nguồn IP:Port | Trạng thái│ │ [REQ #42] 192.168.1.24:51422 -> :9000   │ │
│ │ Server Console | 127.0.0.1:5101| Connected │ │   Action: USE_FOOD | 112 B | 4ms | OK   │ │
│ │ Console Client | 192.168.1.15:.| Connected │ │   Hex Header (14B):                     │ │
│ │ Android APK    | 192.168.1.24:.| Connected │ │     46 45 46 4F 01 01 00 00 00 2A 00... │ │
│ └──────────────────────────────────────────┘ │   Payload: {"item_id":1,"qty":1...}     │ │
│                                              └─────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Lộ trình Triển khai & Phân công Subagents

- **Phase 0 (`backend-engineer`)**:
  - `tonghop/server/packet_protocol.py`: Binary 14-byte Frame Codec (`FEFO`), `recv_exact()`, `encode_frame()`, `recv_frame()`, `format_header_hex()`, plus reusable `TcpJsonClient` helper for persistent/one-shot TCP `:9000` & UDP `:9001` discovery.
  - `tonghop/server/tcp_socket_server.py`: Pure TCP Socket Server (`0.0.0.0:9000`) + UDP Discovery (`0.0.0.0:9001`) + Packet Hex Tracer + Persistent Session Manager + Interactive Terminal Console (`status`, `clients`, `packets`, `hex`, `pause`, `resume`, `fault`, `date`, `snapshot`, `reset`, `kick`, `help`, `quit`).
  - `tonghop/server/tcp_server.py`: Compatibility wrapper invoking `tcp_socket_server.py` (NO HTTP server).
- **Phase 1 (`backend-engineer`)**:
  - Xóa `Quan_ly_Thuc_Pham/render.yaml`.
  - Làm sạch `tonghop/server/database.py` & `tonghop/server/core_services.py` (gỡ Turso HTTP, chỉ SQLite 3NF WAL + `RLock`).
  - Cập nhật `tonghop/client/tcp_client.py` (dùng `TcpJsonClient` tới `:9000` + tự dò UDP `:9001`, hiển thị Bytes, Header Hex & RTT).
- **Phase 2 (`frontend-engineer`, `desktop-engineer`, `mobile-engineer`)**:
  - `frontend-engineer`: Cập nhật `giaodiendukien/` (`protocol-contracts.ts`, `python-live-bridge.ts`, `simulated-server-node.ts`, `DashboardServerScreen.tsx`, `SettingsScreen.tsx`, `PairingQrCode.tsx`, `ConnectServerScreen.tsx`, `app.css`) để hỗ trợ **TCP Bridge (`window.pywebview.api` / `window.AndroidBridge` + `window.__onTcpPush`)**, bỏ nhãn `8080`/Render/Turso, hiển thị **Header Hex 14B**, `TCP :9000` + `UDP :9001`, `tcp.port == 9000`, `vite build` với `base: './'`.
  - `desktop-engineer`: Cập nhật `server_desktop_app.py` (vừa khởi chạy Server `:9000`+`:9001` và cửa sổ console/terminal khi chạy trực tiếp hoặc qua `.bat`, vừa mở **Concept A Control UI** trong `pywebview` bằng HTML/JS nội bộ inlined — **0 cổng HTTP**, nối `127.0.0.1:9000` qua Python `socket`), cập nhật `client_desktop_app.py` (nạp Concept A Client UI nội bộ, UDP `:9001` auto-discovery, Python `socket` tới `<IP_LAN>:9000`), và cập nhật toàn bộ `.bat` scripts (`run_server.bat`, `0_MO_DEMO_BAO_CAO.bat`, `MO_FIREWALL_LAN_9000.bat`, `9_DUNG_VA_DON_DEP_HE_THONG.bat`).
  - `mobile-engineer`: Cập nhật `MainActivity.java` & `ExpiryCheckReceiver.java` (loại bỏ Render/HTTP `:8080`, load UI từ `assets/mobile/`, thêm `java.net.Socket` `:9000` Frame 14B + `DatagramSocket` UDP `:9001` discovery + `AndroidBridge` + push handler), copy built mobile assets vào `android-app/app/src/main/assets/mobile/`.
- **Phase 3 (`qa-test-engineer`, `code-reviewer`)**:
  - `qa-test-engineer`: Cập nhật `stress_test_concurrency.py` (bắn 20 luồng TCP Frame 14B tới `:9000`), cập nhật `test_architecture_and_models.py` (chứng minh Zero HTTP/`:8080`/Render/Turso, 4-layer separation), tạo `test_tcp_protocol_and_server.py` (fragmentation, coalescing, PING/PONG, PUSH, UDP discovery), chạy toàn bộ Python tests + Vitest.
  - `code-reviewer`: Audit read-only toàn bộ codebase mới.

---

## 4. Ma trận Đối soát Chức năng (44/44 Atomic Functions)

| Atomic ID | File / Module | Phase | Subagent |
|:---|:---|:---|:---|
| 1.1.1–1.1.5 | `tonghop/server/tcp_socket_server.py` | P0 | `backend-engineer` |
| 1.2.1–1.2.5, 1.4.1 | `tonghop/server/packet_protocol.py` | P0 | `backend-engineer` |
| 1.3.1–1.3.4, 1.4.2 | `tonghop/server/tcp_socket_server.py` | P0 | `backend-engineer` |
| 2.1.1–2.2.4 | `tonghop/server/tcp_socket_server.py` | P0 | `backend-engineer` |
| 3.1.1–3.1.3 | `render.yaml`, `database.py`, `core_services.py`, `*.bat` | P1 | `backend-engineer` |
| 3.2.1–3.2.6 | `desktop-exe/server_desktop_app.py`, `client_desktop_app.py` | P2 | `desktop-engineer` |
| 3.3.1 | `tonghop/client/tcp_client.py` | P1 | `backend-engineer` |
| 3.3.2 | `tonghop/tests/stress_test_concurrency.py` | P3 | `qa-test-engineer` |
| 3.3.3–3.3.4 | `tonghop/android-app/.../MainActivity.java`, `ExpiryCheckReceiver.java` | P2 | `mobile-engineer` |
| 3.3.5 | `tonghop/tests/test_architecture_and_models.py`, `test_tcp_protocol_and_server.py` | P3 | `qa-test-engineer` |
| 4.1.1–4.3.2 | `tonghop/giaodiendukien/...` -> `tonghop/client/` | P2 | `frontend-engineer` |

**Số chức năng chưa phân bổ**: **0**.
