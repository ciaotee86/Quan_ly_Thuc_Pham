# Tasks: Pure Python TCP Socket (:9000) + UDP Discovery (:9001) + Terminal Console & Concept A UI

**Feature**: `specs/002-dual-python-server-lan` | **Plan**: [plan.md](./plan.md) | **Spec**: [spec.md](./spec.md)

## Phase 0 & Phase 1: Core TCP Protocol, Server (:9000), UDP (:9001), Console & Cloud Removal (`backend-engineer`)

- [x] T001 `[1.2.1]`–`[1.2.5]`, `[1.4.1]` Create `tonghop/server/packet_protocol.py` with 14-byte Binary Frame Codec (`!4sBBII`: `FEFO`, version `1`, PacketType `REQ/RES/PUSH/PING/PONG`), `recv_exact()`, `encode_frame()`, `recv_frame()`, `format_header_hex()`, and reusable `TcpJsonClient` + `discover_lan_servers()` (UDP `:9001`).
- [x] T002 `[1.1.1]`–`[1.1.5]`, `[1.3.1]`–`[1.3.4]`, `[1.4.2]` Create `tonghop/server/tcp_socket_server.py` (Pure Python TCP Server `0.0.0.0:9000` + UDP Discovery `0.0.0.0:9001`), persistent socket loop, session registry, fault injection / runtime control, broadcast `PUSH`, raw Packet Hex Tracer, and Interactive Terminal Console (`[2.1.1]`–`[2.2.4]`: `status`, `clients`, `packets`, `hex`, `pause`, `resume`, `fault`, `date`, `snapshot`, `reset`, `kick`, `help`, `quit`).
- [x] T003 `[3.1.2]` Update `tonghop/server/tcp_server.py` as clean compatibility wrapper delegating to `tcp_socket_server.py` (zero HTTP server / zero port `8080`).
- [x] T004 `[3.1.1]`, `[3.1.3]` Remove `Quan_ly_Thuc_Pham/render.yaml`; clean Turso HTTP client out of `tonghop/server/database.py` and `tonghop/server/core_services.py` (local SQLite 3NF WAL + `RLock` only).
- [x] T005 `[3.3.1]` Update `tonghop/client/tcp_client.py` to connect directly via pure TCP Socket `:9000` (`packet_protocol.TcpJsonClient`, plus optional UDP `:9001` auto-discovery) and display Bytes, Hex Header & RTT.

## Phase 2: Concept A Frontend Bridge, Desktop Apps, Batch Scripts & Android Socket (`frontend-engineer`, `desktop-engineer`, `mobile-engineer`)

- [x] T006 `[4.1.1]`–`[4.3.2]` Update `tonghop/giaodiendukien/` (`protocol-contracts.ts`, `python-live-bridge.ts`, `simulated-server-node.ts`, `app-role-mode.ts`, `DashboardServerScreen.tsx`, `SettingsScreen.tsx`, `PairingQrCode.tsx`, `ConnectServerScreen.tsx`, `app.css`, `vite.config.ts` `base: './'`) for native TCP Socket bridge (`window.pywebview.api` / `window.AndroidBridge` + `window.__onTcpPush`), Concept A Packet Hex Inspector (`TCP :9000`, `UDP :9001`, `tcp.port == 9000`), zero `8080`/Render/Turso labels, and build bundles into `tonghop/client/`.
- [x] T007 `[3.2.1]`–`[3.2.6]` Update `tonghop/desktop-exe/server_desktop_app.py` and `tonghop/desktop-exe/client_desktop_app.py` to load local Concept A UI inside `pywebview` (inline local HTML/JS/CSS — ZERO HTTP server), connect via Python `socket.socket()` to `:9000` (with UDP `:9001` discovery), and update `.bat` files (`run_server.bat`, `0_MO_DEMO_BAO_CAO.bat`, `2_CHAY_CLIENT_CONSOLE.bat`, `MO_FIREWALL_LAN_9000.bat`, `9_DUNG_VA_DON_DEP_HE_THONG.bat`).
- [x] T008 `[3.3.3]`, `[3.3.4]` Update `tonghop/android-app/app/src/main/java/com/thaybuamaoson/fefomobile/MainActivity.java` and `ExpiryCheckReceiver.java` to load local `assets/mobile/index.html` and communicate over `java.net.Socket` (`:9000`, 14B Binary Frame) + `DatagramSocket` UDP Discovery (`:9001`), copy built mobile bundle to `assets/mobile/`.

## Phase 3: Verification, Stress Test & Code Audit (`qa-test-engineer`, `code-reviewer`)

- [x] T009 `[3.3.2]`, `[3.3.5]` Update `tonghop/tests/stress_test_concurrency.py` to hit TCP `:9000` (20 threads via `TcpJsonClient`), update `tonghop/tests/test_architecture_and_models.py` (enforce Zero HTTP/`:8080`/Render/Turso + 4-layer separation), create `tonghop/tests/test_tcp_protocol_and_server.py`, and run all Python + Vitest suites.
- [x] T010 Read-only audit via `code-reviewer` + update `Quan_ly_Thuc_Pham/README.md` + `speckit-converge` check.
