"""
server/ai_vision.py
============================================================================
Lightweight Gemini Vision helper for food label & grocery receipt scanning.
Pure Python standard library (`urllib.request` + `json`), zero external deps.
Reads `GEMINI_API_KEY` from server environment variables so keys never touch
any client (Web, PC .exe, or Android APK).
============================================================================
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

LOGGER = logging.getLogger("food_management.ai_vision")

_DEFAULT_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-3.5-flash-lite",
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_ai_vision_configured() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


def _strip_data_url(raw_b64: str, fallback_mime: str = "image/jpeg") -> tuple[str, str]:
    text = (raw_b64 or "").strip()
    mime = (fallback_mime or "image/jpeg").strip() or "image/jpeg"
    if text.startswith("data:") and "," in text:
        header, payload = text.split(",", 1)
        m = re.match(r"^data:([^;]+);base64$", header, flags=re.IGNORECASE)
        if m:
            mime = m.group(1).strip()
        text = payload.strip()
    return text, mime


def _shift_iso_date(base_date: str, days: int) -> str:
    try:
        dt = datetime.strptime(base_date[:10], "%Y-%m-%d").date()
    except ValueError:
        dt = datetime.now().date()
    return (dt + timedelta(days=max(0, min(1825, int(days))))).strftime("%Y-%m-%d")


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Phản hồi từ AI không phải JSON hợp lệ.")


def _call_gemini_rest(
    api_key: str,
    model: str,
    prompt: str,
    image_b64: str,
    mime_type: str,
    timeout: float = 18.0,
) -> Dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }
    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": api_key,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def analyze_food_image(
    *,
    image_base64: str,
    mime_type: str = "image/jpeg",
    file_name: str = "",
    catalogs: Optional[Dict[str, Any]] = None,
    effective_date: str = "",
) -> Dict[str, Any]:
    """Analyze a food package/label or grocery receipt image using Gemini Vision API."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {
            "recognized": False,
            "configured": False,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [],
            "error_message": (
                "Server chưa cấu hình GEMINI_API_KEY. Hãy thêm biến môi trường GEMINI_API_KEY "
                "(lấy miễn phí tại aistudio.google.com/apikey) vào Render hoặc máy chủ cục bộ."
            ),
        }

    clean_b64, resolved_mime = _strip_data_url(image_base64, mime_type)
    if not clean_b64:
        return {
            "recognized": False,
            "configured": True,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [],
            "error_message": "Không nhận được dữ liệu ảnh (image_base64 trống).",
        }
    if len(clean_b64) > 3_800_000:
        return {
            "recognized": False,
            "configured": True,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [],
            "error_message": "Ảnh quá lớn (> 2.8MB). Vui lòng chụp lại hoặc chọn ảnh nhỏ hơn.",
        }

    cats = (catalogs or {}).get("categories") or []
    units = (catalogs or {}).get("units") or []
    locs = (catalogs or {}).get("storage_locations") or (catalogs or {}).get("locations") or []

    ref_date = (effective_date or "").strip()[:10]
    if not _ISO_DATE_RE.match(ref_date):
        ref_date = datetime.now().strftime("%Y-%m-%d")

    cat_text = ", ".join(f"{c['category_id']}:{c['category_name']}" for c in cats[:30])
    unit_text = ", ".join(f"{u['unit_id']}:{u['unit_name']}" for u in units[:30])
    loc_text = ", ".join(
        f"{l['location_id']}:{l['location_name']}({l.get('area_type', '')})" for l in locs[:30]
    )

    prompt = (
        "Bạn là trợ lý nhận diện thực phẩm gia đình Việt Nam từ ảnh bao bì, thực phẩm tươi hoặc hóa đơn.\n"
        f"Ngày tham chiếu hiện tại: {ref_date}.\n"
        f"Danh sách category_id hợp lệ: [{cat_text}].\n"
        f"Danh sách unit_id hợp lệ: [{unit_text}].\n"
        f"Danh sách location_id hợp lệ: [{loc_text}].\n"
        "Hãy phân tích ảnh và trả về DUY NHẤT 1 JSON object theo đúng cấu trúc:\n"
        "{\n"
        '  "recognized": true/false,\n'
        '  "confidence": 0.0..1.0,\n'
        '  "raw_ocr_lines": ["dòng chữ/đặc điểm nhận diện chính 1", "..."],\n'
        '  "food_name": "Tên thực phẩm ngắn gọn tiếng Việt",\n'
        '  "brand": "Thương hiệu nếu có, không có để chuỗi rỗng",\n'
        '  "category_id": <int trong danh sách category_id>,\n'
        '  "unit_id": <int trong danh sách unit_id>,\n'
        '  "suggested_quantity": <number > 0>,\n'
        '  "suggested_location_id": <int trong danh sách location_id phù hợp bảo quản nhất>,\n'
        '  "expiry_date": "YYYY-MM-DD (đọc từ HSD/EXP trên nhãn; nếu không thấy trên ảnh thì ước lượng hợp lý từ ngày tham chiếu)",\n'
        '  "suggested_shelf_life_days": <int số ngày bảo quản ước tính>,\n'
        '  "description": "Ghi chú ngắn về quy cách/tình trạng sản phẩm",\n'
        '  "error_message": "Chỉ điền nếu recognized=false (ảnh mờ/không phải thực phẩm)"\n'
        "}\n"
        "Nếu là ảnh hóa đơn có nhiều món, hãy chọn món thực phẩm tươi/chính nổi bật nhất và ghi chú thêm vào raw_ocr_lines."
    )

    env_model = os.environ.get("GEMINI_VISION_MODEL", "").strip()
    models_to_try: List[str] = []
    if env_model:
        models_to_try.append(env_model)
    for m in _DEFAULT_MODELS:
        if m not in models_to_try:
            models_to_try.append(m)

    api_response: Optional[Dict[str, Any]] = None
    used_model = models_to_try[0]
    last_err = ""
    for model in models_to_try:
        used_model = model
        try:
            api_response = _call_gemini_rest(api_key, model, prompt, clean_b64, resolved_mime)
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:240]
            last_err = f"Gemini HTTP {exc.code}: {detail}"
            LOGGER.warning("Gemini model %s failed (%s)", model, exc.code)
            if exc.code in (400, 404):
                continue
            if exc.code in (401, 403):
                return {
                    "recognized": False,
                    "configured": True,
                    "confidence": 0.0,
                    "source_label": file_name or "Ảnh tải lên",
                    "raw_ocr_lines": [],
                    "error_message": "GEMINI_API_KEY không hợp lệ hoặc chưa được cấp quyền.",
                }
            if exc.code == 429:
                return {
                    "recognized": False,
                    "configured": True,
                    "confidence": 0.0,
                    "source_label": file_name or "Ảnh tải lên",
                    "raw_ocr_lines": [],
                    "error_message": "Gemini API tạm hết hạn mức miễn phí (429). Vui lòng thử lại sau ít phút.",
                }
            break
        except Exception as exc:
            last_err = str(exc)
            LOGGER.warning("Gemini Vision call failed on %s: %s", model, exc)
            break

    if not api_response:
        return {
            "recognized": False,
            "configured": True,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [],
            "error_message": f"Không thể gọi Gemini Vision API ({last_err or 'lỗi mạng'}).",
        }

    candidates = api_response.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    raw_text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
    if not raw_text:
        return {
            "recognized": False,
            "configured": True,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [],
            "error_message": "AI không trích xuất được nội dung từ ảnh. Vui lòng chụp rõ nét hơn.",
        }

    try:
        parsed = _extract_json_object(raw_text)
    except Exception as exc:
        return {
            "recognized": False,
            "configured": True,
            "confidence": 0.0,
            "source_label": file_name or "Ảnh tải lên",
            "raw_ocr_lines": [raw_text[:180]],
            "error_message": f"Không phân tích được kết quả AI ({exc}).",
        }

    if not parsed.get("recognized", True) or not str(parsed.get("food_name") or "").strip():
        return {
            "recognized": False,
            "configured": True,
            "confidence": float(parsed.get("confidence") or 0.1),
            "source_label": f"Gemini Vision ({used_model})",
            "raw_ocr_lines": [str(x) for x in (parsed.get("raw_ocr_lines") or [])][:6],
            "error_message": str(
                parsed.get("error_message")
                or "Ảnh không rõ hoặc không phải thực phẩm/hóa đơn. Vui lòng chụp lại hoặc nhập tay."
            ),
        }

    valid_cat_ids = {int(c["category_id"]) for c in cats} if cats else {1}
    valid_unit_ids = {int(u["unit_id"]) for u in units} if units else {1}
    valid_loc_ids = {int(l["location_id"]) for l in locs} if locs else {1}

    def _clamp_id(val: Any, valid_set: set[int], default_id: int) -> int:
        try:
            iv = int(val)
            if iv in valid_set:
                return iv
        except (TypeError, ValueError):
            pass
        return default_id

    cat_id = _clamp_id(parsed.get("category_id"), valid_cat_ids, min(valid_cat_ids))
    unit_id = _clamp_id(parsed.get("unit_id"), valid_unit_ids, min(valid_unit_ids))
    loc_id = _clamp_id(parsed.get("suggested_location_id"), valid_loc_ids, min(valid_loc_ids))

    try:
        qty = float(parsed.get("suggested_quantity") or 1)
        if qty <= 0 or qty > 10000:
            qty = 1.0
    except (TypeError, ValueError):
        qty = 1.0

    try:
        shelf_days = int(parsed.get("suggested_shelf_life_days") or 5)
        if shelf_days < 1 or shelf_days > 1825:
            shelf_days = 5
    except (TypeError, ValueError):
        shelf_days = 5

    raw_exp = str(parsed.get("expiry_date") or "").strip()[:10]
    expiry_date = raw_exp if _ISO_DATE_RE.match(raw_exp) else _shift_iso_date(ref_date, shelf_days)

    try:
        confidence = max(0.05, min(0.99, float(parsed.get("confidence") or 0.85)))
    except (TypeError, ValueError):
        confidence = 0.85

    ocr_lines = [str(x).strip() for x in (parsed.get("raw_ocr_lines") or []) if str(x).strip()][:6]
    if not ocr_lines:
        ocr_lines = [f"AI ({used_model}) đã nhận diện từ {file_name or 'ảnh chụp'}"]

    return {
        "recognized": True,
        "configured": True,
        "confidence": round(confidence, 2),
        "source_label": f"Gemini Vision ({used_model})",
        "raw_ocr_lines": ocr_lines,
        "suggested_fields": {
            "food_name": str(parsed.get("food_name")).strip()[:140],
            "category_id": cat_id,
            "brand": str(parsed.get("brand") or "").strip()[:80],
            "unit_id": unit_id,
            "suggested_quantity": round(qty, 2),
            "suggested_shelf_life_days": shelf_days,
            "expiry_date": expiry_date,
            "description": str(parsed.get("description") or "").strip()[:240],
            "suggested_location_id": loc_id,
        },
    }
