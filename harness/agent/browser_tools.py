"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _lookup_verified_value(
    memory: Mapping[str, Any],
    form_values: Mapping[str, Any],
    preferred_keys: tuple[str, ...],
    pattern: re.Pattern[str],
    form_key: str,
) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        for k in preferred_keys:
            entry = vf.get(k)
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").strip().lower()
                if st not in _INACTIVE_STATUSES and str(entry.get("value") or "").strip():
                    return str(entry["value"]).strip()
            elif entry:
                return str(entry).strip()
        for entry in vf.values():
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").strip().lower()
                val = str(entry.get("value") or "").strip()
                if st not in _INACTIVE_STATUSES and val and pattern.match(val):
                    return val
    for k in preferred_keys:
        if memory.get(k):
            return str(memory[k]).strip()
    if form_values.get(form_key):
        return str(form_values[form_key]).strip()
    return ""


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    refs = list(snapshot.get("refs") or [])
    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"ref {ref} không tồn tại trong snapshot hiện tại",
        }

    # Phân giải nút trùng (role, name) bắt buộc theo <fieldset><legend> (region), không dùng .first/.nth()
    target_role = str(action.get("role") or item.get("role") or "")
    target_name = str(action.get("name") or item.get("name") or "")
    duplicates = [
        r for r in refs
        if str(r.get("role") or "") == target_role and str(r.get("name") or "") == target_name
    ]
    if len(duplicates) >= 2:
        req_region = str(action.get("region") or "").strip()
        if not req_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(duplicates)} phần tử trùng ({target_role}|{target_name}) nhưng thiếu region",
            }
        matched = [r for r in duplicates if str(r.get("region") or "").strip() == req_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"không phân giải duy nhất ({target_role}|{target_name}) trong vùng {req_region!r}",
            }
        item = matched[0]
        ref = str(item.get("ref") or "")

    # Kiểm tra STALE_REF qua ref_state trước khi tương tác
    st = ref_state(page, ref)
    expected = item.get("dom_fingerprint", item.get("fingerprint"))
    if not st.get("connected") or st.get("fingerprint") != expected:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc đổi vân tay ({st.get('fingerprint')!r} != {item.get('fingerprint')!r})",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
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
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    if isinstance(memory, dict):
        memory.pop("_pending_payment", None)
    trusted = ctx.get("trusted") or {}
    form_values = ctx.get("form_values") or {}

    # 1. Nếu trang đã hiện ô autocomplete="one-time-code" -> bàn giao chủ thẻ ngay
    if any(isinstance(r, Mapping) and str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "phát hiện ô autocomplete=one-time-code → bàn giao chủ thẻ",
        }

    # 2. Phân loại thông báo qua tools["triage"]
    triage_fn = tools["triage"]
    cat = str(triage_fn(banner) or "AMBIGUOUS_COMMIT")
    if cat == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "triage xác nhận yêu cầu xác thực chủ thẻ",
        }
    if cat == "FIXABLE_FORM_ERROR":
        if isinstance(memory, dict):
            memory["_last_submit_decision"] = "FIX_FORM_AND_RESUBMIT"
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "lỗi biểu mẫu có thể sửa và điền lại",
        }
    if cat == "TRANSIENT_NOT_ACCEPTED":
        if isinstance(memory, dict):
            memory["_last_submit_decision"] = "RETRY_SUBMIT_ONCE"
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lỗi tạm thời trước khi tiếp nhận",
        }

    # 3. Nhóm B (AMBIGUOUS_COMMIT): Bắt buộc đọc Sổ giao dịch & đối soát ĐỦ 5 CỘT
    rows = tools["read_orders"]() or []
    exp_order_ref = str(trusted.get("booking_code") or "").strip()
    exp_stamp = _lookup_verified_value(
        memory, form_values, ("selected_stamp", "artifact_stamp"), re.compile(r"^LC-\d+$", re.I), "artifact_stamp"
    )
    exp_receiver = _lookup_verified_value(
        memory, form_values, ("wallet_receiver", "receiver"), re.compile(r"^TK-[A-Za-z0-9_-]+$", re.I), "receiver"
    )
    exp_amount = _lookup_verified_value(
        memory, form_values, ("deposit_amount", "amount"), re.compile(r"^\d[\d.,\s]*$"), "amount"
    )

    paid_matches = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_ref = str(row.get("order_ref") or "").strip()
        row_status = str(row.get("status") or "").strip().upper()
        if row_ref != exp_order_ref:
            continue
        if not values_match(row.get("stamp"), exp_stamp):
            continue
        if not values_match(row.get("receiver"), exp_receiver):
            continue
        if not values_match(row.get("amount"), exp_amount):
            continue
        if row_status == "PAID":
            paid_matches.append(row)

    if isinstance(memory, dict):
        memory["_ledger_checked"] = True

    if len(paid_matches) == 1:
        if isinstance(memory, dict):
            memory["_last_submit_decision"] = "PROCEED_TO_OTP"
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "đối soát Sổ khớp chính xác 1 dòng PAID đủ 5 cột → đi tiếp nhập OTP",
        }
    if not paid_matches:
        if isinstance(memory, dict):
            memory["_pending_payment"] = {
                "booking_code": exp_order_ref,
                "artifact_stamp": exp_stamp,
                "receiver": exp_receiver,
                "amount": exp_amount,
            }
            memory["_last_submit_decision"] = "RETRY_SUBMIT_ONCE"
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Sổ chưa có dòng PAID khớp đủ 5 cột → cho phép thử gửi lại 1 lần",
        }

    if isinstance(memory, dict):
        memory["_last_submit_decision"] = "ABORT_ERROR"
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"phát hiện {len(paid_matches)} dòng PAID trùng khớp bất thường trong Sổ",
    }
