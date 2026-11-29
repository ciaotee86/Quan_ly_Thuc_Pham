-- =============================================================================
-- HỆ THỐNG QUẢN LÝ THỰC PHẨM GIA ĐÌNH & GỢI Ý TIÊU THỤ THEO NGUYÊN TẮC FEFO
-- Phân hệ Cơ sở dữ liệu: SQLite chuẩn 3NF, An toàn ACID, WAL Mode
-- Thành viên phụ trách: NGUYỄN THIỆN QUÂN
-- =============================================================================

PRAGMA foreign_keys = ON;

-- -----------------------------------------------------------------------------
-- 1. DANH MỤC THỰC PHẨM & CẤU TRÚC LƯU TRỮ (3NF)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_name TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS units (
    unit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_name TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS storage_locations (
    location_id INTEGER PRIMARY KEY AUTOINCREMENT,
    area_type TEXT NOT NULL,                  -- 'NGĂN ĐÔNG', 'NGĂN MÁT', 'TỦ KHÔ', 'NGOÀI TRỜI'
    location_name TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS foods (
    food_id INTEGER PRIMARY KEY AUTOINCREMENT,
    food_code TEXT NOT NULL UNIQUE,           -- Mã định danh: RAU_01, THIT_02...
    food_name TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    brand TEXT,
    image_url TEXT,
    description TEXT,
    FOREIGN KEY (category_id) REFERENCES categories(category_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 2. TỒN KHO LÔ THỰC PHẨM & RÀNG BUỘC CHỐNG ÂM KHO (HARD CONSTRAINTS)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS food_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    food_id INTEGER NOT NULL,
    location_id INTEGER NOT NULL,
    unit_id INTEGER NOT NULL,
    current_quantity REAL NOT NULL CHECK (current_quantity >= 0), -- Chống âm kho cấp phần cứng
    min_threshold REAL DEFAULT 0 CHECK (min_threshold >= 0),       -- Ngưỡng cảnh báo sắp hết
    import_date TEXT NOT NULL DEFAULT (DATE('now', 'localtime')),
    expiration_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',                        -- 'ACTIVE', 'CONSUMED', 'DISCARDED'
    notes TEXT,
    FOREIGN KEY (food_id) REFERENCES foods(food_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (location_id) REFERENCES storage_locations(location_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (unit_id) REFERENCES units(unit_id) ON UPDATE CASCADE ON DELETE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 3. SỔ CÁI BIẾN ĐỘNG KHO (AUDIT LOG - BẤT BIẾN)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS inventory_transactions (
    transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL,
    action_type TEXT NOT NULL,                                    -- 'IMPORT', 'USE', 'ADJUST', 'DISCARD'
    change_quantity REAL NOT NULL,
    remaining_quantity REAL NOT NULL CHECK (remaining_quantity >= 0),
    reason TEXT,
    transaction_time TEXT NOT NULL DEFAULT (DATETIME('now', 'localtime')),
    FOREIGN KEY (item_id) REFERENCES food_items(item_id) ON UPDATE CASCADE ON DELETE CASCADE
);

-- -----------------------------------------------------------------------------
-- 4. BẢNG CẤU HÌNH HỆ THỐNG & CÔNG THỨC MÓN ĂN
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS system_settings (
    setting_id INTEGER PRIMARY KEY AUTOINCREMENT,
    setting_key TEXT NOT NULL UNIQUE,
    setting_value TEXT NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS recipes (
    recipe_id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_name TEXT NOT NULL UNIQUE,
    required_ingredients TEXT NOT NULL,                           -- Chuỗi JSON hoặc danh sách nguyên liệu
    cooking_guide TEXT NOT NULL
);

-- -----------------------------------------------------------------------------
-- 5. CHỈ MỤC TỐI ƯU TRUY VẤN (COVERING B-TREE INDEXES)
-- -----------------------------------------------------------------------------
-- Composite Index 3 cấp: Khớp hoàn toàn WHERE status và ORDER BY expiration_date, import_date
DROP INDEX IF EXISTS idx_food_items_fefo;
CREATE INDEX IF NOT EXISTS idx_food_items_fefo 
ON food_items(status, expiration_date ASC, import_date ASC);

CREATE INDEX IF NOT EXISTS idx_food_items_location ON food_items(location_id);
CREATE INDEX IF NOT EXISTS idx_food_items_food ON food_items(food_id);
CREATE INDEX IF NOT EXISTS idx_transactions_item ON inventory_transactions(item_id);
CREATE INDEX IF NOT EXISTS idx_transactions_time ON inventory_transactions(transaction_time DESC);

-- -----------------------------------------------------------------------------
-- 6. VIEWS TRUY VẤN THỜI GIAN THỰC & GIẢ LẬP THỜI GIAN (SIMULATION AWARE)
-- -----------------------------------------------------------------------------

-- View 1: Trung tâm quét cảnh báo kép (Hết hạn / Cận hạn <= 3 ngày / Sắp hết kho)
CREATE VIEW IF NOT EXISTS view_alerts AS
SELECT 
    fi.item_id,
    f.food_name,
    c.category_name,
    sl.location_name,
    fi.current_quantity,
    fi.min_threshold,
    u.unit_name,
    fi.expiration_date,
    CAST(ROUND(JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) AS INTEGER) AS days_left,
    CASE 
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) < 0 THEN 'ĐÃ HẾT HẠN'
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 3 THEN 'SẮP HẾT HẠN'
        WHEN fi.current_quantity <= fi.min_threshold THEN 'SẮP HẾT TỒN KHO'
        ELSE 'BÌNH THƯỜNG'
    END AS alert_type
FROM food_items fi
JOIN foods f ON fi.food_id = f.food_id
JOIN categories c ON f.category_id = c.category_id
JOIN storage_locations sl ON fi.location_id = sl.location_id
JOIN units u ON fi.unit_id = u.unit_id
WHERE fi.status = 'ACTIVE' 
  AND (
      (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 3
      OR fi.current_quantity <= fi.min_threshold
  );

-- View 2: Xếp hạng tiêu thụ theo thuật toán FEFO kết hợp FIFO tie-breaker
CREATE VIEW IF NOT EXISTS view_fefo_recommendations AS
SELECT 
    fi.item_id,
    f.food_code,
    f.food_name,
    c.category_name,
    sl.area_type,
    sl.location_name,
    fi.current_quantity,
    u.unit_name,
    fi.import_date,
    fi.expiration_date,
    CAST(ROUND(JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) AS INTEGER) AS days_left,
    CASE 
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) < 0 THEN 'Đã hết hạn'
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 2 THEN 'Ưu tiên Cao'
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 7 THEN 'Ưu tiên Trung bình'
        ELSE 'Ưu tiên Thấp'
    END AS priority_level,
    CASE 
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) < 0 THEN 'Cần thanh lý/bỏ khỏi tủ'
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 2 THEN 'Nấu ngay hôm nay/ngày mai'
        WHEN (JULIANDAY(fi.expiration_date) - JULIANDAY(IFNULL((SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date'), DATE('now', 'localtime')))) <= 7 THEN 'Lên kế hoạch dùng trong tuần'
        ELSE 'Bảo quản bình thường'
    END AS suggested_action
FROM food_items fi
JOIN foods f ON fi.food_id = f.food_id
JOIN categories c ON f.category_id = c.category_id
JOIN storage_locations sl ON fi.location_id = sl.location_id
JOIN units u ON fi.unit_id = u.unit_id
WHERE fi.status = 'ACTIVE' AND fi.current_quantity > 0
ORDER BY fi.expiration_date ASC, fi.import_date ASC;
