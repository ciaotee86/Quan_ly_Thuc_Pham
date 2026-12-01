# Hệ Thống Quản Lý Thực Phẩm Gia Đình & Gợi Ý Tiêu Thụ FEFO (Client–Server)

> **Môn học**: Lập Trình Mạng — GVHD: **TS. Đặng Hùng Vĩ** (ĐH Kiến trúc Đà Nẵng)  
> **Nhóm thực hiện**: **Nhóm Thầy Bùa Mao Sơn** (Nguyễn Việt Quang, Trần Lê Quốc Thịnh, Nguyễn Thiện Quân, Nguyễn Hữu Nhân, Lê Bạch Tấn Khang)  
> **Đề tài**: Hệ thống quản lý thực phẩm gia đình theo nguyên tắc **FEFO** (*First Expired, First Out*) với kiến trúc **Client–Server TCP Socket thuần Python**, CSDL **SQLite 3NF (WAL + RLock ACID)**, đồng bộ đa thiết bị **Realtime SSE**, hỗ trợ **Cloud Turso (Hrana HTTP v2)**, **AI Vision Scan**, **Desktop EXE** và **Android APK**.

---

## 🚀 Chạy Nhanh 1-Click Trên Windows (`tonghop/`)

Chỉ cần **Python 3.10+** (100% thư viện chuẩn Python, không cần `pip install` thư viện ngoài):

0. **[`tonghop/0_MO_DEMO_BAO_CAO.bat`](./tonghop/0_MO_DEMO_BAO_CAO.bat)** *(Khuyên dùng khi thuyết trình)* — Tự động bật Máy chủ TCP cổng `8080` (nếu chưa chạy) và mở đủ 3 giao diện: **Server Console** (`/server`), **Web Client PC** (`/`) và **Mobile Client** (`/mobile/`).
1. **[`tonghop/run_server.bat`](./tonghop/run_server.bat)** — Khởi động Máy chủ TCP Socket đa luồng tại cổng **`8080`** (hiển thị URL LAN/Wi-Fi cho PC và điện thoại).
2. **[`tonghop/2_CHAY_CLIENT_CONSOLE.bat`](./tonghop/2_CHAY_CLIENT_CONSOLE.bat)** — Chạy Python TCP Socket Console Client (đo độ trễ **RTT** từng request).
3. **[`tonghop/4_KIEM_THU_TRANH_CHAP.bat`](./tonghop/4_KIEM_THU_TRANH_CHAP.bat)** — Chạy Stress Test tranh chấp **20 luồng Client TCP đồng thời** (`threading.Barrier(20)`) chứng minh chống Race Condition & âm kho.
4. **[`tonghop/5_CHAY_UNIT_TEST_KIEN_TRUC.bat`](./tonghop/5_CHAY_UNIT_TEST_KIEN_TRUC.bat)** — Chạy bộ kiểm thử tự động kiến trúc 4 tầng, CSDL, Model OOP và API.
5. **[`tonghop/MO_FIREWALL_LAN_8080.bat`](./tonghop/MO_FIREWALL_LAN_8080.bat)** *(Chạy với quyền Admin nếu điện thoại không vào được LAN)* — Mở Windows Firewall cho cổng TCP `8080`.
6. **[`tonghop/9_DUNG_VA_DON_DEP_HE_THONG.bat`](./tonghop/9_DUNG_VA_DON_DEP_HE_THONG.bat)** — Dừng toàn bộ tiến trình đang giữ cổng `8080` và dọn cache tạm.

### Chạy bằng Terminal (từ thư mục `tonghop/`)

```powershell
cd tonghop

# 1. Khởi động Máy chủ TCP Socket (cổng 8080)
python server/tcp_server.py

# 2. Mở Web / Mobile trên trình duyệt:
#    - Desktop Server Console: http://localhost:8080/
#    - Mobile Web / PWA:       http://localhost:8080/mobile/

# 3. Chạy Console Client (hỗ trợ kết nối LAN qua --host)
python client/tcp_client.py
python client/tcp_client.py --host 192.168.1.10 --port 8080

# 4. Chạy Stress Test 20 luồng đồng thời (khi Server đang chạy)
python tests/stress_test_concurrency.py

# 5. Chạy bộ kiểm thử tự động kiến trúc & Model
python -m unittest tests/test_architecture_and_models.py -v
```

---

## 📱 Ứng Dụng Đa Nền Tảng & Triển Khai Cloud

- **Android Mobile App (`tonghop/android-app/`)**:
  - Tệp cài đặt sẵn: [`tonghop/android-app/FEFO-Mobile.apk`](./tonghop/android-app/FEFO-Mobile.apk).
  - Hỗ trợ kết nối Server LAN hoặc Render HTTPS, chụp ảnh/chọn hóa đơn gửi lên `POST /api/ai/scan`, thông báo nhắc hạn dùng (`ExpiryCheckReceiver`).
- **Desktop Windows Wrapper (`tonghop/desktop-exe/`)**:
  - [`server_desktop_app.py`](./tonghop/desktop-exe/server_desktop_app.py) & [`client_desktop_app.py`](./tonghop/desktop-exe/client_desktop_app.py) đóng gói giao diện Server/Client riêng biệt cho Windows.
- **Triển Khai Cloud (Render.com + Turso SQLite)**:
  - Cấu hình sẵn tại [`render.yaml`](./render.yaml) (`rootDir: tonghop`, `startCommand: python server/tcp_server.py`, `healthCheckPath: /api/status`).
  - Hỗ trợ biến môi trường `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN` (Hrana HTTP v2 thuần Python) và `GEMINI_API_KEY` (cho `/api/ai/scan`).

---

## 🏗️ Kiến Trúc & Cấu Trúc Thư Mục

Backend tuân thủ **kiến trúc 4 tầng tách biệt**:  
`Client (Web / Mobile / Console / APK)` ⇄ `server/tcp_server.py (Controller & SSE)` → `server/core_services.py (Service Facade)` → `server/models/* (Domain Models OOP)` → `server/database.py (SQLite WAL + RLock / Turso Hrana)`

```text
Quan_ly_Thuc_Pham/
├── README.md                              # Tài liệu tổng quan dự án (file này)
├── .gitignore                             # Quy tắc bỏ qua cache Python, node_modules, *.db runtime
├── render.yaml                            # Cấu hình deploy tự động lên Render.com
└── tonghop/                               # Gói tích hợp hoàn chỉnh toàn hệ thống
    ├── 0_MO_DEMO_BAO_CAO.bat              # 1-Click bật Server + mở các giao diện demo
    ├── run_server.bat                     # Khởi động TCP Socket Server (Port 8080)
    ├── 2_CHAY_CLIENT_CONSOLE.bat          # Chạy Console Client (đo RTT)
    ├── 4_KIEM_THU_TRANH_CHAP.bat          # Stress Test 20 luồng đồng thời
    ├── 5_CHAY_UNIT_TEST_KIEN_TRUC.bat     # Chạy Unit Test kiến trúc & Model
    ├── MO_FIREWALL_LAN_8080.bat           # Mở Firewall cổng 8080 cho LAN
    ├── 9_DUNG_VA_DON_DEP_HE_THONG.bat     # Dừng tiến trình & dọn dẹp hệ thống
    ├── requirements.txt                   # Không yêu cầu thư viện pip ngoài
    │
    ├── server/                            # BACKEND PYTHON THUẦN
    │   ├── tcp_server.py                  # TCP Socket Server đa luồng, HTTP/1.1, Static Web, APIs & SSE
    │   ├── core_services.py               # Service Facade điều phối nghiệp vụ
    │   ├── database.py                    # SQLite WAL, RLock, ACID, Snapshot, Quick Reset & Turso Hrana
    │   ├── ai_vision.py                   # Dịch vụ nhận diện ảnh/hóa đơn thực phẩm qua Gemini Vision
    │   └── models/                        # Domain Models OOP
    │       ├── system_config_model.py     # Cấu hình hệ thống, ngày giả lập, Snapshot & Quick Reset
    │       ├── catalog_model.py           # Quản lý danh mục loại, đơn vị, vị trí bảo quản
    │       ├── food_inventory_model.py    # FEFO 3 cấp + FIFO, Cảnh báo 4 cấp, Đi chợ 3 quầy, Audit Log
    │       └── recipe_model.py            # Gợi ý món ăn Match Score (+30% cận hạn, bỏ qua gia vị cơ bản)
    │
    ├── database/                          # CƠ SỞ DỮ LIỆU SQLITE 3NF
    │   ├── schema.sql                     # 8 bảng (6 bảng 3NF + cấu hình/công thức), 5 Index, 2 View
    │   └── seed_data.sql                  # Dữ liệu mẫu khởi tạo
    │
    ├── client/                            # GIAO DIỆN WEB/PWA ĐÃ BUILD & CONSOLE CLIENT
    │   ├── index.html & assets/           # Web Desktop Server Console (build từ React/Vite)
    │   ├── mobile/                        # Web Mobile Client / PWA (build từ React/Vite)
    │   ├── manifest.webmanifest           # Cấu hình PWA cài đặt trên điện thoại
    │   └── tcp_client.py                  # Client Console TCP Socket thuần + đo RTT
    │
    ├── android-app/                       # Mã nguồn Android (Java/Gradle) & FEFO-Mobile.apk
    ├── desktop-exe/                       # Ứng dụng Desktop Windows (server_desktop_app.py, client_desktop_app.py)
    ├── giaodiendukien/                    # Mã nguồn gốc React + Vite + TypeScript (Desktop, Mobile, Shared-Sim)
    ├── tests/                             # Kiểm thử tự động (test_architecture_and_models.py, stress_test_concurrency.py)
    └── Documents/                         # Báo cáo đồ án, Bộ 7 tài liệu công việc, Sơ đồ SSE & Thiết kế Figma
```

---

## 🔌 Danh Sách REST APIs & Kênh Realtime SSE (Port `8080`)

| Method | Endpoint | Chức năng |
|---|---|---|
| `GET` | `/`, `/mobile/` | Phục vụ giao diện Web Desktop Server & Mobile PWA từ `tonghop/client/` |
| `GET` | `/api/events` | Kênh **Realtime SSE** đồng bộ tức thời (`data_version`, `server_trace`, sự kiện kho) |
| `GET` | `/api/sync-state` | Kiểm tra trạng thái đồng bộ & `data_version` để tự động đối soát (auto-reconcile) |
| `GET` | `/api/status` | Kiểm tra sức khỏe Server, ngày giả lập, danh sách client đang kết nối |
| `GET` | `/api/catalogs` | Lấy danh mục ngành hàng, đơn vị tính, vị trí bảo quản, thực phẩm |
| `GET` | `/api/fefo` | Xếp hạng ưu tiên tiêu thụ FEFO (3 cấp + hòa hạn FIFO/tồn thấp) |
| `GET` | `/api/inventory` | Danh sách tồn kho thực tế (hỗ trợ tìm kiếm, lọc danh mục, vị trí) |
| `GET` | `/api/alerts` | Cảnh báo 4 cấp: Hết hạn, Cận hạn (`⏳`), An toàn, Cạn kho (`min_threshold`) |
| `GET` | `/api/shopping-list` | Danh sách đi chợ thông minh gom theo **3 quầy siêu thị** |
| `GET` | `/api/recipes` & `/api/recipes/suggest` | Danh sách công thức & Gợi ý món ăn theo **Match Score (+30% cận hạn)** |
| `GET` | `/api/audit-log` | Nhật ký biến động kho bất biến (Audit Trail) |
| `POST` | `/api/food/add` | Nhập mới lô thực phẩm |
| `POST` | `/api/food/update` | Cập nhật thông tin lô thực phẩm (vị trí, HSD, ngưỡng, ghi chú) |
| `POST` | `/api/food/use` | Xuất dùng thực phẩm nguyên tử (ACID + `RLock`, chống âm kho) |
| `POST` | `/api/food/adjust` | Điều chỉnh / kiểm kê lại số lượng tồn |
| `POST` | `/api/food/delete` | Xóa mềm / tiêu hủy lô hết hạn (bảo toàn Audit Trail) |
| `POST` | `/api/ai/scan` | Phân tích ảnh thực phẩm / hóa đơn bằng Gemini Vision |
| `POST` | `/api/catalogs/{category\|unit\|location}/{save\|delete}` | Thêm / sửa / xóa danh mục loại, đơn vị, vị trí |
| `POST` | `/api/recipes/{save\|delete}` | Thêm / sửa / xóa công thức món ăn |
| `POST` | `/api/simulation/date` | Đổi ngày giả lập hệ thống để kiểm thử nhảy hạn |
| `POST` | `/api/system/config`, `/api/system/runtime-control`, `/api/system/disconnect-client` | Cấu hình hệ thống, điều khiển mô phỏng & ngắt kết nối client |
| `POST` | `/api/system/snapshot` & `/api/system/reset` | Sao lưu CSDL (Online Backup API) & Khôi phục dữ liệu mẫu (**Quick Reset**) |

---

## 🎨 Giao Diện Mã Nguồn (`tonghop/giaodiendukien/`) & Thiết Kế Figma (`tonghop/Documents/figma/`)

- **Mã nguồn Frontend React + Vite + TypeScript**: Xem hướng dẫn chi tiết tại [`tonghop/giaodiendukien/README.md`](./tonghop/giaodiendukien/README.md).
- **Figma & Wireframes**: Lưu tại [`tonghop/Documents/figma/`](./tonghop/Documents/figma/) (gồm file `.fig`, bộ vector SVG và trình xem [`figma_canvas_viewer.html`](./tonghop/Documents/figma/figma_canvas_viewer.html)).
- **Báo cáo & Hồ sơ công việc**: Lưu tại [`tonghop/Documents/`](./tonghop/Documents/) (`Bao_Cao_Phan_Tich_He_Thong_Quan_Ly_Thuc_Pham_FEFO.docx`, `TaiLieuCongViec/`, `diagrams/`).
