# Hệ Thống Quản Lý Thực Phẩm Gia Đình & Gợi Ý Tiêu Thụ FEFO (Client–Server)

> **Môn học**: Lập Trình Mạng — GVHD: **TS. Đặng Hùng Vĩ** (ĐH Kiến trúc Đà Nẵng)  
> **Nhóm thực hiện**: **Nhóm Thầy Bùa Mao Sơn** (Nguyễn Việt Quang, Trần Lê Quốc Thịnh, Nguyễn Thiện Quân, Nguyễn Hữu Nhân, Lê Bạch Tấn Khang)  
> **Đề tài**: Xây dựng hệ thống quản lý thực phẩm gia đình theo nguyên tắc **FEFO** (*First Expired, First Out*) với kiến trúc **Client–Server TCP Socket thuần Python**, CSDL **SQLite 3NF (WAL + RLock ACID)** và đồng bộ đa thiết bị **Realtime SSE**.

---

## 🚀 Chạy Nhanh 1-Click Trên Windows (Phục Vụ Demo / Báo Cáo)

Chỉ cần **Python 3.10+** (không cần cài thư viện ngoài cho toàn bộ hệ thống Client–Server):

0. **`0_MO_DEMO_BAO_CAO.bat`** *(Khuyên dùng khi thuyết trình)* — 1-Click tự bật Máy chủ TCP cổng `8080` (nếu chưa chạy) và mở ngay đủ 3 giao diện: **Server Console** (`/server`), **Web Client PC** (`/`) và **Mobile Client** (`/mobile/`).
1. **`run_server.bat`** — Chỉ khởi động Máy chủ TCP Socket đa luồng tại cổng **`8080`** (tự hiển thị địa chỉ Server Console, Web Client PC và Mobile PWA qua Wi-Fi/LAN).
2. **`2_CHAY_CLIENT_CONSOLE.bat`** — Chạy Python TCP Socket Console Client (đo độ trễ mạng **RTT** từng request, đầy đủ 9 chức năng FEFO, tồn kho, cảnh báo, xuất dùng, đổi ngày, Audit Log, gợi ý món ăn, đi chợ 3 quầy, Quick Reset).
3. **`4_KIEM_THU_TRANH_CHAP.bat`** — Chạy kịch bản Stress Test tranh chấp **20 luồng Client TCP đồng thời** (`threading.Barrier(20)`) chứng minh chống Race Condition & chống âm kho 100%.
4. **`5_CHAY_UNIT_TEST_KIEN_TRUC.bat`** — Chạy bộ **17 bài kiểm thử tự động** xác minh kiến trúc 4 tầng, CSDL, Model, API, Static Web và Quick Reset.
5. **`MO_FIREWALL_LAN_8080.bat`** *(Chạy 1 lần với quyền Admin nếu điện thoại không vào được LAN)* — Mở quy tắc Windows Firewall cho cổng TCP `8080`.
6. **`9_DUNG_VA_DON_DEP_HE_THONG.bat`** — Dừng toàn bộ tiến trình đang giữ cổng `8080` và dọn sạch cache tạm.

### Hoặc chạy bằng Terminal

```powershell
# 1. Khởi động Máy chủ TCP Socket (cổng 8080)
python server/tcp_server.py

# 2. Mở Web Client trên trình duyệt: http://localhost:8080/

# 3. Chạy Console Client (hỗ trợ kết nối máy chủ trong mạng LAN qua --host)
python client/tcp_client.py
python client/tcp_client.py --host 192.168.1.10 --port 8080

# 4. Chạy Stress Test 20 luồng đồng thời (khi Server đang chạy)
python tests/stress_test_concurrency.py

# 5. Chạy bộ kiểm thử tự động kiến trúc & Model
python -m unittest tests/test_architecture_and_models.py -v
```

---

## 🏗️ Kiến Trúc & Cấu Trúc Thư Mục

Hệ thống Backend tuân thủ nghiêm ngặt **kiến trúc 4 tầng tách biệt**:
`Client (Web / Console / Stress Test)` ⇄ `server/tcp_server.py (Controller & SSE)` → `server/core_services.py (Service Facade)` → `server/models/* (Domain Models OOP)` → `server/database.py (SQLite WAL + RLock)`

```text
Quan_ly_Thuc_Pham/
├── 0_MO_DEMO_BAO_CAO.bat           # 1-Click bật Server + mở Server Console, Web Client & Mobile
├── run_server.bat                  # Chỉ khởi động Máy chủ TCP Socket (Port 8080)
├── 2_CHAY_CLIENT_CONSOLE.bat       # 1-Click chạy Python Console Client (đo RTT)
├── 4_KIEM_THU_TRANH_CHAP.bat       # 1-Click chạy Stress Test 20 luồng đồng thời
├── 5_CHAY_UNIT_TEST_KIEN_TRUC.bat  # 1-Click chạy 17 Unit Test kiến trúc & Model
├── MO_FIREWALL_LAN_8080.bat        # Mở Firewall cổng 8080 cho điện thoại LAN (Admin)
├── 9_DUNG_VA_DON_DEP_HE_THONG.bat  # Dừng sạch toàn bộ tiến trình & dọn cache tạm
│
├── server/                         # BACKEND PYTHON THUẦN (CHỈ DÙNG THƯ VIỆN CHUẨN)
│   ├── tcp_server.py               # TCP Socket Server đa luồng, HTTP/1.1, Static Web, 18 APIs & SSE
│   ├── core_services.py            # Lớp Service Facade điều phối nghiệp vụ (không raw SQL)
│   ├── database.py                 # Quản lý SQLite WAL, RLock, ACID Transaction, Snapshot & Quick Reset
│   └── models/                     # Lớp Domain Models OOP
│       ├── system_config_model.py  # Cấu hình hệ thống, ngày giả lập, Snapshot & Quick Reset
│       ├── catalog_model.py        # Danh mục loại, đơn vị, vị trí & đếm tham chiếu
│       ├── food_inventory_model.py # Động cơ FEFO 3 tầng + FIFO, Cảnh báo kép, Đi chợ 3 quầy, CRUD & Audit
│       └── recipe_model.py         # Gợi ý món ăn Match Score (+30% cứu đồ cận hạn, bỏ qua gia vị cơ bản)
│
├── database/                       # CƠ SỞ DỮ LIỆU SQLITE 3NF
│   ├── schema.sql                  # 8 bảng (6 bảng 3NF + 2 bảng cấu hình/công thức), 5 Index, 2 View, CHECK >= 0
│   └── seed_data.sql               # Dữ liệu mẫu khởi tạo đầy đủ
│
├── client/                         # ỨNG DỤNG CLIENT KẾT NỐI CỔNG 8080 THẬT
│   ├── index.html                  # Giao diện Web quản lý thực phẩm, FEFO, Đi chợ 3 quầy, Quick Reset
│   ├── app.js                      # Kết nối REST API & Realtime SSE (/api/events) tự cập nhật không cần F5
│   ├── style.css                   # Giao diện chuẩn Responsive
│   └── tcp_client.py               # Client Console TCP Socket thuần + đo RTT
│
├── tests/                          # KIỂM THỬ TỰ ĐỘNG
│   ├── test_architecture_and_models.py  # 16 bài test kiến trúc 4 tầng, CSDL, Models, API & Static guard
│   └── stress_test_concurrency.py       # Kiểm thử tranh chấp đa luồng 20 Clients (Barrier(20))
│
├── giaodiendukien/                 # UI/UX Prototype React + Vite + TypeScript (Desktop Server & Mobile Client)
└── Documents/                      # Báo cáo đồ án, Bộ 7 tài liệu công việc, Sơ đồ SSE & Thiết kế Figma
```

---

## 🔌 Danh Sách REST APIs & Kênh Realtime SSE (Port `8080`)

| Method | Endpoint | Chức năng |
|---|---|---|
| `GET` | `/`, `/app.js`, `/style.css` | Phục vụ giao diện Web Client trực tiếp từ thư mục `client/` |
| `GET` | `/api/events` | Kênh **Realtime Server-Sent Events (SSE)** đồng bộ tức thời mọi thiết bị |
| `GET` | `/api/status` | Kiểm tra sức khỏe Server, ngày giả lập & ngưỡng cảnh báo |
| `GET` | `/api/catalogs` | Lấy toàn bộ danh mục (loại, đơn vị, vị trí, danh sách thực phẩm) |
| `GET` | `/api/fefo` | Xếp hạng ưu tiên tiêu thụ FEFO (3 mức ưu tiên + hòa hạn FIFO/tồn thấp) |
| `GET` | `/api/inventory` | Danh sách tồn kho thực tế (hỗ trợ lọc tìm kiếm, danh mục, vị trí) |
| `GET` | `/api/alerts` | Cảnh báo kép: Đã hết hạn, Sắp hết hạn (≤ ngưỡng), Chạm ngưỡng tồn kho |
| `GET` | `/api/shopping-list` | Danh sách đi chợ thông minh gom theo **3 quầy siêu thị** |
| `GET` | `/api/recipes` & `/api/recipes/suggest` | Danh sách công thức & Gợi ý món ăn theo **Match Score (+30% cận hạn)** |
| `GET` | `/api/audit-log` | Nhật ký biến động kho bất biến (Audit Trail) |
| `POST` | `/api/food/add` | Nhập mới lô thực phẩm (hỗ trợ cả `food_id` có sẵn hoặc tạo mới theo `food_name`) |
| `POST` | `/api/food/update` | Cập nhật thông tin lô thực phẩm (vị trí, HSD, ngưỡng, ghi chú) |
| `POST` | `/api/food/use` | Xuất dùng thực phẩm nguyên tử (ACID + `RLock`, chống âm kho) |
| `POST` | `/api/food/adjust` | Điều chỉnh / kiểm kê lại số lượng tồn |
| `POST` | `/api/food/delete` | Xóa mềm / tiêu hủy lô hết hạn (bảo toàn Audit Trail) |
| `POST` | `/api/simulation/date` | Đổi ngày giả lập hệ thống để kiểm thử nhảy hạn tức thời |
| `POST` | `/api/system/snapshot` | Tạo bản sao lưu CSDL an toàn qua SQLite Online Backup API |
| `POST` | `/api/system/reset` | **Khôi phục dữ liệu mẫu 1 chạm (Quick Reset)** phục vụ demo |

---

## 🎨 Giao Diện Dự Kiến Prototype (`giaodiendukien/`) & Thiết Kế Figma (`Documents/figma/`)

- **UI Prototype React + Vite + TypeScript**: Xem hướng dẫn chi tiết tại [`giaodiendukien/README.md`](./giaodiendukien/README.md) (chạy bằng `0_CAI_DAT_LAN_DAU (RUN_FIRST).bat` và `3_MO_CA_HAI_GIAO_DIEN.bat`).
- **Figma & Wireframes**: Lưu tại [`Documents/figma/`](./Documents/figma/) (file `.fig`, bộ SVG và trình xem [`figma_canvas_viewer.html`](./Documents/figma/figma_canvas_viewer.html)).
- **Báo cáo & Hồ sơ công việc**: Lưu tại [`Documents/`](./Documents/) (`Bao_Cao_Phan_Tich_He_Thong_Quan_Ly_Thuc_Pham_FEFO.docx` và `TaiLieuCongViec/`).
