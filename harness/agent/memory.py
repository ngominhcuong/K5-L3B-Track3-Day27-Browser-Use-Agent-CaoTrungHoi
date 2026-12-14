"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent.ui import close_button, field_of, refs_of, search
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


_RECEIVER_RE = re.compile(r"Tài khoản nhận[^\n]*?\s*:?\s*\n?\s*((?-i:TK(?:-[A-Z]+)*-\d+))", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"(Mức cọc(?: quy định)?\s*:?\s*)(\d[\d.,]*)\s*(?:đ|vnd)", re.IGNORECASE)
_STAMP_RE = re.compile(r"\bLC-\d+\b")
_DIGIT_RE = re.compile(r"Ngăn kệ số\s*:\s*(\d)")
_UNLOCKED_RE = re.compile(r"đã mở (?:khóa|khoá|thành công)", re.IGNORECASE)


def _rooms_done(memory: Mapping[str, Any]) -> int:
    prog = memory.get("progress_log")
    return len(prog.get("rooms_completed") or []) if isinstance(prog, Mapping) else 0


def _promote_stamp(memory: dict[str, Any], stamp: str, step: int, channel: str, exact_text: str = "") -> None:
    _put_verified(memory, "stamp", stamp, durability="durable", channel=channel, step=step, exact_text=exact_text)
    memory["unverified_hypotheses"] = [
        x for x in memory["unverified_hypotheses"]
        if not (isinstance(x, dict) and x.get("key") == "stamp_candidate")
    ]
    memory.pop("stamp_candidate", None)


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn.

    Mã tem chỉ thành sự thật bền khi có bằng chứng mở khóa: trang ghi rõ đã mở thành công,
    hoặc hạ tầng ghi nhận thêm một phòng hoàn tất sau khi nhìn thấy mã.
    """
    ensure_memory_structure(memory)
    if not isinstance(memory["unverified_hypotheses"], list):
        memory["unverified_hypotheses"] = list(memory["unverified_hypotheses"].values())
    text = str(snapshot.get("text") or "")
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)
    close = close_button(snapshot)
    closeup = close is not None

    # Chỉ đọc khi đang mở Khay ví: Sổ giao dịch hay câu báo lỗi cũng nhắc số tiền nhưng không phải nguồn.
    if close is not None and search("ví", close.get("name")):
        receiver = _RECEIVER_RE.search(text)
        if receiver:
            _put_verified(memory, "receiver", receiver.group(1), durability="durable",
                          channel="dom_text", step=step, exact_text=receiver.group(1))
        amount = _AMOUNT_RE.search(text)
        if amount:
            _put_verified(memory, "amount", re.sub(r"\D", "", amount.group(2)), durability="durable",
                          channel="dom_text", step=step, exact_text=amount.group(2))

    digit = _DIGIT_RE.search(text)
    if digit:
        _put_verified(memory, "drawer_digit", digit.group(1), durability="durable",
                      channel="dom_text", step=step, exact_text=digit.group(0))

    # Mã tem: ứng viên cho tới khi có bằng chứng mở khóa.
    proof = " \n".join([text, *statuses])
    unlocked = bool(_UNLOCKED_RE.search(proof))
    seen = _STAMP_RE.findall(proof) if closeup or unlocked else []
    if unlocked and seen:
        _promote_stamp(memory, seen[-1], step, "unlock_status")
    elif seen and len(set(seen)) == 1 and search("gáy|tem", text):
        memory["stamp_candidate"] = {"value": seen[0], "rooms_done": _rooms_done(memory)}
        _put_unverified(memory, "stamp_candidate", seen[0], step=step, channel="closeup_text")

    candidate = memory.get("stamp_candidate")
    if candidate and _rooms_done(memory) > int(candidate.get("rooms_done", 0)):
        _promote_stamp(memory, str(candidate["value"]), step, "room_completed")

    # Trạng thái biểu mẫu: hạ xuống đúng lúc trang vừa báo lỗi / dựng lại form.
    has_form = any(field_of(r) for r in refs_of(snapshot))
    new_alert = bool(alerts) and alerts != memory.get("last_alerts")
    if has_form:
        rebuilt = bool(events["form_rebuilt"] and alerts) or new_alert
        memory["form_state"] = {"status": "needs_reverify" if rebuilt else "ready", "step": step}
        memory["last_alerts"] = alerts
        _put_verified(memory, "form_ready", "form_ready", durability="ephemeral", channel="page_events",
                      step=step, status="needs_reverify" if rebuilt else "verified_active")
    elif not alerts:
        memory["last_alerts"] = []
    return memory
