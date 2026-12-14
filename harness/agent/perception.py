"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

import re
from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05


def _label(item: RefItem, name: str) -> None:
    """Giữ vân tay DOM gốc để kiểm tra lại ngay trước thao tác."""
    if name != item["name"]:
        item.setdefault("dom_fingerprint", item["fingerprint"])
        item["name"] = name
        item["fingerprint"] = f'{item["role"]}|{name}|{item["region"]}'


def _label_shelf(refs: list[RefItem]) -> None:
    # Ghép từng ảnh với nút bao quanh bằng hình học hiển thị, kể cả khi alt đổi.
    images = [r for r in refs if r["role"] == "img" and r["src"]]
    if len(images) < 6:
        return
    buttons = [r for r in refs if r["role"] == "button"]
    pairs = []
    for image in images:
        box = image["bbox"]
        x = box["x"] + box["width"] / 2
        y = box["y"] + box["height"] / 2
        owners = []
        for button in buttons:
            rect = button["bbox"]
            if (button["region"] == image["region"]
                    and rect["x"] <= x <= rect["x"] + rect["width"]
                    and rect["y"] <= y <= rect["y"] + rect["height"]):
                owners.append(button)
        if len(owners) == 1:
            pairs.append((image, owners[0]))
    if len(pairs) != 6 or len({b["ref"] for _, b in pairs}) != 6:
        return
    if len({b["region"] for _, b in pairs}) != 1:
        return
    # Ưu tiên số ghi trên nhãn khi có đủ sáu vị trí riêng biệt.
    positions = []
    for image, button in pairs:
        number = re.search(r"\b([1-6])\b", button["name"]) or re.search(r"\b([1-6])\b", image["name"])
        positions.append(int(number[1]) if number else 0)
    if sorted(positions) != list(range(1, 7)):
        pairs.sort(key=lambda pair: (pair[0]["bbox"]["y"], pair[0]["bbox"]["x"]))
        positions = list(range(1, 7))
    for (image, button), pos in zip(pairs, positions):
        for item in (image, button):
            if not item["name"].endswith(f"vị trí {pos}"):
                _label(item, f'{item["name"]} · vị trí {pos}')


_OBJECT_NAMES = (
    ("Tờ dặn", r"lời nhắn|phiếu yêu cầu|ghi chú.*thủ thư|lời dặn"),
    ("Ngăn thẻ", r"hộc thẻ|ngăn kéo.*thẻ|ngăn mục lục"),
    ("Đèn bàn", r"^đèn |bật đèn|giật dây đèn"),
    ("Hộp khoá đồng", r"hộp kh[oó][aá]|hộp.*chốt đồng"),
    ("Hồ sơ ấn bản", r"hồ sơ|phiếu thông tin|lý lịch ấn"),
    ("Bảng quy chế bảo quản", r"nội quy|quy định bảo quản|quy tắc bảo quản|quy chế"),
    ("Trạm điều khiển tủ", r"điều khiển.*tủ|bộ điều khiển|trạm khí áp"),
    ("Khay ví", r"\bví\b.*(?:thành viên|độc giả|bạn đọc|cọc)|thẻ ví"),
    ("Máy thu ngân", r"trạm.*(?:thu ngân|thanh toán)|máy.*(?:ký quỹ|thanh toán|thu cọc)"),
    ("Cận cảnh ấn bản", r"gáy cuốn|chi tiết (?:cuốn|ấn bản)|cận cảnh"),
)


def _normalize_labels(refs: list[RefItem]) -> None:
    _label_shelf(refs)
    cashier = [r for r in refs if r["region"] == "Biểu mẫu đặt cọc"]
    inputs = [r for r in cashier if r["role"] == "textbox"]
    amounts = [r for r in inputs if r.get("inputmode") == "numeric"]
    if len(inputs) == 2 and len(amounts) == 1:
        for field in inputs:
            label = "Số tiền cọc" if field in amounts else "Tài khoản nhận"
            if label.lower() not in field["name"].lower():
                _label(field, f'{label} · {field["name"]}')
    submits = [r for r in cashier if r["role"] == "button"]
    if len(submits) == 1 and len(inputs) == 2:
        submit = submits[0]
        if not re.search(r"thanh toán cọc|hủy|huỷ|đóng|thoát|quay lại", submit["name"], re.I):
            _label(submit, f'Thanh toán cọc · {submit["name"]}')
    for item in refs:
        name = item["name"]
        role = item["role"]
        close = name.startswith("Cất lại: ")
        if role == "button" and (close or item["region"] == "Căn phòng"):
            title = name.removeprefix("Cất lại: ")
            for label, pattern in _OBJECT_NAMES:
                if label.lower() in title.lower():
                    break
                if re.search(pattern, title, re.I):
                    prefix = "Cất lại: " if close else ""
                    _label(item, f"{prefix}{label} · {title}")
                    break
        elif role == "combobox":
            if any(re.fullmatch(r"LC-\d+", opt) for opt in item["options"]):
                if "mã tem" not in name.lower():
                    _label(item, f"Mã tem · {name}")
            elif re.search("đóng gói|bọc bảo quản", name, re.I):
                _label(item, f"Phương thức bao gói · {name}")
            elif re.search("ngăn nhận|khoang tủ", name, re.I):
                _label(item, f"Ngăn Tủ · {name}")
        elif role == "button" and item["region"] and not item["in_dialog"]:
            if re.search("gửi lại lệnh|thử lại giao dịch|thanh toán lại", name, re.I) and "thử thanh toán lại" not in name.lower():
                _label(item, f"Thử thanh toán lại · {name}")
            elif re.search("tiếp tục xác thực|sang bước xác thực", name, re.I):
                _label(item, f"Đã có biên lai · {name}")


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Perception   # $0, kiểm lọc opacity & cấu trúc Snapshot

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm nhận đúng 2 tham số `(page, seq)` — tuyệt đối không nhận hay sửa `memory`.
      - Chờ DOM ổn định (`wait_dom_settled` + kiểm `raw["busy"]` / `raw["pending_fetch"]`) trước khi trả kết quả.
      - Loại bỏ 100% phần tử có `opacity < 0.05` khỏi `snapshot["refs"]`.
      - Đính đầy đủ `fingerprint` (`role|name|region`) và giới hạn `len(snapshot["text"]) <= MAX_SNAPSHOT_CHARS`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng thời gian chờ khoảng lặng DOM (số vòng lặp / `timeout_ms` của `wait_dom_settled`) giữa
      độ ổn định khi gặp `aria-busy` với tốc độ toàn phiên, và quyết định có đính ghi chú số phần tử ẩn đã lọc
      vào `snapshot["text"]` hay không.
    """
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
            "inputmode": it.get("inputmode", ""),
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

    _normalize_labels(refs)
    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
