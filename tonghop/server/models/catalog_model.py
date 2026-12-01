"""
server/models/catalog_model.py
============================================================================
Domain Model for reference catalogs:
`categories`, `units`, `storage_locations`, and `foods`.
Computes server-side `reference_counts` so clients never read SQLite directly.
============================================================================
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from server.database import DatabaseTransaction, query_all, query_batch, query_one


class CatalogModel:
    """Manages catalog entities and computes foreign-key reference counts."""

    def get_reference_counts(self) -> Dict[str, Dict[int, int]]:
        """Compute reference counts for categories, units, and storage_locations in 1 batch."""
        cat_rows, unit_rows, loc_rows, food_rows = query_batch(
            [
                ("SELECT category_id, COUNT(*) AS cnt FROM foods GROUP BY category_id;", ()),
                ("SELECT unit_id, COUNT(*) AS cnt FROM food_items GROUP BY unit_id;", ()),
                ("SELECT location_id, COUNT(*) AS cnt FROM food_items GROUP BY location_id;", ()),
                ("SELECT food_id, COUNT(*) AS cnt FROM food_items GROUP BY food_id;", ()),
            ]
        )

        return {
            "categories": {int(r["category_id"]): int(r["cnt"]) for r in cat_rows},
            "units": {int(r["unit_id"]): int(r["cnt"]) for r in unit_rows},
            "locations": {int(r["location_id"]): int(r["cnt"]) for r in loc_rows},
            "foods": {int(r["food_id"]): int(r["cnt"]) for r in food_rows},
        }

    def get_catalogs(self) -> Dict[str, Any]:
        """Return full catalogs bundle with server-computed reference_counts in 1 batch."""
        (
            categories,
            locations,
            units,
            foods,
            cat_rows,
            unit_rows,
            loc_rows,
            food_rows,
        ) = query_batch(
            [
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
                ("SELECT category_id, COUNT(*) AS cnt FROM foods GROUP BY category_id;", ()),
                ("SELECT unit_id, COUNT(*) AS cnt FROM food_items GROUP BY unit_id;", ()),
                ("SELECT location_id, COUNT(*) AS cnt FROM food_items GROUP BY location_id;", ()),
                ("SELECT food_id, COUNT(*) AS cnt FROM food_items GROUP BY food_id;", ()),
            ]
        )

        ref_counts = {
            "categories": {int(r["category_id"]): int(r["cnt"]) for r in cat_rows},
            "units": {int(r["unit_id"]): int(r["cnt"]) for r in unit_rows},
            "locations": {int(r["location_id"]): int(r["cnt"]) for r in loc_rows},
            "foods": {int(r["food_id"]): int(r["cnt"]) for r in food_rows},
        }

        for cat in categories:
            cat["reference_count"] = ref_counts["categories"].get(int(cat["category_id"]), 0)
        for unit in units:
            unit["reference_count"] = ref_counts["units"].get(int(unit["unit_id"]), 0)
        for loc in locations:
            loc["reference_count"] = ref_counts["locations"].get(int(loc["location_id"]), 0)
        for food in foods:
            food["reference_count"] = ref_counts["foods"].get(int(food["food_id"]), 0)

        return {
            "categories": categories,
            "locations": locations,
            "storage_locations": locations,
            "units": units,
            "foods": foods,
            "reference_counts": ref_counts,
        }

    def get_metadata(self) -> Dict[str, Any]:
        """Return lightweight metadata lists plus reference_counts in 1 batch."""
        (
            categories,
            locations,
            units,
            foods,
            cat_rows,
            unit_rows,
            loc_rows,
            food_rows,
        ) = query_batch(
            [
                ("SELECT category_id, category_name FROM categories ORDER BY category_id;", ()),
                ("SELECT location_id, location_name, area_type FROM storage_locations ORDER BY location_id;", ()),
                ("SELECT unit_id, unit_name FROM units ORDER BY unit_id;", ()),
                ("SELECT food_id, food_code, food_name, category_id FROM foods ORDER BY food_name;", ()),
                ("SELECT category_id, COUNT(*) AS cnt FROM foods GROUP BY category_id;", ()),
                ("SELECT unit_id, COUNT(*) AS cnt FROM food_items GROUP BY unit_id;", ()),
                ("SELECT location_id, COUNT(*) AS cnt FROM food_items GROUP BY location_id;", ()),
                ("SELECT food_id, COUNT(*) AS cnt FROM food_items GROUP BY food_id;", ()),
            ]
        )
        ref_counts = {
            "categories": {int(r["category_id"]): int(r["cnt"]) for r in cat_rows},
            "units": {int(r["unit_id"]): int(r["cnt"]) for r in unit_rows},
            "locations": {int(r["location_id"]): int(r["cnt"]) for r in loc_rows},
            "foods": {int(r["food_id"]): int(r["cnt"]) for r in food_rows},
        }

        for cat in categories:
            cat["reference_count"] = ref_counts["categories"].get(int(cat["category_id"]), 0)
        for unit in units:
            unit["reference_count"] = ref_counts["units"].get(int(unit["unit_id"]), 0)
        for loc in locations:
            loc["reference_count"] = ref_counts["locations"].get(int(loc["location_id"]), 0)

        return {
            "categories": categories,
            "locations": locations,
            "units": units,
            "foods": foods,
            "reference_counts": ref_counts,
        }

    def get_food_code_map(self) -> Dict[str, Dict[str, Any]]:
        """Map uppercase food_code -> food metadata for recipe ingredient resolution."""
        foods: List[Dict[str, Any]] = query_all(
            "SELECT food_id, food_code, food_name, category_id FROM foods;"
        )
        return {str(f["food_code"]).strip().upper(): f for f in foods if f.get("food_code")}

    def save_category(
        self,
        category_name: str,
        description: Optional[str] = None,
        category_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        name = str(category_name or "").strip()
        if not name:
            raise ValueError("Tên loại thực phẩm không được để trống.")
        desc = str(description).strip() if description is not None else None
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            if category_id is not None and str(category_id).strip() != "":
                cid = int(category_id)
                cur.execute(
                    "SELECT category_id FROM categories WHERE LOWER(category_name) = LOWER(?) AND category_id != ?;",
                    (name, cid),
                )
                if cur.fetchone():
                    raise ValueError(f"Loại thực phẩm '{name}' đã tồn tại.")
                cur.execute(
                    "UPDATE categories SET category_name = ?, description = ? WHERE category_id = ?;",
                    (name, desc, cid),
                )
                if cur.rowcount == 0:
                    raise ValueError(f"Không tìm thấy category_id = {cid}.")
            else:
                cur.execute("SELECT category_id FROM categories WHERE LOWER(category_name) = LOWER(?);", (name,))
                if cur.fetchone():
                    raise ValueError(f"Loại thực phẩm '{name}' đã tồn tại.")
                cur.execute(
                    "INSERT INTO categories (category_name, description) VALUES (?, ?);",
                    (name, desc),
                )
                cid = int(cur.lastrowid)
        return {"ok": True, "category_id": cid, "category_name": name, "description": desc}

    def delete_category(self, category_id: int) -> Dict[str, Any]:
        cid = int(category_id)
        ref = query_one("SELECT COUNT(*) AS cnt FROM foods WHERE category_id = ?;", (cid,))
        if ref and int(ref["cnt"]) > 0:
            raise ValueError(f"Không thể xóa vì đang có {ref['cnt']} thực phẩm sử dụng danh mục này.")
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM categories WHERE category_id = ?;", (cid,))
            if cur.rowcount == 0:
                raise ValueError(f"Không tìm thấy category_id = {cid}.")
        return {"ok": True, "deleted_id": cid}

    def save_unit(
        self,
        unit_name: str,
        description: Optional[str] = None,
        unit_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        name = str(unit_name or "").strip()
        if not name:
            raise ValueError("Tên đơn vị tính không được để trống.")
        desc = str(description).strip() if description is not None else None
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            if unit_id is not None and str(unit_id).strip() != "":
                uid = int(unit_id)
                cur.execute(
                    "SELECT unit_id FROM units WHERE LOWER(unit_name) = LOWER(?) AND unit_id != ?;",
                    (name, uid),
                )
                if cur.fetchone():
                    raise ValueError(f"Đơn vị tính '{name}' đã tồn tại.")
                cur.execute(
                    "UPDATE units SET unit_name = ?, description = ? WHERE unit_id = ?;",
                    (name, desc, uid),
                )
                if cur.rowcount == 0:
                    raise ValueError(f"Không tìm thấy unit_id = {uid}.")
            else:
                cur.execute("SELECT unit_id FROM units WHERE LOWER(unit_name) = LOWER(?);", (name,))
                if cur.fetchone():
                    raise ValueError(f"Đơn vị tính '{name}' đã tồn tại.")
                cur.execute(
                    "INSERT INTO units (unit_name, description) VALUES (?, ?);",
                    (name, desc),
                )
                uid = int(cur.lastrowid)
        return {"ok": True, "unit_id": uid, "unit_name": name, "description": desc}

    def delete_unit(self, unit_id: int) -> Dict[str, Any]:
        uid = int(unit_id)
        ref = query_one("SELECT COUNT(*) AS cnt FROM food_items WHERE unit_id = ?;", (uid,))
        if ref and int(ref["cnt"]) > 0:
            raise ValueError(f"Không thể xóa vì đang có {ref['cnt']} lô thực phẩm sử dụng đơn vị này.")
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM units WHERE unit_id = ?;", (uid,))
            if cur.rowcount == 0:
                raise ValueError(f"Không tìm thấy unit_id = {uid}.")
        return {"ok": True, "deleted_id": uid}

    def save_location(
        self,
        area_type: str,
        location_name: str,
        description: Optional[str] = None,
        location_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        area = str(area_type or "Trong tủ lạnh").strip()
        name = str(location_name or "").strip()
        if not name:
            raise ValueError("Tên vị trí bảo quản không được để trống.")
        desc = str(description).strip() if description is not None else None
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            if location_id is not None and str(location_id).strip() != "":
                lid = int(location_id)
                cur.execute(
                    "SELECT location_id FROM storage_locations WHERE LOWER(location_name) = LOWER(?) AND location_id != ?;",
                    (name, lid),
                )
                if cur.fetchone():
                    raise ValueError(f"Vị trí bảo quản '{name}' đã tồn tại.")
                cur.execute(
                    "UPDATE storage_locations SET area_type = ?, location_name = ?, description = ? WHERE location_id = ?;",
                    (area, name, desc, lid),
                )
                if cur.rowcount == 0:
                    raise ValueError(f"Không tìm thấy location_id = {lid}.")
            else:
                cur.execute(
                    "SELECT location_id FROM storage_locations WHERE LOWER(location_name) = LOWER(?);",
                    (name,),
                )
                if cur.fetchone():
                    raise ValueError(f"Vị trí bảo quản '{name}' đã tồn tại.")
                cur.execute(
                    "INSERT INTO storage_locations (area_type, location_name, description) VALUES (?, ?, ?);",
                    (area, name, desc),
                )
                lid = int(cur.lastrowid)
        return {
            "ok": True,
            "location_id": lid,
            "area_type": area,
            "location_name": name,
            "description": desc,
        }

    def delete_location(self, location_id: int) -> Dict[str, Any]:
        lid = int(location_id)
        ref = query_one("SELECT COUNT(*) AS cnt FROM food_items WHERE location_id = ?;", (lid,))
        if ref and int(ref["cnt"]) > 0:
            raise ValueError(f"Không thể xóa vì đang có {ref['cnt']} lô thực phẩm đang lưu ở vị trí này.")
        with DatabaseTransaction() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM storage_locations WHERE location_id = ?;", (lid,))
            if cur.rowcount == 0:
                raise ValueError(f"Không tìm thấy location_id = {lid}.")
        return {"ok": True, "deleted_id": lid}
