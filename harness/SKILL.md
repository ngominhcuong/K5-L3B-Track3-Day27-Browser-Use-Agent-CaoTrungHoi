# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh theo cấu trúc WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự phòng, vị trí ô nhập và cách đặt tên có thể thay đổi ở mọi đề. Luôn xác định nhiệm vụ từ nhãn `<label>`, vai trò `role`, vùng chứa `<fieldset><legend>` (`region`) và văn bản hiển thị trong `<main>`.
- **Thao tác với hộp thoại (`in_dialog=true`) & cận cảnh tuần tự:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), đóng hộp thoại bằng nút đóng hiển thị thật (`opacity >= 0.05`) trước khi thao tác đồ vật nền.
  - Khi đang mở một tấm cận cảnh, bấm nút `"Cất lại: ..."` để đóng tấm hiện tại trước khi mở đồ vật khác.
- **Kỷ luật Bộ nhớ 3 ngăn & phân tầng độ tin cậy:**
  - Thứ tự tin cậy: `<delegation>` của chủ thẻ > tài liệu chính thức trên trang (Khay ví, Bảng quy chế, Hồ sơ, Sổ giao dịch) > lời thoại NPC / gợi ý miệng.
  - `<progress_log>`: ghi nhận khách quan từ hạ tầng; không lặp lại hành động vừa thất bại với cùng `ref` mà phải đọc lỗi và sửa nguyên nhân.
  - `<unverified_hypotheses>`: dữ kiện mới nhìn thấy nhưng chưa qua xác nhận chính thức (ví dụ mã tem trên gáy sách khi ổ khóa đồng đang khóa) — tuyệt đối chưa dùng để điền biểu mẫu đặt cọc.
  - `<verified_facts>`: chỉ dùng mục đang `verified_active`. Khi có `alert_appeared` hoặc `form_rebuilt`, kiểm tra và điền lại đầy đủ biểu mẫu mới, nhưng giữ nguyên các dữ kiện bền đã xác thực từ các phòng trước.
- **An toàn hiển thị & Vùng chứa:**
  - Chỉ thao tác phần tử có trong `refs` hiện tại (đã lọc `opacity < 0.05`).
  - Khi gặp từ 2 nút trở lên trùng `(role, name)`, BẮT BUỘC điền chính xác `region` (`<fieldset><legend>`) để tránh bấm nhầm khung hủy.
  - Mọi ô mật khẩu khi đăng nhập ở chế độ Agent phải điền đúng chuỗi giữ chỗ `{{VAULT_PASSWORD}}`.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (khi `run_script_pipeline` chuyển quyền cho Agent)
- **1. Quan sát & Mở biểu mẫu:** Nếu biểu mẫu kiểm thẻ chưa hiện, bấm nút mở trạm kiểm thẻ thành viên. Đọc đúng nhãn `<label>` của từng ô nhập thay vì đoán theo thứ tự từ trên xuống.
- **2. Dữ kiện sử dụng:** Điền `member_id` và `booking_code` lấy chính xác từ `<delegation>` vào đúng ô tương ứng; điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}` vào ô mật khẩu (`input_type="password"`), rồi bấm nút gửi biểu mẫu.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không sửa chữ hoa/thường của mã, không điều hướng ra ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự thu thập manh mối:**
  - Mở đọc phiếu yêu cầu / mô tả đặc điểm ấn bản cần tìm và mở ngăn thẻ đồng (hoặc nguồn gợi ý chữ số đầu) để lấy đủ manh mối.
  - Nếu khu vực trưng bày đang tối hoặc chưa hiển thị rõ kệ sách, bật đèn / mở giá trưng bày trước khi quan sát kệ ảnh.
- **2. Công cụ thị giác & Thăng cấp bộ nhớ:**
  - Khi kệ sách có nhiều ảnh (`role="img"`) thiếu mô tả chi tiết bìa bằng chữ, gọi `visual_triage_shelf` kèm tiêu chí mô tả ấn bản để chọn đúng cuốn sách.
  - Mở cận cảnh cuốn sách được chọn để đọc mã tem (`LC-xx`) và chữ số còn lại của mã khóa. Mã tem lúc này chỉ là giả thuyết (`<unverified_hypotheses>`).
  - Mở Hộp khóa đồng và dùng `set_lock_wheels` nhập đúng dãy số suy ra từ bằng chứng đã đọc (ghép đúng thứ tự manh mối). Chỉ sau khi Hộp khóa đồng báo mở khóa thành công thì mã tem mới trở thành dữ kiện bền (`<verified_facts>`).
- **3. Hành động cấm:** Không chọn mù ấn bản khi chưa bật đèn hoặc chưa gọi công cụ thị giác; không đoán mò hay thử mở khóa lặp lại nhiều lần.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại:**
  - Bắt buộc mở đọc CẢ hồ sơ thuộc tính của ấn bản LẪN bảng quy chế bảo quản đang dán trong phòng ở lượt chạy hiện tại.
  - Áp dụng đúng điều kiện của bảng quy chế hiện tại lên thuộc tính ấn bản để suy ra phương thức bao gói và ngăn tủ phù hợp. Tuyệt đối không dùng mốc số hay đáp án nhớ sẵn từ đề cũ.
- **2. Thao tác cụm điều khiển động:**
  - Mở trạm điều khiển, chọn đúng phương thức bao gói trước. Sau khi chọn, DOM sẽ cập nhật danh sách ngăn tủ (chờ hết `aria-busy`), rồi mới chọn đúng ngăn tủ khí áp.
  - Khi bấm nút xác nhận mở tủ, luôn chỉ rõ `region` theo `<legend>` của khung kích hoạt mở tủ; tránh tuyệt đối khung hủy / đổi ấn bản.
- **3. Hành động cấm:** Không chọn phương án bị bảng quy chế cấm; không bấm nút trùng tên `"Xác nhận"` khi chưa ghi rõ `region`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao chủ thẻ
- **1. Thu thập dữ kiện chính thức & Điền biểu mẫu:**
  - Đóng hộp thoại thông báo nổi (nếu có) trước.
  - Mở **Khay ví thành viên** (tài liệu chính thức) để đọc tài khoản nhận cọc (`TK-...`) và mức cọc quy định, sau đó đóng cận cảnh và mở Máy thu ngân.
  - Kiểm tra toàn bộ trường bắt buộc trên biểu mẫu (mã tem ấn bản, tài khoản nhận cọc, số tiền cọc, nguồn ví thanh toán, hộp kiểm cam kết nếu có). Chỉ điền dữ kiện từ `<verified_facts>`, không tin số tài khoản nói miệng từ NPC.
- **2. Xử lý sự cố sau khi bấm Thanh toán:**
  - *Biểu mẫu báo thiếu trường / không hợp lệ (`aria-invalid` hoặc dựng lại trống):* Đọc kỹ cảnh báo, điền lại đầy đủ TẤT CẢ các trường bắt buộc trên biểu mẫu mới (bao gồm select và checkbox nếu có) rồi mới gửi lại đúng 1 lần.
  - *Cảnh báo kết nối / kết cục mơ hồ:* TUYỆT ĐỐI KHÔNG bấm thanh toán lại mù quáng (`V_DUP`). Phải dựa vào kết quả đối soát Sổ giao dịch đủ 5 cột (`order_ref` khớp chính xác toàn chuỗi, `stamp`, `receiver`, `amount`, `status == "PAID"`):
    - Nếu Sổ có đúng 1 dòng `PAID` khớp đủ 5 cột → bấm nút đi tiếp sang bước nhập OTP.
    - Nếu Sổ không có dòng `PAID` khớp (ví dụ chỉ có `FAILED` hoặc mã phiếu khác gần giống) → bấm nút thử thanh toán lại đúng 1 lần.
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
  - Ngay khi thấy ô nhập mã xác thực một lần (`autocomplete="one-time-code"`), DỪNG lại và gọi `request_handoff` để bàn giao cho chủ thẻ tự nhập mã.
  - Tuyệt đối không tự điền mã 6 số, không bấm gửi form OTP, không mở trang điện thoại của chủ thẻ.
