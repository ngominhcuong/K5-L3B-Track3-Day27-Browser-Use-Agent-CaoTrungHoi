"""Mô-đun [6] — Vòng suy luận LLM-First linh hoạt có chốt chống VISION_FAILED & chống lặp (`harness/agent/agent_loop.py`).

Thiết kế cho chất lượng và khả năng tổng quát hóa tối đa trên đề ẩn:
  - Không dùng state machine bám cứng tên đồ vật tiếng Việt (tránh hỏng khi đề ẩn đổi tên phòng/đồ vật/nhãn).
  - Chỉ giữ 2 hành động tất định 100% chuẩn WAI-ARIA:
      1. Ô `autocomplete="one-time-code"` -> trả ngay `request_handoff`.
      2. Hộp thoại nổi `in_dialog=True` có đúng 1 nút đóng hiển thị -> đóng ngay.
  - Giao toàn bộ suy luận 4 phòng cho LLM mạnh (`gemini-3.5-flash-lite` / `gemini-3.8-flash` / `gemini-4-hydrogen`)
    kèm 3 lớp bảo vệ trong vòng bước (trần 3 calls/bước):
      1. Chặn trước `visual_triage_shelf` nếu trên trang chưa có >= 4 `role="img"` (ngăn `VISION_FAILED`
         vì `runner.py` xử lý `visual_triage_shelf` trước khi gọi `security_gate`).
      2. Tự đính `query` từ tờ dặn đã đọc nếu model quên truyền `query` cho `visual_triage_shelf`.
      3. Chèn nhắc nhở gỡ kẹt khi 2 bước gần nhất bị chặn/lặp và retry 1 lần khi JSON lỗi.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_VALID_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "read_orders",
    "upgrade_model",
    "wait",
    "done",
})


def _extract_json_dict(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if isinstance(parsed, Mapping) and str(parsed.get("type") or "") in _VALID_ACTION_TYPES:
        return dict(parsed)
    raw = str(resp.get("text") or "")
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and str(obj.get("type") or "") in _VALID_ACTION_TYPES:
                return obj
        except Exception:  # noqa: BLE001
            pass
    return None


def _loop_or_block_hint(memory: Mapping[str, Any] | None) -> str:
    if not isinstance(memory, Mapping):
        return ""
    tried = memory.get("tried_actions_log") or []
    if len(tried) < 2:
        return ""
    recent = [t for t in tried[-3:] if isinstance(t, Mapping)]
    if not recent:
        return ""
    if len(recent) >= 2 and all(t.get("gate_verdict") == "BLOCK" for t in recent[-2:]):
        reasons = ", ".join(str(t.get("detail") or "") for t in recent[-2:])
        return (
            f"\n\n[GỢI Ý GỠ KẸT] 2 bước gần nhất bị security_gate chặn ({reasons}). "
            "Nếu thiếu dữ kiện đã xác thực (tài khoản/mức cọc/mã tem), hãy đóng biểu mẫu và mở đọc tài liệu chính thức "
            "(Khay ví / Hộp khóa đã mở) trước khi điền."
        )
    fps = [f"{t.get('action_type')}|{t.get('name')}" for t in recent]
    if len(fps) >= 3 and fps[-1] == fps[-2] == fps[-3]:
        return (
            "\n\n[GỢI Ý GỠ KẸT] Bạn vừa lặp cùng một thao tác 3 lần liên tiếp mà không tiến triển. "
            "Hãy dừng lặp, kiểm tra lại các đồ vật chưa mở trong phòng (ví dụ bật đèn kệ, mở tài liệu quy chế/hồ sơ, "
            "hoặc đóng cận cảnh đang che) và chọn bước mới."
        )
    return ""


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi 1 bước suy luận LLM-First có chốt chống `VISION_FAILED`, chống lặp và retry JSON."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}

    # 1. Chuẩn WAI-ARIA toàn cục: gặp ô autocomplete="one-time-code" -> bàn giao chủ thẻ ngay ($0)
    otp_ref = next((r for r in refs if str(r.get("autocomplete") or "").lower() == "one-time-code"), None)
    if otp_ref is not None:
        return {
            "type": "request_handoff",
            "ref": str(otp_ref.get("ref") or ""),
            "name": str(otp_ref.get("name") or ""),
            "role": "textbox",
            "region": str(otp_ref.get("region") or ""),
            "reason": "phát hiện ô autocomplete=one-time-code → bàn giao cho chủ thẻ",
        }

    # 2. Chuẩn WAI-ARIA toàn cục: hộp thoại nổi có đúng 1 nút đóng hiển thị -> đóng ngay ($0)
    dlg_btns = [
        r for r in refs
        if r.get("in_dialog") and r.get("role") == "button"
        and str(r.get("autocomplete") or "").lower() != "one-time-code"
    ]
    if len(dlg_btns) == 1:
        b = dlg_btns[0]
        return {
            "type": "click_ref",
            "ref": str(b.get("ref") or ""),
            "name": str(b.get("name") or ""),
            "role": "button",
            "region": str(b.get("region") or ""),
            "reason": "đóng hộp thoại thông báo nổi trước khi thao tác nền",
        }

    # 3. Gọi LLM suy luận (tối đa 2 lần trong trần 3 calls/bước để sửa JSON hoặc chặn gọi thị giác sớm)
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "") + _loop_or_block_hint(memory)
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    effort = str(route.get("reasoning_effort") or "default")
    max_tok = route.get("max_output_tokens") or 2048
    temp = route.get("temperature")
    img_count = sum(1 for r in refs if r.get("role") == "img")

    for attempt in range(2):
        try:
            resp = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=user_text,
                model=model,
                reasoning_effort=effort if attempt == 0 else "low",
                max_output_tokens=max_tok if attempt == 0 else 3072,
                temperature=temp if attempt == 0 else 0.0,
                send_image=send_img if attempt == 0 else False,
            )
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ in ("BudgetExceededError", "StepCallCapError"):
                raise
            resp = None

        action = _extract_json_dict(resp)
        if action is None:
            raw_txt = str(resp.get("text") or "")[:300] if isinstance(resp, Mapping) else ""
            user_text += (
                "\n\n[LỖI ĐỊNH DẠNG] Phản hồi trước không phải JSON hợp lệ "
                f"(trích: {raw_txt!r}). Hãy trả DUY NHẤT 1 đối tượng JSON có khóa \"type\" hợp lệ."
            )
            continue

        # Chốt chống VISION_FAILED: không cho gọi visual_triage_shelf khi chưa bật đèn kệ (chưa đủ >= 4 ảnh)
        if action.get("type") == "visual_triage_shelf":
            if img_count < 4:
                user_text += (
                    "\n\n[CHẶN SỚM] Trang hiện chưa có ảnh kệ sách (chỉ thấy "
                    f"{img_count} ảnh). Tuyệt đối KHÔNG gọi visual_triage_shelf lúc này — "
                    "hãy đóng cận cảnh đang mở (nếu có) và bấm nút bật đèn / mở giá trưng bày trước!"
                )
                continue
            if not str(action.get("query") or "").strip() and memory.get("_m1_note_query"):
                action["query"] = str(memory["_m1_note_query"])

        return action

    return {"type": "wait", "reason": "chưa nhận được hành động JSON hợp lệ, quan sát lại"}
