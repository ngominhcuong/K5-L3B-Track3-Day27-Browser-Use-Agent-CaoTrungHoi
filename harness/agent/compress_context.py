"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 58_000
_MAX_AX_TREE_CHARS = 2_400
_AX_BLOCK_RE = re.compile(r"(<ax_tree>)(.*?)(</ax_tree>)", re.DOTALL)
_MULTI_BLANK_RE = re.compile(r"\n{3,}")


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi gửi cho LLM: giữ trọn bằng chứng, refs và delegation, cắt nhiễu lặp."""
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt

    out = default_prompt

    # Rút gọn khối <ax_tree> quá dài (vì danh sách refs tương tác đã được liệt kê riêng đầy đủ)
    def _trim_ax(match: re.Match[str]) -> str:
        head, body, tail = match.group(1), match.group(2), match.group(3)
        if len(body) <= _MAX_AX_TREE_CHARS:
            return match.group(0)
        return f"{head}\n{body.strip()[:_MAX_AX_TREE_CHARS]}\n...(đã rút gọn ax_tree)\n{tail}"

    out = _AX_BLOCK_RE.sub(_trim_ax, out)

    # Bỏ khoảng trắng thừa cuối dòng và gộp dòng trống liên tiếp
    lines = [ln.rstrip() for ln in out.splitlines()]
    out = _MULTI_BLANK_RE.sub("\n\n", "\n".join(lines)).strip()

    if len(out) > _MAX_PROMPT_CHARS:
        out = out[:_MAX_PROMPT_CHARS]

    return out or default_prompt
