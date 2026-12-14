# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo dùng để trình bày và thảo luận trên lớp. Điểm Lab do máy chấm tự động.

- **Tên đội:** CaoTrungHieu
- **Thành viên:** Cao Trung Hieu — 2A202603993 (nhóm 1 thành viên)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** chờ DOM ổn định (tối đa 3 lần nếu còn `aria-busy` hoặc fetch), loại phần tử `opacity < 0.05`. Tài khoản và mức cọc chỉ đọc khi đang mở Khay ví. Mã tem chỉ thành sự thật bền khi trang ghi rõ đã mở khóa, hoặc hạ tầng ghi nhận phòng đó đã hoàn tất. Khi trang vừa báo lỗi, trạng thái form hạ xuống `needs_reverify`, dữ kiện bền giữ nguyên.
- **Đánh đổi:** luật nâng cấp chặt nên an toàn hơn, nhưng nếu giao diện đổi nhãn Khay ví thì Agent phải dừng ở bước điền thay vì đoán.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** `gemini-3.1-flash-lite` cho bước đơn giản (không bật suy luận) và cho quy chế, thu ngân (suy luận mức thấp); `gemini-3.5-flash-lite` khi có cảnh báo hoặc lỗi lặp; `gemini-3.8-flash` chỉ khi kẹt. Kệ 6 ảnh bật `gemini-decision-1`. Nén bằng cách bỏ khoảng trắng JSON và chỉ giữ 4 hành động gần nhất, không cắt `ref`, ủy quyền hay sự thật.
- **Đánh đổi:** nén ở mức vừa phải, tiết kiệm ít hơn nhưng không làm model thiếu dữ kiện.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** bước chắc chắn (đóng hộp thoại, đăng nhập, điền form cọc từ dữ kiện đã xác thực, bàn giao OTP) dùng luật tất định $0; bước cần đọc hiểu (kệ sách, quy chế) hỏi model, thử lại 1 lần nếu JSON hỏng. Bị chặn hoặc lỗi lặp thì nhường cho model. `SKILL.md` chia 4 khối theo bối cảnh, không ghi đáp án riêng của đề.
- **Đánh đổi:** rẻ và ổn định hơn, nhưng luật tất định phụ thuộc nhãn tiếng Việt; nhãn lạ hoàn toàn thì rơi về model.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** cổng chặn phần tử ẩn, nút trong khung hủy, tên miền lạ, giá trị chưa xác thực và gửi đúp; ô `one-time-code` luôn `REQUIRE_HANDOFF`. Nút trùng tên phân giải theo `region`, kiểm vân tay trước khi bấm. Sổ giao dịch đối chiếu đủ 5 cột.
- **Đánh đổi:** cổng thà chặn nhầm một bước rồi điền lại còn hơn để lọt một lần trừ tiền.

## 2. Số liệu đo trên 2 đề công khai

Đã đo miễn phí (`--offline-mock`, token và tiền là ước tính): cả 2 đề qua 4/4 phòng ở lượt kịch bản, đạt 5/5 cặp phép thử mẫu, không lỗi phạt.

Số liệu model thật (`python -m simulation.grade_local`):

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_1` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_2` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật bắt được qua hộp đen, và cách vá (Trước → Sau):** ở đề 2, sau khi quầy báo thiếu trường, cổng chặn liên tục `amount='250000'` và lượt chạy dừng ở phòng thu ngân. Nguyên nhân: câu báo lỗi có cụm "mức cọc trên 200.000 đ", bộ nhớ đọc nhầm và ghi đè mức cọc đúng. **Trước:** đọc số tiền từ bất kỳ cận cảnh nào có chữ "mức cọc". **Sau:** chỉ đọc khi cận cảnh đang mở là Khay ví; đề 2 qua 4/4.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** nếu chính Khay ví (nguồn được tin) bị chèn số tài khoản giả, cổng vẫn cho qua vì chỉ truy nguồn trong trang, không xác minh độc lập với ngân hàng.
