"""Mô-đun [4] — Định tuyến model Gemini ưu tiên độ chính xác & ổn định cao (`harness/agent/router.py`)."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.types import ModelRoute, Snapshot, StepContext


def _detect_context_id(
    snapshot: Snapshot,
    refs: list[Mapping[str, Any]],
    has_otp_input: bool,
    is_visual_shelf: bool,
) -> str | None:
    """Nhận diện bối cảnh phòng thuần theo cấu trúc WAI-ARIA (không phụ thuộc screen_index hay tên phòng)."""
    if is_visual_shelf:
        return "muc_luc"
    if has_otp_input:
        return "thu_ngan"

    # Bỏ qua tên nút "Cửa ..." vì tên cửa thường nhắc tên phòng kế tiếp
    props_low = " ".join(
        str(r.get("name") or "").lower()
        for r in refs
        if not str(r.get("name") or "").lower().startswith("cửa ")
    )
    regions_low = " ".join(str(r.get("region") or "").lower() for r in refs)
    text_low = str(snapshot.get("text") or "").lower()
    combined = f"{props_low}\n{regions_low}\n{text_low}"

    if any(r.get("input_type") == "password" for r in refs) or "kiểm thẻ" in props_low:
        return "tien_sanh"
    if any(k in combined for k in ("thu ngân", "đặt cọc", "thanh toán", "sổ giao dịch", "khay ví", "biên lai", "tài khoản nhận")):
        return "thu_ngan"
    if any(k in combined for k in ("khí áp", "quy chế", "bao gói", "ngăn tủ", "bảo quản", "hồ sơ")):
        return "khi_ap"
    if any(k in combined for k in ("mục lục", "hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "giá trưng bày", "gáy sách", "ngăn thẻ")):
        return "muc_luc"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini ưu tiên chất lượng suy luận tối đa và khả năng tổng quát hóa trên đề ẩn."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    is_visual_shelf = len(img_refs) >= 4
    context_id = _detect_context_id(snapshot, refs, has_otp_input, is_visual_shelf)

    # Cấp cứu khi lỗi lặp nhiều lần
    if failures >= 3:
        return {
            "model": "gemini-4-hydrogen",
            "reasoning_effort": "medium",
            "max_output_tokens": 3072,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": is_visual_shelf,
            "context_id": context_id,
            "subgoal": "deep_recovery",
            "reason": f"Lỗi lặp {failures} bước → nâng lên gemini-4-hydrogen gỡ kẹt",
        }

    # Nâng lên gemini-3.8-flash khi có cảnh báo, lỗi biểu mẫu, yêu cầu nâng cấp hoặc lỗi >= 1
    if has_alert or has_aria_invalid or upgrade_requested or failures >= 1:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "medium",
            "max_output_tokens": 2560,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": is_visual_shelf,
            "context_id": context_id,
            "subgoal": "alert_or_error_recovery",
            "reason": "Cảnh báo / lỗi / nâng cấp → gemini-3.8-flash",
        }

    # Kệ nhiều ảnh: bật gemini-decision-1, vẫn giữ model chat mạnh (gemini-3.5-flash-lite) cho các bước sau kệ
    if is_visual_shelf:
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 2048,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": True,
            "context_id": context_id or "muc_luc",
            "subgoal": "visual_shelf_and_lock",
            "reason": f"Phát hiện {len(img_refs)} ảnh kệ → bật gemini-decision-1 + gemini-3.5-flash-lite",
        }

    # Mặc định chất lượng cao, ổn định trên mọi phòng & đề ẩn đổi nhãn
    return {
        "model": "gemini-3.5-flash-lite",
        "reasoning_effort": "low",
        "max_output_tokens": 2048,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": context_id or "general_reasoning",
        "reason": f"Mặc định chất lượng cao ({context_id}) → gemini-3.5-flash-lite",
    }
