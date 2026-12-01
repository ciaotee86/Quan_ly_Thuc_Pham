"""
server/core_services.py
============================================================================
Service Facade Layer (Server Controller -> Service Facade -> Models -> DB).
Delegates 100% of data processing and SQLite queries to `server.models.*`.
Zero raw SQL queries or direct database driver calls live in this module.
============================================================================
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Union

from server.ai_vision import analyze_food_image, is_ai_vision_configured, suggest_recipes_with_ai
from server.models import (
    CatalogModel,
    FoodInventoryModel,
    RecipeModel,
    SystemConfigModel,
)

_config_model = SystemConfigModel()
_catalog_model = CatalogModel()
_recipe_model = RecipeModel(config_model=_config_model, catalog_model=_catalog_model)
_inventory_model = FoodInventoryModel(config_model=_config_model, recipe_model=_recipe_model)

_SYNC_CACHE_LOCK = threading.Lock()
_SYNC_CACHE: Dict[str, Any] = {"version": -1, "ts": 0.0, "payload": None}
_SYNC_CACHE_TTL_SECONDS = 15.0


def get_data_version() -> int:
    """Return monotonic database version counter for fast multi-client cache coherence."""
    return _config_model.get_db_version()


def _format_status_from_cfg(cfg: Dict[str, Any]) -> Dict[str, Any]:
    db_backend = cfg.get("db_backend", "sqlite3_local")
    db_label = (
        "Turso Cloud SQLite (Hrana HTTP v2)"
        if db_backend == "turso_libsql"
        else "SQLite 3NF + Unstructured Settings/Recipes (WAL)"
    )
    return {
        "ok": True,
        "server": "Python Pure TCP Socket Server",
        "database": db_label,
        "db_backend": db_backend,
        "data_version": _config_model.get_db_version(),
        "simulation_date": cfg["simulation_date"],
        "app_name": cfg["app_name"],
        "app_version": cfg["app_version"],
        "warning_days_threshold": cfg["warning_days_threshold"],
        "fefo_high_days": cfg["fefo_high_days"],
        "fefo_medium_days": cfg["fefo_medium_days"],
        "min_quantity_default": cfg["min_quantity_default"],
        "pairing_pin": cfg["pairing_pin"],
        "timezone": cfg["timezone"],
        "ai_vision_configured": is_ai_vision_configured(),
    }


def get_status() -> Dict[str, Any]:
    """Return server health & active simulation configuration snapshot."""
    cfg = _config_model.get_config()
    return _format_status_from_cfg(cfg)


def get_sync_state(audit_limit: Union[int, str] = 200) -> Dict[str, Any]:
    """Return full hydrated snapshot (status + catalogs + inventory + audit + recipes) in 1 batch.

    Cached by monotonic `data_version` so multiple clients syncing simultaneously after a mutation
    share a single DB roundtrip instead of stampeding Turso/SQLite.
    """
    parsed_limit = int(audit_limit) if audit_limit not in (None, "") else 200
    current_ver = _config_model.get_db_version()
    now = time.monotonic()
    with _SYNC_CACHE_LOCK:
        cached = _SYNC_CACHE.get("payload")
        if (
            cached is not None
            and _SYNC_CACHE.get("version") == current_ver
            and _SYNC_CACHE.get("limit") == parsed_limit
            and (now - float(_SYNC_CACHE.get("ts", 0.0))) < _SYNC_CACHE_TTL_SECONDS
        ):
            return dict(cached)

    bundle = _config_model.fetch_full_sync_snapshot(audit_limit=parsed_limit)
    cfg = bundle["config"]
    payload = {
        "ok": True,
        "unchanged": False,
        "data_version": bundle["data_version"],
        "status": _format_status_from_cfg(cfg),
        "catalogs": bundle["catalogs"],
        "inventory": bundle["inventory"],
        "audit_log": bundle["audit_log"],
        "recipes": bundle["recipes"],
    }
    with _SYNC_CACHE_LOCK:
        _SYNC_CACHE["version"] = bundle["data_version"]
        _SYNC_CACHE["limit"] = parsed_limit
        _SYNC_CACHE["ts"] = time.monotonic()
        _SYNC_CACHE["payload"] = payload
    return dict(payload)


def get_system_config() -> Dict[str, Any]:
    return _config_model.get_config()


def update_system_config(payload: Dict[str, Any]) -> Dict[str, Any]:
    return _config_model.update_config(payload)


def get_system_date() -> str:
    return _config_model.get_simulation_date()


def set_system_date(new_date_str: str) -> Dict[str, Any]:
    return _config_model.set_simulation_date(new_date_str)


def set_simulation_date(simulation_date: str) -> Dict[str, Any]:
    return _config_model.set_simulation_date(simulation_date)


def calculate_days_left(expiry_date: str, system_date: Optional[str] = None) -> int:
    return _config_model.calculate_days_left(expiry_date=expiry_date, system_date=system_date)


def classify_fefo_priority(days_remaining: int, config: Optional[Dict[str, Any]] = None) -> str:
    return _config_model.classify_fefo_priority(days_remaining=days_remaining, config=config)


def get_fefo_recommendations(
    include_expired: bool = False,
    system_date: Optional[str] = None,
    area_type: Optional[str] = None,
    location_id: Optional[Union[int, str]] = None,
    priority_level: Optional[str] = None,
) -> Dict[str, Any]:
    include_exp_flag = (
        include_expired
        if isinstance(include_expired, bool)
        else str(include_expired).strip().lower() in ("1", "true", "yes")
    )
    return _inventory_model.get_fefo_recommendations(
        include_expired=include_exp_flag,
        system_date=system_date,
        area_type=area_type,
        location_id=location_id,
        priority_level=priority_level,
    )


def get_all_recipes() -> List[Dict[str, Any]]:
    return _recipe_model.get_all_recipes()


def get_recipes() -> Dict[str, Any]:
    recipes = _recipe_model.get_all_recipes()
    return {"ok": True, "total": len(recipes), "data": recipes}


def suggest_recipes(
    focus_item_id: Optional[Union[int, str]] = None,
    system_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    parsed_focus = int(focus_item_id) if focus_item_id not in (None, "", "all") else None
    return _recipe_model.suggest_recipes(focus_item_id=parsed_focus, system_date=system_date)


def use_food(
    item_id: int,
    quantity: float,
    reason: str = "Nấu ăn hàng ngày",
    actor_device: str = "Client",
) -> Dict[str, Any]:
    return _inventory_model.use_food(
        item_id=int(item_id),
        quantity=float(quantity),
        reason=reason,
        actor_device=actor_device,
    )


def adjust_food(
    item_id: int,
    new_quantity: float,
    reason: str = "Kiểm kê tủ lạnh",
    actor_device: str = "Client",
) -> Dict[str, Any]:
    return _inventory_model.adjust_food(
        item_id=int(item_id),
        new_quantity=float(new_quantity),
        reason=reason,
        actor_device=actor_device,
    )


def add_food_item(
    food_id: Optional[int] = None,
    location_id: int = 1,
    unit_id: int = 1,
    quantity: float = 1.0,
    expiration_date: str = "",
    import_date: Optional[str] = None,
    min_threshold: float = 1.0,
    notes: str = "",
    food_name: Optional[str] = None,
    category_id: Optional[int] = None,
    brand: str = "",
    description: str = "",
) -> Dict[str, Any]:
    return _inventory_model.add_food_item(
        food_id=int(food_id) if food_id not in (None, "") else None,
        location_id=int(location_id),
        unit_id=int(unit_id),
        quantity=float(quantity),
        expiration_date=str(expiration_date),
        import_date=import_date,
        min_threshold=float(min_threshold),
        notes=notes,
        food_name=food_name,
        category_id=int(category_id) if category_id not in (None, "") else None,
        brand=brand,
        description=description,
    )


def update_food_item(
    item_id: int,
    location_id: Optional[int] = None,
    unit_id: Optional[int] = None,
    expiration_date: Optional[str] = None,
    import_date: Optional[str] = None,
    min_threshold: Optional[float] = None,
    notes: Optional[str] = None,
    food_name: Optional[str] = None,
    brand: Optional[str] = None,
) -> Dict[str, Any]:
    return _inventory_model.update_food_item(
        item_id=int(item_id),
        location_id=int(location_id) if location_id not in (None, "") else None,
        unit_id=int(unit_id) if unit_id not in (None, "") else None,
        expiration_date=expiration_date,
        import_date=import_date,
        min_threshold=float(min_threshold) if min_threshold not in (None, "") else None,
        notes=notes,
        food_name=food_name,
        brand=brand,
    )


def create_snapshot(backup_filename: str = "seed_backup.db") -> Dict[str, Any]:
    return _config_model.create_snapshot(backup_filename=backup_filename)


def quick_reset(
    backup_filename: str = "seed_backup.db",
    force_from_seed: bool = False,
) -> Dict[str, Any]:
    force_flag = (
        force_from_seed
        if isinstance(force_from_seed, bool)
        else str(force_from_seed).strip().lower() in ("1", "true", "yes")
    )
    return _config_model.quick_reset(
        backup_filename=backup_filename,
        force_from_seed=force_flag,
    )


def delete_food_item(
    item_id: int,
    reason: str = "Vứt hủy / Hỏng",
) -> Dict[str, Any]:
    return _inventory_model.delete_food_item(item_id=int(item_id), reason=reason)


def get_alerts(system_date: Optional[str] = None) -> Dict[str, Any]:
    return _inventory_model.get_alerts(system_date=system_date)


def get_shopping_list(system_date: Optional[str] = None) -> Dict[str, Any]:
    return _inventory_model.get_shopping_list(system_date=system_date)


def get_inventory(
    search_text: Optional[str] = None,
    search: Optional[str] = None,
    location_id: Optional[Union[int, str]] = None,
    category_id: Optional[Union[int, str]] = None,
    status: Optional[str] = None,
    system_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    return _inventory_model.get_inventory(
        search_text=search_text,
        search=search,
        location_id=location_id,
        category_id=category_id,
        status=status,
        system_date=system_date,
    )


def get_audit_log(
    item_id: Optional[Union[int, str]] = None,
    limit: Union[int, str] = 50,
) -> List[Dict[str, Any]]:
    parsed_item = int(item_id) if item_id not in (None, "", "all") else None
    parsed_limit = int(limit) if limit not in (None, "") else 50
    return _inventory_model.get_audit_log(item_id=parsed_item, limit=parsed_limit)


def get_metadata() -> Dict[str, Any]:
    return _catalog_model.get_metadata()


def get_catalogs() -> Dict[str, Any]:
    return _catalog_model.get_catalogs()


def save_category(
    category_name: str,
    description: Optional[str] = None,
    category_id: Optional[int] = None,
) -> Dict[str, Any]:
    return _catalog_model.save_category(
        category_name=category_name,
        description=description,
        category_id=category_id,
    )


def delete_category(category_id: int) -> Dict[str, Any]:
    return _catalog_model.delete_category(category_id=int(category_id))


def save_unit(
    unit_name: str,
    description: Optional[str] = None,
    unit_id: Optional[int] = None,
) -> Dict[str, Any]:
    return _catalog_model.save_unit(
        unit_name=unit_name,
        description=description,
        unit_id=unit_id,
    )


def delete_unit(unit_id: int) -> Dict[str, Any]:
    return _catalog_model.delete_unit(unit_id=int(unit_id))


def save_location(
    area_type: str,
    location_name: str,
    description: Optional[str] = None,
    location_id: Optional[int] = None,
) -> Dict[str, Any]:
    return _catalog_model.save_location(
        area_type=area_type,
        location_name=location_name,
        description=description,
        location_id=location_id,
    )


def delete_location(location_id: int) -> Dict[str, Any]:
    return _catalog_model.delete_location(location_id=int(location_id))


def save_recipe(
    recipe_name: str,
    required_ingredients: Any,
    cooking_guide: str = "",
    recipe_id: Optional[int] = None,
) -> Dict[str, Any]:
    return _recipe_model.save_recipe(
        recipe_name=recipe_name,
        required_ingredients=required_ingredients,
        cooking_guide=cooking_guide,
        recipe_id=recipe_id,
    )


def delete_recipe(recipe_id: int) -> Dict[str, Any]:
    return _recipe_model.delete_recipe(recipe_id=int(recipe_id))


def scan_food_image(
    image_base64: str,
    mime_type: str = "image/jpeg",
    file_name: str = "",
    system_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Scan a real food label or grocery receipt image via Server-side Gemini Vision."""
    catalogs = _catalog_model.get_catalogs()
    ref_date = system_date or _config_model.get_simulation_date()
    return analyze_food_image(
        image_base64=image_base64,
        mime_type=mime_type,
        file_name=file_name,
        catalogs=catalogs,
        effective_date=ref_date,
    )


def suggest_ai_recipes(
    focus_food_name: str = "",
    system_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Optional secondary helper: ask Server-side Gemini AI for 4 extra dishes from current pantry."""
    ref_date = system_date or _config_model.get_simulation_date()
    inv = _inventory_model.get_inventory(system_date=ref_date)
    return suggest_recipes_with_ai(
        inventory_items=inv,
        effective_date=ref_date,
        focus_food_name=focus_food_name or "",
    )
