"""Mô-đun [5] — Nén ngữ cảnh gửi cho LLM: bỏ khoảng trắng JSON, trường rỗng và lịch sử cũ."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_KEEP_TRIED = 4
_BLOCK_RE = re.compile(r"<(delegation|progress_log|verified_facts|route_and_tools)>\n(.*?)\n</\1>", re.DOTALL)
_REFS_RE = re.compile(r"interactive_refs:\n(\[.*\])\n</current_snapshot>", re.DOTALL)
_UNVERIFIED_RE = re.compile(r"(<unverified_hypotheses>\n[^\n]*\n)(.*?)(\n</unverified_hypotheses>)", re.DOTALL)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _slim_progress(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    tried = [
        {k: e.get(k) for k in ("action_type", "name", "region", "ok", "gate_verdict") if e.get(k) is not None}
        for e in (data.get("tried_actions_log") or [])[-_KEEP_TRIED:]
    ]
    return {"rooms_completed": data.get("rooms_completed"), "recent_actions": tried,
            "page_events": {k: v for k, v in (data.get("page_events") or {}).items() if v}}


def _slim_facts(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    return {
        k: (f"{v.get('value')}" if v.get("status") == "verified_active" else f"{v.get('value')} ({v.get('status')})")
        if isinstance(v, dict) else v
        for k, v in data.items()
    }


def _shrink_json(text: str, transform: Any = None) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return _dumps(transform(data) if transform else data)


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Giữ nguyên ủy quyền, sự thật, cảnh báo và mọi `ref` hiện hành; chỉ bỏ phần dư thừa."""
    transforms = {"progress_log": _slim_progress, "verified_facts": _slim_facts}

    def _block(m: re.Match[str]) -> str:
        tag = m.group(1)
        return f"<{tag}>\n{_shrink_json(m.group(2), transforms.get(tag))}\n</{tag}>"

    out = _BLOCK_RE.sub(_block, default_prompt)
    out = _UNVERIFIED_RE.sub(lambda m: m.group(1) + _shrink_json(m.group(2)) + m.group(3), out)
    out = _REFS_RE.sub(lambda m: "interactive_refs:\n" + _shrink_json(m.group(1)) + "\n</current_snapshot>", out)
    return re.sub(r"\n{2,}", "\n", out)
