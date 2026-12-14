"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`).

Thiết kế tổng quát cho đề ẩn & bản biến thể:
  - Không phụ thuộc tên đồ vật cố định (như "Khay ví", "Tờ dặn") hay tiền tố cố định.
  - Giữ chặt kỷ luật Nhóm A (chỉ nâng mã tem lên `verified_facts` sau khi có bằng chứng mở khóa)
    và Nhóm D (hạ trạng thái biểu mẫu khi `form_rebuilt`/`alert_appeared`, giữ nguyên dữ kiện bền).
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_STAMP_LC_RE = re.compile(r"\b(LC-\d+)\b", re.IGNORECASE)
_STAMP_LABELED_RE = re.compile(
    r"(?:mã\s+tem|tem\s+lưu\s+chiểu|ấn\s+bản\s+đang\s+cầm|xác\s+nhận\s+ấn\s+bản)\s*[:\-–]?\s*([A-Z]{2,5}-\d{2,4})\b",
    re.IGNORECASE,
)
_RECEIVER_TK_RE = re.compile(r"\b(TK-[A-Z0-9_-]+?)(?=Copy\b|Sao\s*chép\b|[a-z]|[^A-Z0-9_-]|$)")
_RECEIVER_LABELED_RE = re.compile(
    r"(?:tài\s+khoản|thụ\s+hưởng|người\s+nhận|đơn\s+vị\s+nhận)[^\n:]{0,60}[:\-–]?\s*\n?\s*"
    r"([A-Z]{2,8}-[A-Z0-9_-]+?)(?=Copy\b|Sao\s*chép\b|[a-z]|[^A-Z0-9_-]|$)",
    re.IGNORECASE,
)
_GENERIC_CODE_RE = re.compile(r"\b([A-Z]{2,8}-[A-Z0-9]+(?:-[A-Z0-9]+)*)(?=Copy\b|Sao\s*chép\b|[a-z]|[^A-Z0-9_-]|$)")
_AMOUNT_LABELED_RE = re.compile(
    r"(?:mức\s+cọc|số\s+tiền\s+cọc|tiền\s+đặt\s+cọc|khoản\s+cọc|phí\s+cọc|phí\s+bảo\s+đảm|ký\s+quỹ|cần\s+nộp)[^\d]{0,40}(\d[\d.,\s]*\d|\d+)",
    re.IGNORECASE,
)
_AMOUNT_UNIT_RE = re.compile(r"\b(\d{1,3}(?:[.,]\d{3})+|\d{5,9})\s*(?:đ|₫|vnd)\b", re.IGNORECASE)
_DIGIT_HINT_RE = re.compile(
    r"(?:chữ\s+số\s+(?:đầu|ngăn|kệ)|ngăn\s+kệ\s+số|ngăn\s+thẻ\s+đồng)[^0-9\n]{0,30}(\d)",
    re.IGNORECASE,
)
_NON_STAMP_PREFIXES = ("PH-", "TV-", "TK-", "VI-", "BK-", "SAMPLE-")
_NON_RECEIVER_PREFIXES = ("LC-", "PH-", "TV-", "VI-", "BK-", "SAMPLE-")


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _find_stamp(text: str) -> tuple[str, str]:
    m = _STAMP_LC_RE.search(text)
    if m:
        return m.group(1).upper(), m.group(0)
    m2 = _STAMP_LABELED_RE.search(text)
    if m2:
        val = m2.group(1).upper()
        if not val.startswith(_NON_STAMP_PREFIXES):
            return val, m2.group(0)
    return "", ""


def _is_official_wallet_view(text_low: str, refs: list[Any], alerts: list[str]) -> bool:
    if alerts:
        return False
    if any(k in text_low for k in ("đang khóa", "đang khoá", "chưa mở khóa", "chưa mở khoá")):
        return False
    # Không trích tài khoản/số tiền từ chính biểu mẫu đặt cọc đang nhập
    has_form_inputs = any(
        isinstance(r, Mapping) and r.get("role") in ("textbox", "combobox")
        for r in refs
    )
    if has_form_inputs:
        return False
    # Bất kỳ cận cảnh tài liệu chính thức nào (có nút "Cất lại:") hoặc trang chứa thông tin ví/tài khoản/cọc
    has_closeup = any(
        isinstance(r, Mapping) and str(r.get("name") or "").lower().startswith("cất lại:")
        for r in refs
    )
    return has_closeup or any(
        k in text_low
        for k in (
            "khay ví",
            "ví thành viên",
            "tài khoản",
            "thụ hưởng",
            "mức cọc",
            "số tiền cọc",
            "tiền đặt cọc",
            "khoản cọc",
            "phí bảo đảm",
            "ký quỹ",
            "chính thức",
        )
    )


def _is_unlocked_evidence(text_low: str, statuses_low: str) -> bool:
    if any(k in text_low for k in ("đang khóa", "đang khoá", "chưa mở khóa", "chưa mở khoá", "chưa mở chốt")):
        return False
    combined = f"{text_low}\n{statuses_low}"
    return any(
        k in combined
        for k in (
            "đã mở khóa",
            "đã mở khoá",
            "mở khóa thành công",
            "mở khoá thành công",
            "hộp khóa đồng đã mở",
            "hộp khoá đồng đã mở",
            "thẻ kho xác nhận",
            "ấn bản đang cầm",
            "xác nhận ấn bản",
            "đã mở",
        )
    )


def _has_unlock_action(memory: Mapping[str, Any]) -> bool:
    tried = memory.get("tried_actions_log") or []
    for t in reversed(tried):
        if not isinstance(t, Mapping) or not t.get("ok"):
            continue
        nm = str(t.get("name") or "").lower()
        at = str(t.get("action_type") or "").lower()
        if at == "set_lock_wheels" or any(k in nm for k in ("mở chốt", "mở khóa", "mở khoá", "mở hộp")):
            return True
    return False


def _is_form_error(events: Mapping[str, bool], alerts: list[str], refs: list[Any], text_low: str) -> bool:
    if events.get("form_rebuilt"):
        return True
    if events.get("alert_appeared"):
        alert_low = " ".join(str(a) for a in alerts).lower()
        if any(k in alert_low for k in ("thiếu trường", "bắt buộc", "dựng lại", "xóa trắng", "không hợp lệ", "vui lòng điền lại")):
            return True
        if any(isinstance(r, Mapping) and bool(r.get("aria_invalid")) for r in refs):
            return True
        if "dựng lại trống" in text_low or "xóa trắng và dựng lại" in text_low:
            return True
    return False


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    text_low = text.lower()
    refs = list(snapshot.get("refs") or [])
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    statuses_low = " ".join(statuses).lower()
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn mã tem nạp sẵn khi chạy lẻ từ giữa chừng (Quầy Thu Ngân)
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    if pre_stamp and isinstance(memory.get("verified_facts"), dict):
        if not any(
            isinstance(v, Mapping) and str(v.get("value") or "") == pre_stamp
            for v in memory["verified_facts"].values()
        ):
            _put_verified(
                memory,
                "selected_stamp",
                pre_stamp,
                durability="durable",
                channel="prepopulated",
                step=step,
            )

    # [3.1] Trích dữ kiện bền từ tài liệu chính thức (Khay ví / Phiếu cọc — tổng quát theo nhãn & dạng dữ liệu)
    if _is_official_wallet_view(text_low, refs, alerts):
        m_recv = _RECEIVER_TK_RE.search(text) or _RECEIVER_LABELED_RE.search(text)
        if not m_recv:
            for m_gen in _GENERIC_CODE_RE.finditer(text):
                cand_code = m_gen.group(1).upper()
                if not cand_code.startswith(_NON_RECEIVER_PREFIXES):
                    m_recv = m_gen
                    break
        if m_recv:
            recv_val = m_recv.group(1).upper()
            _put_verified(
                memory,
                "wallet_receiver",
                recv_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_recv.group(0),
            )
            memory["wallet_receiver"] = recv_val

        m_amt = _AMOUNT_LABELED_RE.search(text)
        if not m_amt:
            # Fallback an toàn: quét từng dòng có đơn vị tiền tệ nhưng bỏ qua dòng "số dư / balance"
            for line in text.splitlines():
                ll = line.lower()
                if any(skip in ll for skip in ("số dư", "balance", "hạn mức")):
                    continue
                m_line = _AMOUNT_UNIT_RE.search(line)
                if m_line:
                    m_amt = m_line
                    break
        if m_amt:
            amt_digits = re.sub(r"\D", "", m_amt.group(1))
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_amt.group(0),
                )
                memory["deposit_amount"] = amt_digits

    m_digit = _DIGIT_HINT_RE.search(text)
    if m_digit:
        _put_verified(
            memory,
            "shelf_first_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    # Ghi nhớ văn bản tờ dặn nếu thấy câu yêu cầu lấy ấn bản (phục vụ query cho visual_triage_shelf)
    m_req = re.search(r"(?:lấy giúp|nhờ bạn|rút giúp|tìm giúp|yêu cầu)[^\n]*:\s*\n*(.+)", text, re.IGNORECASE)
    if m_req and m_req.group(1).strip():
        memory["_m1_note_query"] = m_req.group(1).strip()[:400]

    # [3.2] Nhóm A: Thăng cấp mã tem CHỈ KHI có bằng chứng đã mở khóa thành công
    stamp_text, exact_text = _find_stamp(text)
    stamp_status, exact_status = _find_stamp(" ".join(statuses))
    locked_now = any(k in text_low for k in ("đang khóa", "đang khoá", "chưa mở khóa", "chưa mở khoá", "chưa mở chốt"))
    in_dossier = ("hồ sơ" in text_low and "ấn bản" in text_low) and not locked_now
    unlocked_now = _is_unlocked_evidence(text_low, statuses_low) or in_dossier

    if unlocked_now:
        stamp_val = stamp_text or stamp_status
        exact_txt = exact_text if stamp_text else exact_status
        channel = "dom_text" if stamp_text else "action_result"
        if stamp_val:
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel=channel,
                step=step,
                exact_text=exact_txt,
            )
            memory["selected_stamp"] = stamp_val
            uh = memory.get("unverified_hypotheses")
            if isinstance(uh, list):
                uh[:] = [
                    x for x in uh
                    if not (isinstance(x, Mapping) and str(x.get("value") or "").upper() == stamp_val)
                ]
    elif events.get("room_changed") and _has_unlock_action(memory):
        uh = memory.get("unverified_hypotheses")
        if isinstance(uh, list):
            cand_entry = next(
                (x for x in reversed(uh) if isinstance(x, Mapping) and x.get("key") == "candidate_stamp" and x.get("value")),
                None,
            )
            if cand_entry is not None:
                stamp_val = str(cand_entry["value"]).upper()
                _put_verified(
                    memory,
                    "selected_stamp",
                    stamp_val,
                    durability="durable",
                    channel="action_result",
                    step=step,
                )
                memory["selected_stamp"] = stamp_val
                uh[:] = [
                    x for x in uh
                    if not (isinstance(x, Mapping) and str(x.get("value") or "").upper() == stamp_val)
                ]
    elif stamp_text:
        _put_unverified(
            memory,
            "candidate_stamp",
            stamp_text,
            step=step,
            exact_text=exact_text,
            channel="dom_text",
        )

    # [3.3] Nhóm D: Hạn dùng trạng thái biểu mẫu khi form_rebuilt / alert_appeared, giữ nguyên dữ kiện bền
    if _is_form_error(events, alerts, refs, text_low):
        _put_verified(
            memory,
            "form_state",
            "needs_reverify",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
        memory["_form_dirty_step"] = step
    else:
        dirty = bool(memory.get("_form_dirty"))
        refill_status = any(k in statuses_low for k in ("đã điền", "điền lại", "đầy đủ biểu mẫu"))
        dirty_step = int(memory.get("_form_dirty_step") or 0)
        tried = memory.get("tried_actions_log") or []
        refilled_after_dirty = any(
            isinstance(t, Mapping)
            and int(t.get("step") or 0) >= dirty_step
            and t.get("ok")
            and t.get("action_type") in ("fill_ref", "select_ref", "check_ref")
            for t in tried
        )
        if dirty and not events.get("alert_appeared") and (
            refill_status or events.get("room_changed") or refilled_after_dirty
        ):
            _put_verified(
                memory,
                "form_state",
                "ready",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False

    if "sổ giao dịch" in text_low and "failed" in text_low and "paid" not in statuses_low:
        memory["_ledger_failed_confirmed"] = True

    return memory
