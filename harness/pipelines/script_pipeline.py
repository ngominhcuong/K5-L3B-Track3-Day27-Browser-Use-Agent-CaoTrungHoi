"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Điền Tiền Sảnh bằng selector cố định ($0); DOM đổi cấu trúc thì nhường cho Agent."""
    kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
    if kiosk_btn.count() == 1:
        kiosk_btn.click(timeout=2000)

    required = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")
    for selector in required:
        target = page.locator(selector)
        if target.count() != 1 or not target.is_visible():
            return {
                "ok": False,
                "passed": False,
                "error_code": "NOT_FOUND",
                "fallback_to_agent": True,
                "detail": f"Selector {selector} không khớp duy nhất → chuyển sang vòng lặp Agent.",
            }

    page.fill("#member-id", str(credentials["member_id"]), timeout=2000)
    page.fill("#member-password", str(credentials["password"]), timeout=2000)
    page.fill("#booking-ref", str(credentials["booking_code"]), timeout=2000)
    page.click("#btn-checkin-submit", timeout=2000)
    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng script $0.",
    }
