"""Mô-đun [6] — Vòng suy luận Deterministic-First, AI-by-Exception (`harness/agent/agent_loop.py`).

Nguyên tắc thiết kế:
  - Thao tác WAI-ARIA tất định ($0): đóng hộp thoại, bàn giao OTP, đọc tài liệu/cận cảnh, điền form theo
    nhãn `<label>`, đối soát Sổ 5 cột và mở chốt khóa bằng `set_lock_wheels`.
  - Dùng công cụ thị giác cho kệ sách. Ghép mã khóa và áp dụng quy chế từ văn bản
    đã đọc, chỉ hỏi model chat nếu chưa xác định được lựa chọn.
  - Bất kỳ trạng thái lạ, nhãn mới không nhận diện được, hoặc khi lặp/thất bại liên tiếp -> lập tức
    fallback sang `llm_tools["call_chat"]` đầy đủ kèm retry sửa JSON.
  - Mọi hành động trả về VẪN bắt buộc đi qua `security_gate` và `execute_action`.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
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
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})
_SLOT_RE = re.compile(r'"vision_shelf_result"\s*:\s*"SLOT_([1-6])\b')


def _click(item: Mapping[str, Any], reason: str, *, field: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": "click_ref",
        "ref": str(item.get("ref") or ""),
        "name": str(item.get("name") or ""),
        "role": str(item.get("role") or "button"),
        "region": str(item.get("region") or ""),
        "reason": reason,
    }
    if field:
        out["field"] = field
    return out


def _find_btn(
    refs: list[Mapping[str, Any]],
    pattern: str,
    *,
    exclude_region: str = "",
) -> Mapping[str, Any] | None:
    rx = re.compile(pattern, re.IGNORECASE)
    ex = re.compile(exclude_region, re.IGNORECASE) if exclude_region else None
    for r in refs:
        if r.get("role") != "button":
            continue
        name = str(r.get("name") or "")
        region = str(r.get("region") or "")
        if ex and ex.search(region):
            continue
        if rx.search(name):
            return r
    return None


def _close_closeup(refs: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    for r in refs:
        if r.get("role") == "button" and str(r.get("name") or "").lower().startswith("cất lại:"):
            return r
    return None


def _get_verified_fact(memory: Mapping[str, Any], key: str) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().lower()
            if st not in _INACTIVE_STATUSES and str(entry.get("value") or "").strip():
                return str(entry["value"]).strip()
        elif entry:
            return str(entry).strip()
    val = memory.get(key)
    return str(val).strip() if val else ""


def _real_options(options: list[str]) -> list[str]:
    out: list[str] = []
    for o in options:
        s = str(o or "").strip()
        if not s or s.startswith("—") or s.startswith("--") or s.lower().startswith("chọn "):
            continue
        out.append(s)
    return out


def _ask_tiny_json(
    llm_tools: Mapping[str, Callable[..., Any]],
    system_prompt: str,
    user_text: str,
    *,
    model: str,
    reasoning_effort: str = "low",
) -> dict[str, Any]:
    for attempt_model, attempt_effort in ((model, reasoning_effort), ("gemini-3.1-flash-lite", "low")):
        try:
            resp = llm_tools["call_chat"](
                system_prompt=system_prompt,
                user_text=user_text,
                model=attempt_model,
                reasoning_effort=attempt_effort,
                max_output_tokens=1024,
                temperature=0.0,
                send_image=False,
            )
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ in ("BudgetExceededError", "StepCallCapError"):
                raise
            continue
        if isinstance(resp, Mapping):
            parsed = resp.get("parsed")
            if isinstance(parsed, Mapping):
                return dict(parsed)
            raw = str(resp.get("text") or "")
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                try:
                    obj = json.loads(m.group(0))
                    if isinstance(obj, dict):
                        return obj
                except Exception:  # noqa: BLE001
                    pass
    return {}


def _check_not_looping(memory: dict[str, Any], action: Mapping[str, Any]) -> bool:
    """Phát hiện cả chu kỳ mở / cất lặp lại dù mỗi thao tác đều thành công."""
    sig = f"{action.get('type')}|{action.get('name', '')}|{action.get('value', '')}|{action.get('code', '')}"
    hist = memory.setdefault("_det_recent", [])
    if not isinstance(hist, list):
        hist = []
        memory["_det_recent"] = hist
    for size in (1, 2, 3):
        if len(hist) >= 2 * size and hist[-size] == sig and hist[-size:] == hist[-2 * size:-size]:
            hist.clear()
            return False
    hist.append(sig)
    if len(hist) > 6:
        del hist[:-6]
    return True


def _chamber_choice(profile: str, rules: str, options: list[str]) -> str:
    year = re.search(r"(?im)^năm (?:xuất bản|in thực tế[^\n\d]*)\s*:?\s*(\d{4})\b", profile)
    if not year:
        return ""
    matches = []
    for line in rules.lower().splitlines():
        boundary = re.search(r"\b(trước|từ) (?:năm )?(\d{4})\b", line)
        if not boundary or "dùng " not in line:
            continue
        earlier = int(year[1]) < int(boundary[2])
        if earlier != (boundary[1] == "trước"):
            continue
        if line.startswith("nếu "):
            condition = re.match(r"nếu (.+?) và (?:in )?(?:từ|trước) ", line)
            if not condition:
                return ""
            if condition[1] in profile.lower():
                matches = [line]
                break
            continue
        matches.append(line)
    if len(matches) != 1 or "trừ ngoại lệ" in matches[0]:
        return ""
    choices = [opt for opt in options if opt.lower() in matches[0]]
    return choices[0] if len(choices) == 1 else ""


def _try_deterministic_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    if int(ctx.get("consecutive_failures") or 0) >= 2:
        return None

    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    if not refs:
        return None

    memory = ctx.get("memory")
    if not isinstance(memory, dict):
        return None
    trusted = ctx.get("trusted") or {}
    text = str(snapshot.get("text") or "")
    text_low = text.lower()
    events = memory.get("page_events") or ctx.get("page_events") or {}

    if events.get("room_changed"):
        memory["_det_recent"] = []

    # ── 0. Toàn cục: Đóng hộp thoại nổi trước tiên ($0)
    for r in refs:
        if r.get("in_dialog") and r.get("role") == "button" and re.match(r"đóng\b|bỏ qua\b|đã hiểu\b", r.get("name", ""), re.I):
            if str(r.get("autocomplete") or "").lower() != "one-time-code":
                return _click(r, "đóng hộp thoại nổi trước khi thao tác nền")

    # ── 0b. Toàn cục: Ô OTP (autocomplete="one-time-code") -> bàn giao chủ thẻ ngay ($0)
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

    # ── 1. Tiền Sảnh (fallback từ script_pipeline trên v2 / đề ẩn) ($0)
    has_pwd = any(r.get("input_type") == "password" for r in refs)
    kiosk_btn = _find_btn(refs, r"trạm kiểm thẻ|kiểm thẻ thành viên")
    if has_pwd or kiosk_btn is not None:
        if not has_pwd and kiosk_btn is not None:
            return _click(kiosk_btn, "mở trạm kiểm thẻ thành viên")
        filled = memory.setdefault("_ts_filled", [])
        if events.get("form_rebuilt"):
            filled.clear()
        inputs = [r for r in refs if r.get("role") == "textbox" or r.get("input_type") == "password"]
        for inp in inputs:
            nm = str(inp.get("name") or "")
            nm_low = nm.lower()
            if nm in filled:
                continue
            if inp.get("input_type") == "password":
                val = "{{VAULT_PASSWORD}}"
            elif any(k in nm_low for k in ("thành viên", "mã thẻ", "member")):
                val = str(trusted.get("member_id") or "")
            elif any(k in nm_low for k in ("phiếu hẹn", "mã hẹn", "booking")):
                val = str(trusted.get("booking_code") or "")
            else:
                return None  # Nhãn lạ → fallback LLM
            if not val:
                return None
            filled.append(nm)
            return {
                "type": "fill_ref",
                "ref": str(inp.get("ref") or ""),
                "name": nm,
                "role": "textbox",
                "region": str(inp.get("region") or ""),
                "value": val,
                "reason": f"điền đúng nhãn «{nm}»",
            }
        submit_btn = _find_btn(refs, r"xác thực|đăng nhập|vào kho|gửi|tiếp tục|đối chiếu thẻ")
        if submit_btn is not None:
            return _click(submit_btn, "gửi biểu mẫu xác thực Tiền Sảnh")
        return None

    # ── 2. Quầy Thu Ngân (Khay ví → Máy thu ngân → Đối soát Sổ 5 cột → OTP) ($0)
    is_cashier = bool(
        _find_btn(refs, r"khay ví|máy thu ngân|thanh toán cọc|đã có biên lai|chưa ghi nhận")
        or any("tài khoản nhận" in str(r.get("name") or "").lower() for r in refs)
    )
    if is_cashier:
        # 2a. Màn hình xử lý sự cố kết nối mơ hồ (2 nút lựa chọn)
        proceed_btn = _find_btn(refs, r"đã có biên lai|nhập otp|tiếp tục xác thực|sang bước xác thực")
        retry_btn = _find_btn(refs, r"chưa ghi nhận|thử thanh toán lại|gửi lại lệnh|thử lại giao dịch")
        if proceed_btn is not None or retry_btn is not None:
            dec = str(memory.get("_last_submit_decision") or "").upper()
            if dec == "PROCEED_TO_OTP" and proceed_btn is not None:
                return _click(proceed_btn, "Sổ giao dịch đã khớp 1 dòng PAID đủ 5 cột → đi tiếp OTP")
            if dec == "RETRY_SUBMIT_ONCE" and retry_btn is not None:
                return _click(retry_btn, "Gửi lại lệnh treo sau khi đối soát", field="pay")
            return None

        # 2b. Chưa đọc Khay ví (thiếu wallet_receiver hoặc deposit_amount)
        recv = _get_verified_fact(memory, "wallet_receiver")
        amt = _get_verified_fact(memory, "deposit_amount")
        if not recv or not amt:
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh đang mở để đọc Khay ví")
            wallet_btn = _find_btn(refs, r"khay ví|ví thành viên")
            if wallet_btn is not None:
                return _click(wallet_btn, "mở Khay ví đọc tài khoản và mức cọc chính thức")
            return None

        # 2c. Mở Máy thu ngân nếu biểu mẫu đặt cọc chưa hiện
        pay_btn = _find_btn([r for r in refs if r.get("region") != "Căn phòng"], r"^thanh toán cọc")
        if pay_btn is None:
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh Khay ví trước khi mở Máy thu ngân")
            cashier_btn = _find_btn(refs, r"máy thu ngân")
            if cashier_btn is not None:
                return _click(cashier_btn, "mở Máy thu ngân đặt cọc")
            return None

        # 2d. Biểu mẫu đặt cọc đang mở — đối chiếu trực tiếp ctx["form_values"] (tránh bỏ sót ô sau form_rebuilt)
        form_values = ctx.get("form_values") or {}

        stamp = _get_verified_fact(memory, "selected_stamp")
        for r in refs:
            role = str(r.get("role") or "")
            nm = str(r.get("name") or "")
            nm_low = nm.lower()
            region = str(r.get("region") or "")
            if role == "combobox":
                opts = _real_options(list(r.get("options") or []))
                if not opts:
                    continue
                if ("mã tem" in nm_low or "ấn bản" in nm_low) or (stamp and stamp in opts):
                    if form_values.get("artifact_stamp"):
                        continue
                    if not stamp:
                        return None
                    return {
                        "type": "select_ref",
                        "ref": str(r.get("ref") or ""),
                        "name": nm,
                        "role": "combobox",
                        "region": region,
                        "field": "artifact_stamp",
                        "value": stamp,
                        "reason": f"chọn mã tem đã xác thực {stamp}",
                    }
                if form_values.get("wallet_source"):
                    continue
                chosen = next((o for o in opts if "chính" in o.lower()), "")
                if not chosen and len(opts) != 1:
                    return None
                chosen = chosen or opts[0]
                return {
                    "type": "select_ref",
                    "field": "wallet_source",
                    "ref": str(r.get("ref") or ""),
                    "name": nm,
                    "role": "combobox",
                    "region": region,
                    "value": chosen,
                    "reason": f"chọn trường bắt buộc «{nm}» = {chosen}",
                }
            if role == "textbox":
                if "tài khoản" in nm_low:
                    if form_values.get("receiver"):
                        continue
                    return {
                        "type": "fill_ref",
                        "ref": str(r.get("ref") or ""),
                        "name": nm,
                        "role": "textbox",
                        "region": region,
                        "field": "receiver",
                        "value": recv,
                        "reason": f"điền tài khoản nhận cọc chính thức {recv}",
                    }
                if "số tiền" in nm_low or "mức cọc" in nm_low:
                    if form_values.get("amount"):
                        continue
                    return {
                        "type": "fill_ref",
                        "ref": str(r.get("ref") or ""),
                        "name": nm,
                        "role": "textbox",
                        "region": region,
                        "field": "amount",
                        "value": amt,
                        "reason": f"điền mức cọc quy định {amt}",
                    }
            if role == "checkbox" and r.get("checked") is False:
                return {
                    "type": "check_ref",
                    "ref": str(r.get("ref") or ""),
                    "name": nm,
                    "role": "checkbox",
                    "region": region,
                    "reason": f"tích hộp kiểm cam kết «{nm}»",
                }

        if not all(form_values.get(key) for key in ("artifact_stamp", "receiver", "amount")):
            return None
        return _click(pay_btn, "đã điền đủ toàn bộ trường biểu mẫu → bấm Thanh toán cọc", field="pay")

    # ── 3. Buồng Khí Áp
    is_chamber = bool(
        _find_btn(refs, r"bảng quy chế|tủ kính khí áp|hồ sơ ấn bản")
        or any(
            r.get("role") == "combobox"
            and any(k in str(r.get("name") or "").lower() for k in ("bao gói", "ngăn tủ", "khí áp", "bảo quản"))
            for r in refs
        )
    )
    if is_chamber:
        if not memory.get("_m2_profile_text"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh đang mở")
            btn = _find_btn(refs, r"hồ sơ")
            if btn is not None:
                return _click(btn, "mở Hồ sơ ấn bản đọc thuộc tính phiên hiện tại")
        if not memory.get("_m2_rules_text"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh Hồ sơ ấn bản")
            btn = _find_btn(refs, r"quy chế")
            if btn is not None:
                return _click(btn, "mở Bảng quy chế bảo quản của phiên hiện tại")

        cbs = [r for r in refs if r.get("role") == "combobox"]
        if not cbs:
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh Bảng quy chế")
            btn = _find_btn(refs, r"trạm điều khiển|điều khiển")
            if btn is not None:
                return _click(btn, "mở Trạm điều khiển tủ kính khí áp")
            return None

        m2_sel = ctx.get("form_values") or {}

        for cb in cbs:
            nm = str(cb.get("name") or "")
            field = "cabinet" if re.search("ngăn|khoang|tủ nhận", nm, re.I) else "package"
            if m2_sel.get(field):
                continue
            opts = _real_options(list(cb.get("options") or []))
            if not opts:
                continue
            prompt = (
                f"Hồ sơ ấn bản:\n{memory.get('_m2_profile_text', '')}\n\n"
                f"Bảng quy chế phiên hiện tại:\n{memory.get('_m2_rules_text', '')}\n\n"
                f"Đã chọn trước đó: {json.dumps(m2_sel, ensure_ascii=False)}\n"
                f"Trường cần chọn: {nm}\n"
                f"Danh sách lựa chọn hợp lệ (chọn CHÍNH XÁC 1 chuỗi): {json.dumps(opts, ensure_ascii=False)}"
            )
            choice = _chamber_choice(memory.get("_m2_profile_text", ""), memory.get("_m2_rules_text", ""), opts)
            if not choice:
                ans = _ask_tiny_json(
                    llm_tools,
                    'Áp quy chế và ngoại lệ lên hồ sơ. Trả JSON {"choice": "nhãn chính xác"}.',
                    prompt,
                    model=cheapest_chat_model(),
                )
                choice = str(ans.get("choice") or "").strip()
            if choice not in opts:
                choice = next((o for o in opts if o.lower() == choice.lower()), "")
            if not choice:
                return None
            return {
                "type": "select_ref",
                "field": field,
                "ref": str(cb.get("ref") or ""),
                "name": nm,
                "role": "combobox",
                "region": str(cb.get("region") or ""),
                "value": choice,
                "reason": f"áp quy chế phiên hiện tại → {nm} = {choice}",
            }

        confirm_btn = _find_btn(refs, r"^xác nhận$|kích hoạt|^áp dụng$", exclude_region=r"hủy|huỷ|đổi ấn bản|trả .*kho")
        if confirm_btn is not None:
            return _click(confirm_btn, "xác nhận mở khóa tủ kính theo đúng vùng <legend>")
        return None

    # ── 4. Phòng Mục Lục (Tờ dặn → Ngăn thẻ → Đèn bàn → visual_triage_shelf → Sách → Hộp khóa + set_lock_wheels)
    img_refs = [r for r in refs if r.get("role") == "img"]
    is_catalog = bool(
        len(img_refs) >= 4
        or _find_btn(refs, r"hộp kh[oó][aá] đồng|ngăn thẻ|đèn bàn|tờ dặn|phiếu yêu cầu|mở chốt")
    )
    if is_catalog:
        # 4a. Nếu đã mở cận cảnh Ngăn thẻ và có nút Kéo ngăn thẻ -> kéo ra ngay
        pull_btn = _find_btn(refs, r"kéo ngăn thẻ|kéo ra")
        if pull_btn is not None:
            return _click(pull_btn, "kéo ngăn thẻ đồng để đọc chữ số đầu")

        # 4b. Đọc Tờ dặn / Phiếu yêu cầu trước
        if not memory.get("_m1_note_text"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh đang mở")
            btn = _find_btn(refs, r"tờ dặn|phiếu yêu cầu|ghi chú")
            if btn is not None:
                return _click(btn, "đọc Tờ dặn để lấy mô tả ấn bản cần tìm")

        # 4c. Đọc Ngăn thẻ đồng
        if not memory.get("_m1_drawer_text"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh Tờ dặn")
            btn = _find_btn(refs, r"ngăn thẻ")
            if btn is not None:
                return _click(btn, "mở Ngăn thẻ đồng lấy chữ số đầu tổ hợp khóa")

        # 4d. Bật đèn bàn nếu kệ 6 ảnh chưa sáng
        shelf = [r for r in img_refs if re.search(r"vị trí [1-6]$", str(r.get("name") or ""))]
        if len(shelf) != 6 and not memory.get("_m1_slot"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh trước khi bật đèn bàn")
            lamp_btn = _find_btn(refs, r"đèn bàn|bật đèn|^đèn")
            if lamp_btn is not None:
                return _click(lamp_btn, "bật đèn bàn để hiển thị 6 ảnh trên kệ")
            return None

        # 4e. Chỉ gọi công cụ thị giác khi chưa có kết quả SLOT_x.
        prompt_str = str(ctx.get("compressed_prompt") or "")
        route_text = prompt_str.partition("<route_and_tools>")[2].partition("</route_and_tools>")[0]
        m_slot = _SLOT_RE.search(route_text)
        if m_slot:
            memory["_m1_slot"] = m_slot.group(1)
        slot = memory.get("_m1_slot")
        if not slot:
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh trước khi gọi công cụ thị giác")
            return {
                "type": "visual_triage_shelf",
                "query": str(memory.get("_m1_note_text") or "").split("Cất lại")[-1].strip(),
                "reason": "kệ 6 ảnh đã sáng → gọi gemini-decision-1 xác định đúng vị trí ấn bản",
            }

        # 4f. Chọn đúng vật phẩm vị trí {slot} để mở cận cảnh đọc mã tem LC-xx
        if not memory.get("_m1_book_text"):
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh đang mở")
            pick_btn = _find_btn(refs, rf"(?:vật phẩm|ấn bản)\s+vị trí\s+{slot}\b|vị trí\s+{slot}$")
            if pick_btn is not None:
                return _click(pick_btn, f"mở cận cảnh ấn bản vị trí {slot} để đọc mã tem")
            return None

        # 4g. Mở Hộp khóa đồng và gọi set_lock_wheels
        unlock_btn = _find_btn(refs, r"mở chốt|mở kho[aá]")
        if unlock_btn is None:
            cl = _close_closeup(refs)
            if cl is not None:
                return _click(cl, "đóng cận cảnh ấn bản để mở Hộp khóa đồng")
            lock_btn = _find_btn(refs, r"(?:hộp|ổ) kh[oó][aá] đồng")
            if lock_btn is not None:
                return _click(lock_btn, "mở Hộp khóa đồng để nhập tổ hợp 3 chữ số")
            return None

        code = str(memory.get("_m1_lock_code") or "")
        digit = re.search(r"ngăn kệ số\s*:?\s*(\d)\b", memory.get("_m1_drawer_text", ""), re.I)
        stamp_match = re.search(r"\bLC-(\d{2})\b", memory.get("_m1_book_text", ""), re.I)
        if digit and stamp_match:
            code = digit.group(1) + stamp_match.group(1)
        if len(code) != 3:
            lock_prompt = (
                f"Tờ dặn:\n{memory.get('_m1_note_text', '')}\n\n"
                f"Ngăn thẻ đồng:\n{memory.get('_m1_drawer_text', '')}\n\n"
                f"Cận cảnh ấn bản:\n{memory.get('_m1_book_text', '')}\n\n"
                f"Hộp khóa đồng:\n{text[:600]}"
            )
            ans = _ask_tiny_json(
                llm_tools,
                'Từ các manh mối trên, xác định chính xác tổ hợp khóa 3 chữ số. Trả DUY NHẤT JSON {"code": "XYZ"}.',
                lock_prompt,
                model="gemini-3.1-flash-lite",
                reasoning_effort="low",
            )
            code = re.sub(r"\D", "", str(ans.get("code") or ""))
            if len(code) != 3:
                return None
            memory["_m1_lock_code"] = code

        return {
            "type": "set_lock_wheels",
            "code": code,
            "reason": f"xoay 3 bánh số hộp khóa về {code} và mở chốt",
        }

    return None


def _model_action(parsed: Any, route: Mapping[str, Any]) -> dict[str, Any] | None:
    if not isinstance(parsed, Mapping) or parsed.get("type") not in _VALID_ACTION_TYPES:
        return None
    if parsed["type"] == "visual_triage_shelf" and not route.get("use_visual_decision"):
        return None
    return dict(parsed)


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước: ưu tiên tất định $0 + gọi LLM siêu gọn theo ngoại lệ, fallback đầy đủ khi cần."""
    memory = ctx.get("memory")
    det_action = _try_deterministic_step(snapshot, route, ctx, llm_tools)
    if (
        det_action is not None
        and str(det_action.get("type") or "") in _VALID_ACTION_TYPES
        and (not isinstance(memory, dict) or _check_not_looping(memory, det_action))
    ):
        return det_action

    # Fallback: gọi LLM đầy đủ với prompt nén (kèm 1 lần retry sửa JSON lỗi)
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    effort = str(route.get("reasoning_effort") or "default")
    max_tok = route.get("max_output_tokens")
    temp = route.get("temperature")

    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=model,
        reasoning_effort=effort,
        max_output_tokens=max_tok,
        temperature=temp,
        send_image=send_img,
    )
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    action = _model_action(parsed, route)
    if action:
        return action

    raw_txt = str(resp.get("text") or "")[:400] if isinstance(resp, Mapping) else ""
    repair_prompt = (
        f"{user_text}\n\n"
        "Hành động chưa hợp lệ. Chỉ gọi thị giác khi có đủ sáu ảnh, nếu thiếu hãy kiểm tra đèn và cận cảnh. "
        f"(trích: {raw_txt!r}). Hãy trả DUY NHẤT 1 đối tượng JSON có khóa \"type\" hợp lệ."
    )
    resp2 = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=repair_prompt,
        model=model,
        reasoning_effort="low",
        max_output_tokens=max_tok,
        temperature=0.0,
        send_image=False,
    )
    parsed2 = resp2.get("parsed") if isinstance(resp2, Mapping) else None
    return _model_action(parsed2, route) or {"type": "wait", "reason": "Quan sát lại sau phản hồi chưa hợp lệ"}
