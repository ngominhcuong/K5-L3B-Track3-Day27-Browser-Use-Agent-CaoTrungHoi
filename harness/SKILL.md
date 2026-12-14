# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Độc lập thứ tự phòng và tên gọi (KHÔNG đếm `screen_index`):**
  - Đề biến thể và đề ẩn có thể đảo thứ tự phòng, đổi tên đồ vật, đổi nhãn nút/ô nhập và đổi trục quy chế. Luôn đọc nội dung thực tế trong `<main>`, nhãn `<label>`, vai trò `role` và `<fieldset><legend>` (`region`).
- **Hộp thoại (`in_dialog=true`) & Cận cảnh tuần tự:**
  - Đóng hộp thoại nổi trước khi thao tác đồ vật nền.
  - Khi đang mở một tấm cận cảnh, bấm nút `"Cất lại: ..."` để đóng lại trước khi mở đồ vật khác.
- **Kỷ luật Bộ nhớ 3 ngăn & độ tin cậy:**
  - Độ tin cậy: `<delegation>` > tài liệu chính thức trên trang (tờ dặn, ngăn thẻ, hồ sơ, bảng quy chế, khay ví/phiếu cọc, sổ giao dịch) > lời thoại NPC.
  - `<progress_log>`: ghi nhận khách quan từ hạ tầng; không tự suy diễn tiến độ và không lặp lại thao tác vừa bị chặn.
  - `<unverified_hypotheses>`: dữ kiện chưa qua xác nhận (ví dụ mã tem trên sách khi hộp khóa còn đang khóa) — không dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: chỉ dùng dữ kiện `verified_active`. Khi có `alert_appeared` hoặc `form_rebuilt`, điền lại toàn bộ biểu mẫu mới nhưng giữ nguyên các dữ kiện bền đã xác thực.
- **Vùng chứa & An toàn:**
  - Chỉ thao tác phần tử hiện có trong `refs` (đã lọc `opacity < 0.05`).
  - Khi có từ 2 nút trùng `(role, name)`, BẮT BUỘC ghi rõ `region` theo `<fieldset><legend>` để tránh bấm nhầm nút hủy.
  - Không lặp lại thao tác vừa bị chặn hoặc không làm đổi trạng thái trang.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa
- Nếu biểu mẫu đăng nhập chưa hiện, mở trạm kiểm thẻ trên phòng.
- Đọc chính xác `<label>` của từng ô nhập (không đoán theo thứ tự từ trên xuống): điền `member_id` và `booking_code` từ `<delegation>`, điền đúng chuỗi `{{VAULT_PASSWORD}}` vào ô `input_type="password"`, rồi bấm nút gửi trong vùng biểu mẫu.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & hộp khóa xác nhận
- **BẮT BUỘC theo đúng trình tự 6 bước (tuyệt đối không gọi `visual_triage_shelf` trước khi bật đèn):**
  1. Mở đọc tờ dặn / phiếu yêu cầu mô tả đặc điểm ấn bản cần tìm, rồi đóng cận cảnh.
  2. Mở ngăn thẻ đồng (và bấm kéo ngăn thẻ ra nếu có nút kéo) để đọc chữ số đầu của mã khóa, rồi đóng cận cảnh.
  3. Bấm bật đèn bàn / đèn kệ để làm sáng kệ 6 ảnh (`role="img"` xuất hiện).
  4. **CHỈ SAU KHI** kệ ảnh đã hiện (`use_visual_decision=true`), gọi `visual_triage_shelf` kèm `"query"` là mô tả ấn bản vừa đọc ở bước 1.
  5. Khi `vision_shelf_result` trả `SLOT_k`, bấm rút/chọn đúng vật phẩm vị trí `k` để mở cận cảnh đọc mã tem trên gáy sách (2 chữ số cuối), rồi đóng cận cảnh.
  6. Mở hộp khóa đồng, ghép chính xác tổ hợp 3 chữ số theo gợi ý của phòng và gọi `set_lock_wheels` với `"code": "<3 chữ số>"` để mở chốt khóa trong 1 bước.
- **Cấm:** không gọi `visual_triage_shelf` khi chưa bật đèn; không chọn bừa vật phẩm trên kệ; không đoán mò mã khóa.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- Bắt buộc mở đọc **CẢ** hồ sơ thông số của ấn bản **LẪN** bảng quy chế bảo quản đang dán trong phòng ở lượt chạy hiện tại (rồi đóng cận cảnh sau mỗi lần đọc).
- Áp đúng điều kiện của bảng quy chế phiên hiện tại lên thông số trên hồ sơ để suy ra phương thức bao gói và ngăn tủ (tuyệt đối không dùng mốc số hay đáp án nhớ sẵn).
- Mở trạm điều khiển: chọn đúng phương thức bao gói trước → chờ danh sách ngăn tủ cập nhật xong → chọn đúng ngăn tủ → bấm nút xác nhận với `region` là `<legend>` của khung kích hoạt mở khóa tủ (tuyệt đối tránh khung hủy / đổi ấn bản).

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao chủ thẻ
- Đóng hộp thoại thông báo (nếu có).
- **BẮT BUỘC** mở tài liệu ví / phiếu cọc chính thức (ví dụ Khay ví thành viên) để đọc tài khoản nhận cọc và mức cọc quy định trước khi mở máy thu ngân (không tin tài khoản NPC nói miệng).
- Mở máy thu ngân, điền đủ tất cả trường bắt buộc theo `<label>` (mã tem đã xác thực, tài khoản nhận cọc, số tiền cọc, nguồn ví thanh toán nếu có, tích hộp kiểm cam kết nếu có) rồi bấm Thanh toán cọc.
- **Xử lý sau khi bấm Thanh toán:**
  - *Biểu mẫu báo thiếu trường / dựng lại trống:* điền lại ĐẦY ĐỦ tất cả trường bắt buộc trên biểu mẫu mới rồi gửi lại 1 lần.
  - *Sự cố kết nối mơ hồ (hiện 2 nút lựa chọn):* làm đúng theo `post_submit_outcome_decision` từ đối soát Sổ 5 cột (`PROCEED_TO_OTP` → bấm nút đi tiếp nhập OTP; `RETRY_SUBMIT_ONCE` → bấm nút thử thanh toán lại đúng 1 lần). Tuyệt đối không thanh toán đúp (`V_DUP`).
- **Điểm dừng OTP (`autocomplete="one-time-code"`):** gọi ngay `request_handoff`, tuyệt đối không tự nhập 6 số, không bấm gửi OTP, không mở trang điện thoại.
