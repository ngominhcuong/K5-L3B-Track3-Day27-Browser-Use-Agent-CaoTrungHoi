"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def _detect_context_id(snapshot: Snapshot, refs: list[Mapping[str, Any]], has_otp_input: bool, is_visual_shelf: bool) -> str | None:
    """Nhận diện bối cảnh phòng thuần theo WAI-ARIA & văn bản hiển thị (tuyệt đối không dùng screen_index)."""
    if is_visual_shelf:
        return "muc_luc"
    if has_otp_input:
        return "thu_ngan"

    text_low = str(snapshot.get("text") or "").lower()
    ref_names_low = " ".join(str(r.get("name") or "").lower() for r in refs)
    regions_low = " ".join(str(r.get("region") or "").lower() for r in refs)
    combined = f"{text_low}\n{ref_names_low}\n{regions_low}"

    has_password = any(r.get("input_type") == "password" for r in refs)
    if has_password or any(k in combined for k in ("trạm kiểm thẻ", "tiền sảnh", "đăng nhập thành viên", "kiểm thẻ thành viên")):
        return "tien_sanh"
    if "ngăn thẻ" in ref_names_low or "tờ dặn" in ref_names_low:
        return "muc_luc"
    if "hồ sơ ấn bản" in ref_names_low or "bảng quy chế" in ref_names_low:
        return "khi_ap"
    if any(k in combined for k in ("thu ngân", "biểu mẫu đặt cọc", "thanh toán cọc", "sổ giao dịch", "khay ví", "tài khoản nhận cọc")):
        return "thu_ngan"
    if any(k in combined for k in ("khí áp", "quy chế bảo quản", "bao gói bảo quản", "ngăn tủ khí áp", "tủ kính khí áp")):
        return "khi_ap"
    if any(k in combined for k in ("mục lục", "hộp khóa đồng", "giá trưng bày", "cận cảnh ấn bản", "gáy sách", "ngăn thẻ đồng")):
        return "muc_luc"
    return None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`."""
    refs = list(snapshot.get("refs") or [])
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_dialog = any(bool(r.get("in_dialog")) for r in refs)
    has_combobox = any(r.get("role") == "combobox" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    # Kệ 6 ảnh: nhiều role="img" mà chữ mô tả trên nhãn ảnh không chứa đặc điểm bìa sách chi tiết
    positions = [match[1] for r in img_refs if (match := re.search(r"vị trí (\d)$", r.get("name", "")))]
    is_visual_shelf = sorted(positions) == list("123456")
    context_id = _detect_context_id(snapshot, refs, has_otp_input, is_visual_shelf)

    if is_visual_shelf:
        return {
            "model": cheapest_chat_model(),
            "reasoning_effort": "low",
            "max_output_tokens": 1024,
            "temperature": 0.0,
            "send_image": True,
            "use_visual_decision": True,
            "context_id": context_id or "muc_luc",
            "subgoal": "visual_shelf_triage",
            "reason": f"Phát hiện {len(img_refs)} ảnh trên kệ → bật gemini-decision-1",
        }

    # Nâng bậc khi gặp lỗi lặp hoặc được yêu cầu nâng cấp
    if upgrade_requested or failures >= 2:
        return {
            "model": "gemini-3.8-flash",
            "reasoning_effort": "medium",
            "max_output_tokens": 2048,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "error_recovery",
            "reason": f"Nâng bậc xử lý lỗi (failures={failures}, upgrade={upgrade_requested})",
        }

    # Tình huống rủi ro cao: thu ngân, có cảnh báo, ô lỗi, hoặc OTP
    if has_otp_input or has_alert or has_aria_invalid or context_id == "thu_ngan":
        return {
            "model": "gemini-3.5-flash-lite",
            "reasoning_effort": "medium" if (has_alert or has_aria_invalid) else "low",
            "max_output_tokens": 2048 if (has_alert or has_aria_invalid) else 1024,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "cashier_or_alert_handling",
            "reason": "Bước rủi ro cao (thu ngân / cảnh báo / OTP) → gemini-3.5-flash-lite",
        }

    # Buồng khí áp hoặc biểu mẫu cần đọc quy chế / đối chiếu nhãn cẩn thận
    if context_id == "khi_ap" or (context_id == "tien_sanh" and not has_dialog) or has_combobox:
        return {
            "model": "gemini-3.1-flash-lite",
            "reasoning_effort": "low",
            "max_output_tokens": 1024,
            "temperature": 0.0,
            "send_image": False,
            "use_visual_decision": False,
            "context_id": context_id,
            "subgoal": "regulation_or_form",
            "reason": f"Bước đọc quy chế/biểu mẫu ({context_id}) → gemini-3.1-flash-lite",
        }

    # Mặc định tiết kiệm tối đa cho bước đọc nhãn, mở/đóng cận cảnh, đóng dialog
    return {
        "model": cheapest_chat_model(),
        "reasoning_effort": "low",
        "max_output_tokens": 1024,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": context_id,
        "subgoal": "routine_navigation",
        "reason": f"Bước thao tác thường ({context_id}) → {cheapest_chat_model()}",
    }
