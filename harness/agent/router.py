"""Mô-đun [4] — Định tuyến model Gemini, cắt khối `SKILL.md` và bật thị giác kệ ảnh."""
from __future__ import annotations

from harness.agent.ui import refs_of, room_kind
from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_MID_MODEL = "gemini-3.1-flash-lite"
_STRONG_MODEL = "gemini-3.5-flash-lite"
_RESCUE_MODEL = "gemini-3.8-flash"


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model theo bối cảnh WAI-ARIA và mức rủi ro (không dùng `screen_index`)."""
    room = room_kind(snapshot)
    images = [r for r in refs_of(snapshot) if r.get("role") == "img"]
    visual = len(images) >= 3
    failures = int(ctx.get("consecutive_failures") or 0)

    model, effort, why = cheapest_chat_model(), "none", "bước đọc nhãn đơn giản"
    if room == "khi_ap" or room == "thu_ngan":
        model, effort, why = _MID_MODEL, "low", "bước nhiều điều kiện"
    if snapshot.get("alerts") or ctx.get("weak_requested_upgrade") or failures >= 2:
        model, effort, why = _STRONG_MODEL, "low", "có cảnh báo hoặc thao tác lỗi lặp"
    if failures >= 4:
        model, effort, why = _RESCUE_MODEL, "low", "gỡ kẹt sau nhiều lỗi liên tiếp"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": 2000,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": room or None,
        "subgoal": room or "nhận diện phòng",
        "reason": why,
    }
