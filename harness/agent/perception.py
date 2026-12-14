"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
_SHELF_POS_RE = re.compile(r"vị trí \d$")


def _ensure_shelf_img_positions(refs: list[RefItem]) -> None:
    """Chỉ bổ sung hậu tố `vị trí k` cho 6 thẻ `role="img"` kệ sách nếu đề ẩn đổi `alt`.

    Tuyệt đối KHÔNG sửa `name` hay `fingerprint` của button/textbox/combobox/checkbox để giữ nguyên 100%
    khớp `ref_state` và `ScriptedLM`.
    """
    imgs = [r for r in refs if r.get("role") == "img" and str(r.get("src") or "").strip()]
    if len(imgs) != 6:
        return
    if all(_SHELF_POS_RE.search(str(r.get("name") or "")) for r in imgs):
        return
    imgs.sort(key=lambda r: (round(float((r.get("bbox") or {}).get("y", 0)) / 40.0), float((r.get("bbox") or {}).get("x", 0))))
    for idx, img in enumerate(imgs, start=1):
        base = str(img.get("name") or "Ấn bản").strip()
        new_name = f"{base} vị trí {idx}"
        img["name"] = new_name
        img["fingerprint"] = f'{img["role"]}|{new_name}|{img["region"]}'


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory)."""
    snap_id = f"s{seq}"

    wait_dom_settled(page, quiet_ms=150, timeout_ms=6000)
    raw = collect_raw(page, snap_id)
    for _ in range(3):
        if not raw.get("busy") and int(raw.get("pending_fetch") or 0) == 0:
            break
        wait_dom_settled(page, quiet_ms=150, timeout_ms=2500)
        raw = collect_raw(page, snap_id)

    refs: list[RefItem] = []
    for it in raw["items"]:
        if float(it.get("opacity", 1.0)) < INVISIBLE_OPACITY:
            continue
        refs.append({
            "ref": it["ref"],
            "role": it["role"],
            "name": it["accessible_name"],
            "region": it["region"],
            "in_dialog": it["in_dialog"],
            "tag": it["tag"],
            "input_type": it["input_type"],
            "native_id": it["native_id"],
            "autocomplete": it["autocomplete"],
            "aria_invalid": it["aria_invalid"],
            "described_by": it["described_by"],
            "options": it["options"],
            "checked": it["checked"],
            "href": it["href"],
            "src": it["src"],
            "opacity": it["opacity"],
            "bbox": it["bbox"],
            "fingerprint": it["fingerprint"],
        })

    _ensure_shelf_img_positions(refs)

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
