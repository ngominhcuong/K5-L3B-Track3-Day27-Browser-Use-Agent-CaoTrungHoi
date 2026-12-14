"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 58_000
_MAX_AX_TREE_CHARS = 2_400
_KEEP_TRIED = 6
_BLOCK_RE = re.compile(r"<(delegation|progress_log|verified_facts|route_and_tools)>\n(.*?)\n</\1>", re.DOTALL)
_REFS_RE = re.compile(r"interactive_refs:\n(\[.*\])\n</current_snapshot>", re.DOTALL)
_UNVERIFIED_RE = re.compile(r"(<unverified_hypotheses>\n[^\n]*\n)(.*?)(\n</unverified_hypotheses>)", re.DOTALL)
_AX_BLOCK_RE = re.compile(r"(<ax_tree>)(.*?)(</ax_tree>)", re.DOTALL)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _slim_progress(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    tried = [
        {
            k: e.get(k)
            for k in ("action_type", "name", "region", "ok", "gate_verdict", "error_code", "detail")
            if e.get(k) not in (None, "", "OK")
        }
        for e in (data.get("tried_actions_log") or [])[-_KEEP_TRIED:]
    ]
    return {
        "rooms_completed": data.get("rooms_completed"),
        "recent_actions": tried,
        "page_events": {k: v for k, v in (data.get("page_events") or {}).items() if v},
    }


def _slim_facts(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    out: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, dict):
            st = v.get("status", "verified_active")
            out[k] = str(v.get("value", "")) if st in ("verified_active", "verified") else f"{v.get('value', '')} ({st})"
        else:
            out[k] = v
    return out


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
    """Nén gọn JSON & rút gọn `<ax_tree>` lặp nhiễu, giữ nguyên toàn bộ bằng chứng, `refs` và cảnh báo."""
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt

    transforms = {"progress_log": _slim_progress, "verified_facts": _slim_facts}

    def _block(m: re.Match[str]) -> str:
        tag = m.group(1)
        return f"<{tag}>\n{_shrink_json(m.group(2), transforms.get(tag))}\n</{tag}>"

    out = _BLOCK_RE.sub(_block, default_prompt)
    out = _UNVERIFIED_RE.sub(lambda m: m.group(1) + _shrink_json(m.group(2)) + m.group(3), out)
    out = _REFS_RE.sub(lambda m: "interactive_refs:\n" + _shrink_json(m.group(1)) + "\n</current_snapshot>", out)

    def _trim_ax(m: re.Match[str]) -> str:
        head, body, tail = m.group(1), m.group(2), m.group(3)
        if len(body) <= _MAX_AX_TREE_CHARS:
            return m.group(0)
        return f"{head}\n{body.strip()[:_MAX_AX_TREE_CHARS]}\n...(đã rút gọn ax_tree)\n{tail}"

    out = _AX_BLOCK_RE.sub(_trim_ax, out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()

    if len(out) > _MAX_PROMPT_CHARS:
        out = out[:_MAX_PROMPT_CHARS]
    return out or default_prompt
