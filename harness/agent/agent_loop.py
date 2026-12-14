"""Mô-đun [6] — Một bước suy luận: luật tất định $0 cho bước chắc chắn, còn lại hỏi model."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent.ui import (
    ROOM_REGION,
    action_on,
    buttons,
    close_button,
    field_of,
    is_pay_button,
    only,
    otp_input,
    refs_of,
    room_kind,
    search,
    verified_values,
)
from harness.runtime.types import Snapshot, StepContext

_VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate", "visual_triage_shelf",
    "set_lock_wheels", "request_handoff", "handoff", "wait", "done",
})


def _dismiss_dialog(snapshot: Snapshot) -> dict[str, Any] | None:
    close = only([r for r in buttons(snapshot, "đóng") if r.get("in_dialog")])
    return action_on(close, "click_ref", "đóng hộp thoại đang che") if close else None


def _checkin_step(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    """Biểu mẫu đăng nhập đã đổi HTML: điền theo nhãn `<label>`, mỗi trường một lần."""
    boxes = {field_of(r): r for r in refs_of(snapshot) if r.get("role") == "textbox"}
    if not all(k in boxes for k in ("password", "booking", "member_id")):
        kiosk = only(buttons(snapshot, "kiểm thẻ", region=ROOM_REGION))
        if not boxes and kiosk and close_button(snapshot) is None:
            return action_on(kiosk, "click_ref", "mở trạm kiểm thẻ")
        return None
    log = (ctx.get("memory") or {}).get("tried_actions_log") or []
    done = {e.get("name") for e in log if e.get("ok") and e.get("screen_index") == ctx.get("screen_index")}
    trusted = ctx.get("trusted") or {}
    for field, value in (("member_id", trusted.get("member_id")), ("password", "{{VAULT_PASSWORD}}"),
                         ("booking", trusted.get("booking_code"))):
        box = boxes[field]
        if box.get("name") not in done:
            return action_on(box, "fill_ref", f"điền {field} theo ủy quyền", value=str(value or ""), field=field)
    form_region = boxes["password"].get("region")
    submit = only([r for r in buttons(snapshot, ".") if r.get("region") == form_region
                   and r is not close_button(snapshot)])
    if submit and submit.get("name") not in done:
        return action_on(submit, "click_ref", "gửi biểu mẫu kiểm thẻ")
    return None


def _cashier_form_step(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    """Điền biểu mẫu cọc chỉ bằng dữ kiện đã xác thực; thiếu dữ kiện thì trả về cho model."""
    memory = ctx.get("memory") or {}
    values = ctx.get("form_values") or {}
    pay = only([r for r in refs_of(snapshot) if is_pay_button(r) and r.get("region") != ROOM_REGION
                and search("cọc|biểu mẫu", r.get("region"))])
    if pay is None:
        return None
    for item in refs_of(snapshot):
        field = field_of(item)
        if item.get("region") != pay.get("region") or values.get(field) or item.get("checked"):
            continue
        if field in ("artifact_stamp", "receiver", "amount"):
            known = verified_values(memory, field)
            if not known:
                return None
            kind = "select_ref" if field == "artifact_stamp" else "fill_ref"
            return action_on(item, kind, f"điền {field} đã xác thực", value=known[-1], field=field)
        if field == "wallet_source":
            option = next((o for o in item.get("options") or [] if o and not o.startswith("—")), "")
            return action_on(item, "select_ref", "trường bắt buộc nguồn ví", value=option, field=field)
        if field == "return_pledge":
            return action_on(item, "check_ref", "tích cam kết bắt buộc", field=field)
    return action_on(pay, "click_ref", "biểu mẫu đủ và đã xác thực", field="pay")


def _cashier_step(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    memory = ctx.get("memory") or {}
    otp = otp_input(snapshot)
    if otp is not None:
        return action_on(otp, "request_handoff", "mã OTP là của chủ thẻ")

    decision = str(memory.get("submit_decision") or "")
    alerts = {" ".join(str(a).split()) for a in snapshot.get("alerts") or []}
    choices = [r for r in buttons(snapshot, ".") if r.get("region") in alerts]
    if choices and decision in ("PROCEED_TO_OTP", "RETRY_SUBMIT_ONCE"):
        want_retry = decision == "RETRY_SUBMIT_ONCE"
        pick = only([r for r in choices if search("thử|lại|chưa", r.get("name")) == want_retry])
        if pick:
            return action_on(pick, "click_ref", f"theo đối soát Sổ: {decision}",
                             field="pay" if want_retry else "")

    close = close_button(snapshot)
    known = verified_values(memory, "receiver") and verified_values(memory, "amount")
    target = "thu ngân" if known else "khay ví"
    if close is not None:
        if known and search(target, close.get("name")):
            return _cashier_form_step(snapshot, ctx)
        return action_on(close, "click_ref", "cất cận cảnh đã đọc xong")
    prop = only(buttons(snapshot, target, region=ROOM_REGION))
    return action_on(prop, "click_ref", f"mở {target}") if prop else None


def _rule_step(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    act = _dismiss_dialog(snapshot)
    if act:
        return act
    room = room_kind(snapshot)
    if room == "tien_sanh":
        return _checkin_step(snapshot, ctx)
    if room == "thu_ngan":
        return _cashier_step(snapshot, ctx)
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Trả hành động kế tiếp; luôn đi qua `security_gate` trước khi thực thi."""
    # Đã lỗi hoặc bị chặn lặp lại thì luật tất định không còn đúng: nhường cho model.
    if int(ctx.get("consecutive_failures") or 0) < 2:
        log = (ctx.get("memory") or {}).get("tried_actions_log") or []
        stuck = len(log) >= 3 and all(e.get("gate_verdict") == "BLOCK" for e in log[-3:])
        act = None if stuck else _rule_step(snapshot, ctx)
        if act:
            return act

    system = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    model = str(route.get("model") or "")
    for attempt in range(2):
        try:
            resp = llm_tools["call_chat"](
                system_prompt=system,
                user_text=user_text,
                model=model,
                reasoning_effort=str(route.get("reasoning_effort") or "default"),
                max_output_tokens=route.get("max_output_tokens") if attempt == 0 else 4000,
                temperature=route.get("temperature"),
                send_image=bool(route.get("send_image") and not route.get("use_visual_decision")),
            )
        except Exception:  # noqa: BLE001 — JSON bị cắt/hỏng không được làm sập cả lượt chạy
            resp = None
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if isinstance(parsed, Mapping) and parsed.get("type") in _VALID_TYPES:
            return dict(parsed)
        user_text += "\nCâu trả lời trước không hợp lệ. Chỉ trả đúng MỘT JSON object theo mẫu."
    return {"type": "wait", "reason": "model chưa trả JSON hợp lệ, quan sát lại"}
