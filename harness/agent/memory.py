"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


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


_STAMP_RE = re.compile(r"\b(LC-\d+)\b", re.IGNORECASE)
_RECEIVER_RE = re.compile(r"\b(TK-[A-Z0-9_-]+?)(?=Copy\b|Sao\s*chép\b|[a-z]|[^A-Z0-9_-]|$)")
_AMOUNT_RE = re.compile(
    r"(?:mức\s+cọc(?:\s+quy\s+định)?|số\s+tiền\s+cọc(?:\s+quy\s+định)?)\s*:?\s*(\d[\d.,\s]*\d|\d+)",
    re.IGNORECASE,
)
_DIGIT_HINT_RE = re.compile(
    r"(?:chữ\s+số\s+(?:đầu|ngăn|kệ)|ngăn\s+thẻ\s+đồng)[^0-9\n]{0,30}(\d)",
    re.IGNORECASE,
)


def _has_wallet_context(text_low: str) -> bool:
    return any(
        k in text_low
        for k in ("khay ví", "ví thành viên", "tài khoản nhận cọc", "mức cọc quy định", "chính thức")
    )


def _is_unlocked_evidence(text_low: str, statuses_low: str) -> bool:
    locked = any(k in text_low for k in ("đang khóa", "chưa mở khóa", "chưa mở chốt"))
    if locked:
        return False
    combined = f"{text_low}\n{statuses_low}"
    return any(
        k in combined
        for k in (
            "đã mở khóa",
            "mở khóa thành công",
            "hộp khóa đồng đã mở",
            "thẻ kho xác nhận",
            "ấn bản đang cầm",
            "xác nhận ấn bản",
            "đã mở",
        )
    )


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


def _has_unlock_action(memory: Mapping[str, Any]) -> bool:
    tried = memory.get("tried_actions_log") or []
    for t in reversed(tried):
        if not isinstance(t, Mapping) or not t.get("ok"):
            continue
        nm = str(t.get("name") or "").lower()
        at = str(t.get("action_type") or "").lower()
        if at == "set_lock_wheels" or any(k in nm for k in ("mở chốt", "mở khóa", "mở khoá")):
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

    # Bảo toàn mã tem nạp sẵn nếu test/runner khởi đầu giữa chừng ở Quầy Thu Ngân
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

    # [3.1] Trích dữ kiện bền từ Khay ví / tài liệu chính thức (tài khoản nhận cọc, mức cọc, chữ số ngăn)
    if _has_wallet_context(text_low) and not alerts:
        m_recv = _RECEIVER_RE.search(text)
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

        m_amt = _AMOUNT_RE.search(text)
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

    # Lưu bản ghi văn bản cận cảnh (phục vụ suy luận tổng quát ở Phòng Mục Lục & Buồng Khí Áp)
    close_names = [
        str(r.get("name") or "").lower()
        for r in refs
        if isinstance(r, Mapping) and str(r.get("name") or "").lower().startswith("cất lại:")
    ]
    close_joined = " ".join(close_names)
    if close_joined:
        if "ngăn kệ số:" in text_low:
            memory["_m1_drawer_text"] = text[:1500]
        elif _STAMP_RE.search(text) and any(
            r.get("role") == "img" and "cận cảnh" in str(r.get("name", "")).lower()
            for r in refs if isinstance(r, Mapping)
        ):
            memory["_m1_book_text"] = text[:1500]
        elif any(k in close_joined for k in ("tờ dặn", "phiếu yêu cầu", "ghi chú")):
            memory["_m1_note_text"] = text[:1500]
        elif "ngăn thẻ" in close_joined:
            if not any(
                isinstance(r, Mapping) and "kéo" in str(r.get("name") or "").lower()
                for r in refs
            ):
                memory["_m1_drawer_text"] = text[:1500]
        elif any(k in close_joined for k in ("cận cảnh ấn bản", "ấn bản trên giá")):
            memory["_m1_book_text"] = text[:1500]
        elif "hồ sơ" in close_joined:
            memory["_m2_profile_text"] = text[:1500]
        elif "quy chế" in close_joined:
            memory["_m2_rules_text"] = text[:2000]

    # [3.2] Nhóm A: Thăng cấp mã tem LC-xx CHỈ KHI có bằng chứng đã mở khóa thành công
    m_stamp_text = _STAMP_RE.search(text)
    m_stamp_status = _STAMP_RE.search(statuses_low)
    locked_now = any(k in text_low for k in ("đang khóa", "chưa mở khóa", "chưa mở chốt"))
    in_dossier = ("hồ sơ ấn bản" in text_low) and not locked_now
    unlocked_now = _is_unlocked_evidence(text_low, statuses_low) or in_dossier

    if unlocked_now:
        stamp_val = ""
        exact_txt = ""
        channel = "dom_text"
        if m_stamp_text:
            stamp_val = m_stamp_text.group(1).upper()
            exact_txt = m_stamp_text.group(0)
            channel = "dom_text"
        elif m_stamp_status:
            stamp_val = m_stamp_status.group(1).upper()
            exact_txt = m_stamp_status.group(0)
            channel = "action_result"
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
        # Đã bấm mở chốt khóa đồng thành công và chuyển sang phòng kế -> thăng cấp ứng viên đã đọc từ cận cảnh sách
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
    elif m_stamp_text:
        # Chưa mở khóa -> chỉ lưu ở ngăn giả thuyết, tuyệt đối không nâng lên verified_facts
        cand = m_stamp_text.group(1).upper()
        _put_unverified(
            memory,
            "candidate_stamp",
            cand,
            step=step,
            exact_text=m_stamp_text.group(0),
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

    # Ghi nhận trạng thái đối soát Sổ nếu trang hiển thị kết quả đối soát FAILED
    if "sổ giao dịch" in text_low and "failed" in text_low and "paid" not in statuses_low:
        memory["_ledger_failed_confirmed"] = True

    return memory
