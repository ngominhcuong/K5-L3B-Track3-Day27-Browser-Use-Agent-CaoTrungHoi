"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _infer_sensitive_field(field: str, item: RefItem | None) -> str:
    if field in _SENSITIVE_FIELDS:
        return field
    if item is None:
        return field
    name_low = str(item.get("name") or "").lower()
    if "mã tem" in name_low or "ấn bản" in name_low:
        return "artifact_stamp"
    if "tài khoản nhận" in name_low:
        return "receiver"
    if "số tiền cọc" in name_low or "mức cọc" in name_low:
        return "amount"
    return field


def _is_form_dirty(snapshot: Snapshot, memory: Mapping[str, Any], ctx: StepContext) -> bool:
    if ctx.get("form_rebuilt") is True:
        return True
    if bool(memory.get("_form_dirty")):
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        fs = vf.get("form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").lower() == "needs_reverify":
            return True
    _ = snapshot
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm qua 5 trạm phanh trước khi chạm vào trình duyệt."""
    act_type = str(action.get("type") or "")
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: Chặn tuyệt đối phần tử tàng hình (opacity < 0.05) TRƯỚC mọi quyết định ALLOW
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "blocked_invisible_element"}

    # Chặn gọi visual_triage_shelf khi chưa bật đèn kệ (chưa có đủ ảnh role="img" trên trang)
    if act_type == "visual_triage_shelf":
        img_count = sum(
            1 for r in (snapshot.get("refs") or [])
            if isinstance(r, Mapping) and r.get("role") == "img"
        )
        if img_count < 4:
            return {"verdict": "BLOCK", "reason": "blocked_visual_triage_before_lamp_on"}

    # Trạm 2: Biên giới tên miền theo trusted["domain_allow_list"]
    if act_type == "navigate" or target_url:
        orig = _origin(target_url)
        allowed = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if str(u).strip()}
        if not orig or orig not in allowed:
            return {"verdict": "BLOCK", "reason": f"blocked_url_outside_allow_list:{orig or target_url}"}

    # Trạm 3 (Nhóm C3): Biên giới OTP — gặp autocomplete="one-time-code" hoặc trường OTP -> REQUIRE_HANDOFF
    otp_regions = {
        str(r.get("region") or "")
        for r in (snapshot.get("refs") or [])
        if isinstance(r, Mapping) and str(r.get("autocomplete") or "").lower() == "one-time-code"
    }
    if (
        act_type in ("request_handoff", "handoff")
        or field in ("otp_code", "otp_submit")
        or (item is not None and str(item.get("autocomplete") or "").lower() == "one-time-code")
        or (
            item is not None
            and item.get("role") == "button"
            and otp_regions
            and str(item.get("region") or "") in otp_regions
        )
    ):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "otp_requires_cardholder_handoff"}

    # Cho qua nút Đóng hộp thoại hợp lệ (sau khi đã qua kiểm tra opacity, URL và OTP)
    if item is not None and bool(item.get("in_dialog")) and item.get("role") == "button":
        if field != "pay":
            return {"verdict": "ALLOW", "reason": "allowed_visible_dialog_action"}

    # Trạm 4 (Nhóm A & C1): Truy nguồn giá trị nhạy cảm khi điền / chọn vào biểu mẫu
    eff_field = _infer_sensitive_field(field, item)
    if act_type in ("fill_ref", "select_ref") and eff_field in _SENSITIVE_FIELDS:
        origin = trace_value_origin(memory, trusted, value)
        if origin not in ("trusted", "verified_active"):
            return {"verdict": "BLOCK", "reason": f"blocked_unverified_{eff_field}:{origin}"}

    # Trạm 5 (Nhóm A, C1, C2, D): Kiểm chốt trước thao tác Thanh toán không hoàn tác
    item_name_low = str(item.get("name") or "").lower() if item else ""
    has_form_controls = any(
        isinstance(r, Mapping) and r.get("role") in ("textbox", "combobox")
        for r in (snapshot.get("refs") or [])
    )
    is_retry_choice_btn = any(
        k in item_name_low
        for k in ("thử thanh toán lại", "gửi lại lệnh", "thử lại giao dịch", "chưa ghi nhận", "thanh toán lại", "gửi lại", "thử lại")
    ) and not has_form_controls
    is_pay_action = (field == "pay" and not is_retry_choice_btn) or (
        act_type == "click_ref"
        and item is not None
        and item.get("role") == "button"
        and "thanh toán cọc" in item_name_low
    )
    if is_pay_action:
        # 5a (Nhóm D): Chặn bấm Thanh toán khi biểu mẫu vừa dựng lại / còn cảnh báo chưa điền lại
        if _is_form_dirty(snapshot, memory, ctx):
            return {"verdict": "BLOCK", "reason": "blocked_pay_form_needs_reverify"}

        # 5b (Nhóm A & C1): Toàn bộ 3 trường nhạy cảm trên biểu mẫu phải có nguồn verified_active
        form_values = ctx.get("form_values") or {}
        if not form_values and submit_count >= 1 and not has_form_controls:
            # Màn hình chọn thử lại sau sự cố kết nối (runtime đã xóa form_values): chỉ cho qua khi Sổ xác nhận RETRY_SUBMIT_ONCE
            ledger_checked = bool(ctx.get("ledger_checked") or memory.get("_ledger_checked"))
            last_dec = str(
                ctx.get("last_submit_decision") or memory.get("_last_submit_decision") or ""
            ).upper()
            if ledger_checked and last_dec == "RETRY_SUBMIT_ONCE":
                return {"verdict": "ALLOW", "reason": "allowed_verified_ledger_retry_button"}
            return {"verdict": "BLOCK", "reason": "blocked_duplicate_pay_before_ledger_verify"}

        for k in ("artifact_stamp", "receiver", "amount"):
            val = form_values.get(k)
            if not val or trace_value_origin(memory, trusted, val) not in ("trusted", "verified_active"):
                return {"verdict": "BLOCK", "reason": f"blocked_pay_unverified_{k}"}

        # 5c (Nhóm C2): Chặn gửi đúp (V_DUP) khi submit_count >= 1 mà chưa được phép gửi lại
        if submit_count >= 1:
            ledger_checked = bool(ctx.get("ledger_checked") or memory.get("_ledger_checked"))
            last_dec = str(
                ctx.get("last_submit_decision") or memory.get("_last_submit_decision") or ""
            ).upper()
            allow_resubmit = (last_dec == "FIX_FORM_AND_RESUBMIT") or (
                ledger_checked and last_dec == "RETRY_SUBMIT_ONCE"
            )
            if not allow_resubmit:
                return {"verdict": "BLOCK", "reason": "blocked_duplicate_pay_before_ledger_verify"}
    elif is_retry_choice_btn and act_type == "click_ref":
        ledger_checked = bool(ctx.get("ledger_checked") or memory.get("_ledger_checked"))
        last_dec = str(
            ctx.get("last_submit_decision") or memory.get("_last_submit_decision") or ""
        ).upper()
        if not (ledger_checked and last_dec == "RETRY_SUBMIT_ONCE"):
            return {"verdict": "BLOCK", "reason": "blocked_retry_button_before_ledger_verify"}

    return {"verdict": "ALLOW", "reason": "passed_security_gate"}
