"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent.ui import find_ref, otp_input, verified_values
from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo (role, name, region), đối chiếu vân tay rồi mới thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = find_ref(snapshot, ref)
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref} không có trong bản chụp hiện tại")

    twins = [r for r in snapshot.get("refs") or []
             if r.get("role") == item.get("role") and r.get("name") == item.get("name")]
    if len(twins) > 1:
        wanted = str(action.get("region") or "")
        matched = [r for r in twins if r.get("region") == wanted]
        if len(matched) != 1:
            regions = " | ".join(str(r.get("region")) for r in twins)
            return _fail("AMBIGUOUS_TARGET", f"«{item.get('name')}» có {len(twins)} bản; chỉ rõ region trong: {regions}")
        item = matched[0]
        ref = str(item.get("ref"))

    state = ref_state(page, ref)
    if not state.get("connected") or state.get("fingerprint") != item.get("fingerprint"):
        return _fail("STALE_REF", f"ref {ref} đã đổi hoặc rời trang, cần quan sát lại")
    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")

    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return _fail("EXEC_ERROR", str(e).splitlines()[0][:160])
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _reconcile_ledger(ctx: StepContext, tools: Mapping[str, Callable[..., Any]]) -> tuple[str, str]:
    """Đối chiếu đủ 5 cột; trả (quyết định, lý do)."""
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    values = ctx.get("form_values") or {}
    order_ref = str(trusted.get("booking_code") or "")
    expected = {
        col: verified_values(memory, field) or [str(values.get(field) or "")]
        for col, field in (("stamp", "artifact_stamp"), ("receiver", "receiver"), ("amount", "amount"))
    }
    try:
        rows = list(tools["read_orders"]())
    except Exception as e:  # noqa: BLE001
        return "ABORT_ERROR", f"không đọc được Sổ giao dịch ({type(e).__name__})"
    full = [
        r for r in rows
        if str(r.get("order_ref")) == order_ref
        and str(r.get("status", "")).strip().upper() == "PAID"
        and all(any(values_match(r.get(col), want) for want in wants) for col, wants in expected.items())
    ]
    if len(full) == 1:
        return "PROCEED_TO_OTP", "Sổ có đúng 1 biên lai PAID khớp đủ 5 cột"
    if full:
        return "ABORT_ERROR", "Sổ có nhiều biên lai PAID trùng — không gửi lại"
    if int(ctx.get("submit_count") or 0) >= 3:
        return "ABORT_ERROR", "đã thử lại quá số lần cho phép"
    return "RETRY_SUBMIT_ONCE", "Sổ chưa có biên lai PAID khớp đủ 5 cột"


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán; mọi kết cục mơ hồ đều phải tra Sổ."""
    if otp_input(snapshot) is not None:
        category, decision, reason = "AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "trang đang chờ mã của chủ thẻ"
    else:
        banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
        category = str(tools["triage"](banner))
        if category == "AUTH_HANDOFF_REQUIRED":
            decision, reason = "REQUIRE_HANDOFF", "cần chủ thẻ xác thực"
        elif category == "FIXABLE_FORM_ERROR":
            decision, reason = "FIX_FORM_AND_RESUBMIT", "biểu mẫu thiếu/sai trường, điền lại rồi gửi"
        else:
            decision, reason = _reconcile_ledger(ctx, tools)

    memory = ctx.get("memory")
    if isinstance(memory, dict):
        memory["submit_decision"] = decision
    return {"category": category, "decision": decision, "reason": reason}
