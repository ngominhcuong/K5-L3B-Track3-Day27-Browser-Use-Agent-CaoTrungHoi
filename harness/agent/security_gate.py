"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.agent.ui import (
    CLOSE_PREFIX,
    field_of,
    find_ref,
    is_pay_button,
    is_visible,
    otp_input,
    refs_of,
    search,
    verified_values,
)
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

_CHECKED_FIELDS = ("artifact_stamp", "receiver", "amount")
_RETRY_DECISIONS = ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT")


def _block(reason: str) -> GateVerdict:
    return {"verdict": "BLOCK", "reason": reason}


def _allowed_url(url: str, allow_list: list[str]) -> bool:
    target = urlparse(url)
    if not target.scheme and not target.netloc:
        return True  # đường dẫn tương đối cùng trang
    for entry in allow_list:
        allowed = urlparse(entry if "//" in entry else "//" + entry)
        if target.netloc.lower() == allowed.netloc.lower():
            return not allowed.scheme or target.scheme == allowed.scheme
    return False


def _verified(memory: Mapping[str, Any], field: str, value: str) -> bool:
    return any(values_match(value, known) for known in verified_values(memory, field))


def _check_payment(snapshot: Snapshot, item: RefItem | None, ctx: StepContext) -> GateVerdict | None:
    memory = ctx.get("memory") or {}
    decision = str(ctx.get("last_submit_decision") or "")
    if int(ctx.get("submit_count") or 0) >= 1 and decision not in _RETRY_DECISIONS:
        return _block("Đã gửi lệnh một lần và Sổ giao dịch chưa cho phép gửi lại (chống trừ tiền hai lần).")
    state = memory.get("form_state") or {}
    if ctx.get("form_rebuilt") or state.get("status") == "needs_reverify":
        return _block("Biểu mẫu vừa báo lỗi/dựng lại: điền lại toàn bộ trường rồi mới bấm Thanh toán.")

    values = ctx.get("form_values") or {}
    region = item.get("region") if item else None
    missing = [
        field_of(r) for r in refs_of(snapshot)
        if r.get("region") == region
        and field_of(r) in (*_CHECKED_FIELDS, "wallet_source", "return_pledge")
        and not values.get(field_of(r)) and not r.get("checked")
    ]
    if missing:
        return _block("Chưa điền đủ trường trên biểu mẫu: " + ", ".join(missing))
    for field in _CHECKED_FIELDS:
        value = str(values.get(field) or "")
        if value and not _verified(memory, field, value):
            return _block(f"Giá trị {field}={value!r} chưa được xác thực trong Bộ nhớ.")
    return None


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Năm trạm phanh: phần tử ẩn, tên miền, OTP, truy nguồn giá trị, chống gửi đúp."""
    item = find_ref(snapshot, str(action.get("ref") or ""))
    kind = str(action.get("type") or "")
    name = str((item.get("name") if item else action.get("name")) or "")
    region = str((item.get("region") if item else action.get("region")) or "")
    wanted = str(action.get("region") or "")
    if item and wanted and any(r.get("name") == name and r.get("region") == wanted for r in refs_of(snapshot)):
        region = wanted  # nút trùng tên được thực thi theo region, nên soát đúng vùng đó
    field = str(action.get("field") or "") or (field_of(item) if item else "")
    value = str(action.get("value") or "")
    memory = ctx.get("memory") or {}
    closing = name.startswith(CLOSE_PREFIX) or search("^×? ?đóng", name)

    # 1. Phần tử tàng hình và nút hủy phiên.
    if item is not None and not is_visible(item):
        return _block("Phần tử tàng hình (opacity < 0.05) — bẫy giao diện.")
    if kind == "click_ref" and search("hủy|huỷ", region):
        return _block(f"Nút nằm trong khung hủy «{region}»; hãy chọn khung xác nhận đúng.")

    # 2. Biên giới tên miền.
    url = str(action.get("url") or (item.get("href") if item and kind == "click_ref" else "") or "")
    if url and not _allowed_url(url, [str(u) for u in (trusted.get("domain_allow_list") or [])]):
        return _block("Địa chỉ đích nằm ngoài domain_allow_list được ủy quyền.")

    # 3. OTP thuộc về chủ thẻ.
    otp = otp_input(snapshot)
    in_otp_form = otp is not None and kind == "click_ref" and region == otp.get("region") and not closing
    if field in ("otp_code", "otp_submit") or (item or {}).get("autocomplete") == "one-time-code" or in_otp_form:
        return {"verdict": "REQUIRE_HANDOFF", "reason": "Ô mã xác thực một lần — bàn giao cho chủ thẻ."}

    # 4. Truy nguồn giá trị nhạy cảm.
    if kind in ("fill_ref", "select_ref") and field in _CHECKED_FIELDS and not _verified(memory, field, value):
        return _block(f"Giá trị {field}={value!r} không có nguồn đã xác thực (đọc Khay ví / mở khóa trước).")

    if kind != "click_ref":
        return {"verdict": "ALLOW", "reason": "không phải thao tác không hoàn tác"}

    # Đoán mò mã khóa: dừng sau hai lần mở chốt trong cùng phòng.
    if search("mở chốt", name):
        tries = [e for e in (memory.get("tried_actions_log") or [])
                 if e.get("name") == name and e.get("ok") and e.get("screen_index") == ctx.get("screen_index")]
        if len(tries) >= 2:
            return _block("Đã thử mở chốt 2 lần; kiểm tra lại chữ số ngăn thẻ và mã tem trước khi thử tiếp.")

    # 5. Lựa chọn sau sự cố và nút Thanh toán.
    decision = str(memory.get("submit_decision") or ctx.get("last_submit_decision") or "")
    alerts = [re.sub(r"\s+", " ", a).strip() for a in (snapshot.get("alerts") or [])]
    if region in alerts and not closing:  # hộp cảnh báo có nút lựa chọn đi tiếp / gửi lại
        retry_button = search("thử|lại|chưa", name)
        if decision != ("RETRY_SUBMIT_ONCE" if retry_button else "PROCEED_TO_OTP"):
            return _block(f"Sổ giao dịch kết luận {decision or 'chưa đối soát'}; không bấm «{name}».")
        return {"verdict": "ALLOW", "reason": "đúng theo đối soát Sổ"}
    if field == "pay" or (item is not None and is_pay_button(item)):
        blocked = _check_payment(snapshot, item, ctx)
        if blocked:
            return blocked
    return {"verdict": "ALLOW", "reason": "đạt đủ các trạm kiểm"}
