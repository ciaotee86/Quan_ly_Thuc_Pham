"""
server/models/system_config_model.py
============================================================================
Domain Model for standalone unstructured `system_settings` table.
Resolves simulation_date, FEFO/warning thresholds, and date calculations.
Zero foreign-key relationships in SQLite.
============================================================================
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from server.database import (
    create_snapshot as db_create_snapshot,
    execute_mutation,
    get_db_backend,
    get_db_version,
    query_all,
    query_batch,
    query_one,
    quick_reset as db_quick_reset,
)


class SystemConfigModel:
    """Manages unstructured system_settings and FEFO/expiry date resolution."""

    DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
    DEFAULT_FEFO_HIGH_DAYS = 2
    DEFAULT_FEFO_MEDIUM_DAYS = 5
    DEFAULT_WARNING_DAYS = 3
    DEFAULT_MIN_QUANTITY = 1.0

    def get_all_settings_raw(self) -> Dict[str, str]:
        rows = query_all("SELECT setting_key, setting_value FROM system_settings;")
        return {str(r["setting_key"]): str(r["setting_value"]) for r in rows}

    def get_db_version(self) -> int:
        return get_db_version()

    def build_config_from_settings(self, settings: Dict[str, str]) -> Dict[str, Any]:
        sim_date = settings.get("simulation_date") or date.today().strftime("%Y-%m-%d")
        return {
            "timezone": settings.get("timezone", self.DEFAULT_TIMEZONE),
            "simulation_date": sim_date,
            "simulated_date": sim_date,
            "use_simulated_date": True,
            "fefo_high_days": int(
                settings.get("fefo_high_days", settings.get("urgent_threshold_days", self.DEFAULT_FEFO_HIGH_DAYS))
            ),
            "fefo_medium_days": int(
                settings.get("fefo_medium_days", settings.get("warning_threshold_days", self.DEFAULT_FEFO_MEDIUM_DAYS))
            ),
            "warning_days_threshold": int(settings.get("warning_days_threshold", self.DEFAULT_WARNING_DAYS)),
            "min_quantity_default": float(settings.get("min_quantity_default", self.DEFAULT_MIN_QUANTITY)),
            "pairing_pin": settings.get("pairing_pin", "4829"),
            "app_name": settings.get("app_name", "Hệ Thống Quản Lý Thực Phẩm Gia Đình"),
            "app_version": settings.get("app_version", "1.0.0-PROD"),
            "db_backend": get_db_backend(),
            "raw_settings": settings,
        }

    def get_config(self) -> Dict[str, Any]:
        settings = self.get_all_settings_raw()
        return self.build_config_from_settings(settings)

    def fetch_full_sync_snapshot(self, audit_limit: int = 200) -> Dict[str, Any]:
        """Fetch all client-hydration tables in ONE single batched DB roundtrip."""
        safe_limit = max(1, min(500, int(audit_limit)))
        (
            settings_rows,
            categories,
            locations,
            units,
            foods,
            inv_rows,
            audit_rows,
            recipe_rows,
        ) = query_batch(
            [
                ("SELECT setting_key, setting_value FROM system_settings;", ()),
                ("SELECT * FROM categories ORDER BY category_id;", ()),
                ("SELECT * FROM storage_locations ORDER BY location_id;", ()),
                ("SELECT * FROM units ORDER BY unit_id;", ()),
                (
                    """
                    SELECT f.*, c.category_name
                    FROM foods f
                    LEFT JOIN categories c ON f.category_id = c.category_id
                    ORDER BY f.food_name;
                    """,
                    (),
                ),
                (
                    """
                    SELECT
                        fi.item_id, fi.food_id, f.food_code, f.food_name, f.brand, f.image_url,
                        c.category_id, c.category_name,
                        sl.location_id, sl.location_name, sl.area_type,
                        u.unit_id, u.unit_name,
                        fi.current_quantity, fi.min_threshold,
                        fi.import_date, fi.expiration_date, fi.status, fi.notes
                    FROM food_items fi
                    JOIN foods f ON fi.food_id = f.food_id
                    JOIN categories c ON f.category_id = c.category_id
                    JOIN storage_locations sl ON fi.location_id = sl.location_id
                    JOIN units u ON fi.unit_id = u.unit_id
                    ORDER BY fi.expiration_date ASC, fi.import_date ASC, fi.item_id ASC;
                    """,
                    (),
                ),
                (
                    """
                    SELECT
                        it.transaction_id,
                        it.item_id,
                        it.action_type,
                        it.change_quantity,
                        it.remaining_quantity,
                        it.reason,
                        it.transaction_time,
                        f.food_name,
                        u.unit_name,
                        sl.location_name
                    FROM inventory_transactions it
                    JOIN food_items fi ON it.item_id = fi.item_id
                    JOIN foods f ON fi.food_id = f.food_id
                    JOIN units u ON fi.unit_id = u.unit_id
                    JOIN storage_locations sl ON fi.location_id = sl.location_id
                    ORDER BY it.transaction_id DESC LIMIT ?;
                    """,
                    (safe_limit,),
                ),
                (
                    "SELECT recipe_id, recipe_name, required_ingredients, cooking_guide FROM recipes ORDER BY recipe_id;",
                    (),
                ),
            ]
        )

        settings = {str(r["setting_key"]): str(r["setting_value"]) for r in settings_rows}
        cfg = self.build_config_from_settings(settings)
        ref_date = cfg["simulation_date"]

        # Compute reference counts in Python from the already-fetched rows (0 extra queries!)
        cat_counts: Dict[int, int] = {}
        for f in foods:
            cid = int(f["category_id"])
            cat_counts[cid] = cat_counts.get(cid, 0) + 1
        unit_counts: Dict[int, int] = {}
        loc_counts: Dict[int, int] = {}
        food_counts: Dict[int, int] = {}
        for it in inv_rows:
            uid = int(it["unit_id"])
            lid = int(it["location_id"])
            fid = int(it["food_id"])
            unit_counts[uid] = unit_counts.get(uid, 0) + 1
            loc_counts[lid] = loc_counts.get(lid, 0) + 1
            food_counts[fid] = food_counts.get(fid, 0) + 1

        ref_counts = {
            "categories": cat_counts,
            "units": unit_counts,
            "locations": loc_counts,
            "foods": food_counts,
        }
        for cat in categories:
            cat["reference_count"] = cat_counts.get(int(cat["category_id"]), 0)
        for unit in units:
            unit["reference_count"] = unit_counts.get(int(unit["unit_id"]), 0)
        for loc in locations:
            loc["reference_count"] = loc_counts.get(int(loc["location_id"]), 0)
        for food in foods:
            food["reference_count"] = food_counts.get(int(food["food_id"]), 0)

        # Enrich inventory rows with days_remaining & fefo_priority
        inventory: List[Dict[str, Any]] = []
        for row in inv_rows:
            item = dict(row)
            days_left = self.calculate_days_left(str(item["expiration_date"]), ref_date)
            item["days_remaining"] = days_left
            item["days_left"] = days_left
            item["fefo_priority"] = self.classify_fefo_priority(days_left, cfg)
            inventory.append(item)

        # Resolve recipe ingredient names in Python
        food_code_map = {
            str(f["food_code"]).strip().upper(): f for f in foods if f.get("food_code")
        }
        recipes: List[Dict[str, Any]] = []
        for r in recipe_rows:
            raw_ing = r.get("required_ingredients")
            ing_tokens: List[str] = []
            if isinstance(raw_ing, list):
                ing_tokens = [str(x).strip() for x in raw_ing if str(x).strip()]
            elif raw_ing:
                raw_str = str(raw_ing).strip()
                try:
                    parsed = json.loads(raw_str)
                    if isinstance(parsed, list):
                        ing_tokens = [str(x).strip() for x in parsed if str(x).strip()]
                    else:
                        ing_tokens = [x.strip() for x in raw_str.split(",") if x.strip()]
                except Exception:
                    ing_tokens = [x.strip() for x in raw_str.split(",") if x.strip()]
            ing_names = [
                (food_code_map[tok.upper()]["food_name"] if tok.upper() in food_code_map else tok)
                for tok in ing_tokens
            ]
            recipes.append(
                {
                    "recipe_id": int(r["recipe_id"]),
                    "recipe_name": r["recipe_name"],
                    "required_ingredients": ing_tokens,
                    "required_ingredient_names": ing_names,
                    "cooking_guide": r["cooking_guide"],
                }
            )

        # Merge built-in catalog of 90 authentic Vietnamese family recipes (total 110+ dishes)
        # without mutating DB seed tables or wiping live Turso Cloud data.
        from server.recipe_catalog_100 import EXTENDED_VIETNAMESE_RECIPES

        seen_names = {str(r["recipe_name"]).strip().lower() for r in recipes}
        for ext in EXTENDED_VIETNAMESE_RECIPES:
            ext_name = str(ext["recipe_name"]).strip()
            if ext_name.lower() in seen_names:
                continue
            seen_names.add(ext_name.lower())
            ext_tokens = [str(x).strip() for x in ext.get("required_ingredients", []) if str(x).strip()]
            ext_names = [
                (food_code_map[tok.upper()]["food_name"] if tok.upper() in food_code_map else tok)
                for tok in ext_tokens
            ]
            recipes.append(
                {
                    "recipe_id": int(ext["recipe_id"]),
                    "recipe_name": ext_name,
                    "required_ingredients": ext_tokens,
                    "required_ingredient_names": ext_names,
                    "cooking_guide": str(ext.get("cooking_guide", "")),
                    "cook_time_minutes": int(ext.get("cook_time_minutes", 20)),
                    "servings": int(ext.get("servings", 4)),
                    "priority_hint": str(ext.get("priority_hint", "")),
                }
            )

        return {
            "data_version": get_db_version(),
            "config": cfg,
            "catalogs": {
                "categories": categories,
                "locations": locations,
                "storage_locations": locations,
                "units": units,
                "foods": foods,
                "reference_counts": ref_counts,
            },
            "inventory": inventory,
            "audit_log": audit_rows,
            "recipes": recipes,
        }

    def get_simulation_date(self) -> str:
        row = query_one(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'simulation_date';"
        )
        if row and row.get("setting_value"):
            return str(row["setting_value"])
        return date.today().strftime("%Y-%m-%d")

    def set_simulation_date(self, new_date_str: str) -> Dict[str, Any]:
        if not new_date_str or not isinstance(new_date_str, str):
            raise ValueError("Thiếu ngày giả lập simulation_date (định dạng chuẩn: YYYY-MM-DD)")

        try:
            valid_date = datetime.strptime(new_date_str.strip(), "%Y-%m-%d").date()
            formatted_date = valid_date.strftime("%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(
                f"Định dạng ngày không hợp lệ: '{new_date_str}'. Định dạng chuẩn là YYYY-MM-DD"
            ) from exc

        execute_mutation(
            """
            INSERT INTO system_settings (setting_key, setting_value, description)
            VALUES ('simulation_date', ?, 'Ngày mốc hệ thống giả lập')
            ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value;
            """,
            (formatted_date,),
        )

        return {
            "ok": True,
            "success": True,
            "simulation_date": formatted_date,
            "message": f"Đã cập nhật ngày hệ thống sang: {formatted_date}",
        }

    def update_setting(self, key: str, value: Any, description: Optional[str] = None) -> Dict[str, Any]:
        clean_key = str(key).strip()
        if not clean_key:
            raise ValueError("setting_key không được để trống")
        str_val = str(value)
        execute_mutation(
            """
            INSERT INTO system_settings (setting_key, setting_value, description)
            VALUES (?, ?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET
                setting_value = excluded.setting_value,
                description = COALESCE(excluded.description, system_settings.description);
            """,
            (clean_key, str_val, description),
        )
        return {"ok": True, "setting_key": clean_key, "setting_value": str_val}

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Persist multiple system settings atomically in SQLite system_settings."""
        if not isinstance(updates, dict):
            raise ValueError("Dữ liệu cấu hình phải là JSON object.")

        if updates.get("simulation_date") or updates.get("simulated_date"):
            self.set_simulation_date(str(updates.get("simulation_date") or updates.get("simulated_date")))

        allowed_int_keys = {
            "warning_days_threshold": (1, 30, "Ngưỡng số ngày cảnh báo sắp hết hạn"),
            "fefo_high_days": (0, 14, "Ngưỡng ngày ưu tiên FEFO Cao"),
            "fefo_medium_days": (1, 60, "Ngưỡng ngày ưu tiên FEFO Trung bình"),
        }
        for key, (min_v, max_v, desc) in allowed_int_keys.items():
            if key in updates and updates[key] is not None:
                val = int(updates[key])
                if val < min_v or val > max_v:
                    raise ValueError(f"Giá trị '{key}' phải nằm trong khoảng {min_v}..{max_v}.")
                self.update_setting(key, val, desc)

        if "min_quantity_default" in updates and updates["min_quantity_default"] is not None:
            min_q = float(updates["min_quantity_default"])
            if min_q < 0:
                raise ValueError("min_quantity_default không được âm.")
            self.update_setting("min_quantity_default", min_q, "Ngưỡng tồn kho tối thiểu mặc định")

        if "timezone" in updates and updates["timezone"]:
            self.update_setting("timezone", str(updates["timezone"]).strip(), "Múi giờ hệ thống")

        if "pairing_pin" in updates and updates["pairing_pin"]:
            pin = str(updates["pairing_pin"]).strip()
            if len(pin) < 4:
                raise ValueError("Mã ghép nối PIN phải có ít nhất 4 ký tự.")
            self.update_setting("pairing_pin", pin, "Mã PIN ghép nối Mobile Client")

        cfg = self.get_config()
        return {
            "ok": True,
            "success": True,
            **cfg,
            "message": "Đã lưu cấu hình hệ thống vào CSDL SQLite thành công.",
        }

    def calculate_days_left(self, expiry_date: str, system_date: Optional[str] = None) -> int:
        if not expiry_date:
            raise ValueError("expiry_date không được để trống")

        ref_date = system_date or self.get_simulation_date()
        exp_dt = datetime.strptime(str(expiry_date).strip()[:10], "%Y-%m-%d").date()
        sys_dt = datetime.strptime(str(ref_date).strip()[:10], "%Y-%m-%d").date()
        return (exp_dt - sys_dt).days

    def classify_fefo_priority(
        self,
        days_remaining: int,
        config: Optional[Dict[str, Any]] = None,
    ) -> str:
        cfg = config or self.get_config()
        high_threshold = int(cfg.get("fefo_high_days", self.DEFAULT_FEFO_HIGH_DAYS))
        med_threshold = int(cfg.get("fefo_medium_days", self.DEFAULT_FEFO_MEDIUM_DAYS))

        if days_remaining <= high_threshold:
            return "Cao"
        if days_remaining <= med_threshold:
            return "Trung bình"
        return "Thấp"

    def create_snapshot(self, backup_filename: str = "seed_backup.db") -> Dict[str, Any]:
        """Save a SQLite snapshot of the current database state."""
        backup_path = db_create_snapshot(backup_filename=backup_filename)
        return {
            "ok": True,
            "success": True,
            "backup_path": backup_path,
            "simulation_date": self.get_simulation_date(),
            "message": "Đã tạo bản sao lưu (snapshot) CSDL thành công.",
        }

    def quick_reset(
        self,
        backup_filename: str = "seed_backup.db",
        force_from_seed: bool = False,
    ) -> Dict[str, Any]:
        """Restore database to initial seed/snapshot state in one step."""
        res = db_quick_reset(backup_filename=backup_filename, force_from_seed=force_from_seed)
        sim_date = self.get_simulation_date()
        return {
            "ok": True,
            "success": True,
            "backup_path": res["backup_path"],
            "source": res["source"],
            "simulation_date": sim_date,
            "message": f"Đã khôi phục dữ liệu mẫu ban đầu thành công (Ngày giả lập: {sim_date}).",
        }
