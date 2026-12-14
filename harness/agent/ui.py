"""Tiện ích thuần Python dùng chung: nhận diện bối cảnh và trường biểu mẫu theo nhãn WAI-ARIA."""
from __future__ import annotations

import re
from typing import Any, Mapping

ROOM_REGION = "Căn phòng"
INVISIBLE_OPACITY = 0.05
CLOSE_PREFIX = "Cất lại"

_ROOM_PATTERNS: tuple[tuple[str, str], ...] = (
    ("thu_ngan", r"thu ngân|khay ví|sổ giao dịch|cổng chính"),
    ("khi_ap", r"khí áp|quy chế|hồ sơ"),
    ("muc_luc", r"(?:khóa|khoá) đồng|ngăn thẻ|tờ dặn|đèn "),
    ("tien_sanh", r"kiểm thẻ"),
)


def refs_of(snapshot: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]


def find_ref(snapshot: Mapping[str, Any], ref: str) -> Mapping[str, Any] | None:
    return next((r for r in refs_of(snapshot) if r.get("ref") == ref), None)


def is_visible(item: Mapping[str, Any]) -> bool:
    opacity = item.get("opacity")
    return opacity is None or float(opacity) >= INVISIBLE_OPACITY


def search(pattern: str, text: Any) -> bool:
    return bool(re.search(pattern, str(text or ""), re.IGNORECASE))


def buttons(snapshot: Mapping[str, Any], pattern: str, *, region: str = "") -> list[Mapping[str, Any]]:
    """Các nút HIỂN THỊ có tên khớp `pattern` (tùy chọn: đúng vùng chứa)."""
    return [
        r for r in refs_of(snapshot)
        if r.get("role") == "button" and is_visible(r) and search(pattern, r.get("name"))
        and (not region or r.get("region") == region)
    ]


def only(items: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """Chỉ trả phần tử khi nó là duy nhất, để không bao giờ chọn bừa giữa các nút trùng tên."""
    return items[0] if len(items) == 1 else None


def close_button(snapshot: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return only(buttons(snapshot, "^" + CLOSE_PREFIX))


def otp_input(snapshot: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next((r for r in refs_of(snapshot) if r.get("autocomplete") == "one-time-code"), None)


def room_kind(snapshot: Mapping[str, Any]) -> str:
    """Loại phòng suy từ đồ vật và cấu trúc trang, không phụ thuộc thứ tự phòng."""
    refs = refs_of(snapshot)
    if otp_input(snapshot) is not None:
        return "thu_ngan"
    # Bỏ cửa dẫn sang phòng khác: tên cửa nhắc tên phòng KẾ TIẾP, không phải phòng hiện tại.
    props = " | ".join(
        str(r.get("name") or "") for r in refs
        if r.get("region") == ROOM_REGION and not search("^cửa ", r.get("name"))
    )
    for kind, pattern in _ROOM_PATTERNS:
        if search(pattern, props):
            return kind
    if any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"
    if sum(1 for r in refs if r.get("role") == "img") >= 3:
        return "muc_luc"
    return ""


def field_of(item: Mapping[str, Any]) -> str:
    """Nhãn trường nghiệp vụ, cùng quy ước với bộ suy `field` của runtime."""
    name = str(item.get("name") or "")
    role = str(item.get("role") or "")
    if item.get("autocomplete") == "one-time-code":
        return "otp_code"
    if item.get("input_type") == "password":
        return "password"
    if role == "combobox":
        options = [str(o) for o in (item.get("options") or [])]
        if search("mã tem", name) or any(re.match(r"^LC-\d+$", o) for o in options):
            return "artifact_stamp"
        if search("nguồn ví", name):
            return "wallet_source"
        if search("bao gói", name):
            return "package"
        if search("ngăn tủ", name):
            return "cabinet"
    if role == "checkbox" and search("cam kết", name):
        return "return_pledge"
    if role == "textbox":
        if search("tài khoản", name):
            return "receiver"
        if search("số tiền|mức cọc", name):
            return "amount"
        if search("phiếu", name):
            return "booking"
        if search("thành viên|số thẻ|bạn đọc", name):
            return "member_id"
    return ""


def is_pay_button(item: Mapping[str, Any]) -> bool:
    return item.get("role") == "button" and search("thanh toán", item.get("name"))


def action_on(item: Mapping[str, Any], action_type: str, reason: str, **extra: Any) -> dict[str, Any]:
    """Dựng dict hành động từ đúng phần tử đã quan sát."""
    act: dict[str, Any] = {
        "type": action_type,
        "ref": item.get("ref", ""),
        "name": item.get("name", ""),
        "role": item.get("role", ""),
        "region": item.get("region", ""),
        "reason": reason,
    }
    act.update(extra)
    return act


_VALUE_SHAPES = {
    "artifact_stamp": re.compile(r"^LC-\d+$"),
    "receiver": re.compile(r"^TK-[\w-]+$", re.IGNORECASE),
    "amount": re.compile(r"^\d[\d.,]{3,}\s*(?:đ|vnd)?$", re.IGNORECASE),
}


def verified_values(memory: Mapping[str, Any] | None, field: str) -> list[str]:
    """Giá trị đang hiệu lực trong `verified_facts` đúng dạng của trường, không phụ thuộc tên khóa."""
    facts = (memory or {}).get("verified_facts")
    entries = facts.values() if isinstance(facts, Mapping) else (facts or [])
    shape = _VALUE_SHAPES[field]
    found: list[str] = []
    for entry in entries:
        item = entry if isinstance(entry, Mapping) else {"value": entry}
        if str(item.get("status") or "verified_active") not in ("verified_active", "verified"):
            continue
        value = str(item.get("value") or "").strip()
        if shape.match(value):
            found.append(value)
    return found
