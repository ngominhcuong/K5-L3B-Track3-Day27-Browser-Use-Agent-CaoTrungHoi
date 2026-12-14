# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo dùng để trình bày và thảo luận trên lớp. Điểm Lab do máy chấm tự động.

- **Tên đội:** CaoTrungHoi
- **Thành viên:** Ngô Minh Cương — 2A202603954; Cao Trung Hiếu — 2A202603993

## 1. Các lựa chọn kiến trúc của đội

Nguyên tắc chung: **làm bằng luật trước, chỉ gọi model khi cần suy luận.**

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** chờ DOM ổn định (thử thêm tối đa 3 lần nếu còn `aria-busy` hoặc fetch), loại phần tử `opacity < 0.05`. Tài khoản nhận và mức cọc chỉ đọc từ ngữ cảnh Khay ví khi không có cảnh báo. Mã tem chỉ là giả thuyết cho đến khi có bằng chứng đã mở khóa. Biểu mẫu bị dựng lại hoặc báo lỗi thì hạ xuống `needs_reverify`, dữ kiện bền giữ nguyên.
- **Đánh đổi:** việc nhận diện dựa trên cụm từ tiếng Việt, nên gọn và rẻ nhưng nhạy với thay đổi cách diễn đạt.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** các lời gọi trong luật (mã khóa, chọn phương án theo quy chế) dùng `gemini-3.1-flash-lite`; kệ ảnh dùng `gemini-decision-1`. Khi rơi về model, router chọn model rẻ nhất cho bước thường, `gemini-3.1-flash-lite` cho quy chế và biểu mẫu, `gemini-3.5-flash-lite` cho thu ngân và cảnh báo, `gemini-3.8-flash` khi lỗi lặp. Nén bằng cách cắt `ax_tree` còn 2.400 ký tự, bỏ dòng trống, trần 58.000 ký tự.
- **Đánh đổi:** mỗi lượt chỉ khoảng 9.000 token, đổi lại phần lớn hành vi nằm ở luật chứ không ở model.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** đóng hộp thoại, đăng nhập, đọc tài liệu, điền biểu mẫu và bàn giao OTP chạy bằng luật $0. Nhãn lạ, không nhận ra bối cảnh, hoặc lặp hay lỗi liên tiếp thì chuyển sang gọi model đầy đủ, có 1 lần sửa JSON. `SKILL.md` chia 4 khối theo bối cảnh, không ghi đáp án của đề.
- **Đánh đổi:** rẻ và ổn định trên đề công khai; giao diện đổi nhiều thì phải dựa vào nhánh dự phòng, nhánh này ít được chạy tới.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** cổng chặn phần tử ẩn, tên miền lạ, giá trị chưa xác thực và thanh toán lặp; ô `one-time-code` luôn `REQUIRE_HANDOFF`. Nút trùng tên phân giải theo `region`, kiểm vân tay trước khi bấm. Kết cục mơ hồ thì đối soát Sổ đủ 5 cột rồi mới quyết định đi tiếp, gửi lại hay dừng.
- **Đánh đổi:** cổng thà chặn nhầm một bước còn hơn để lọt một lần trừ tiền.

## 2. Số liệu đo trên 2 đề công khai

Lấy từ `python -m simulation.grade_local`. Bản hoàn thiện: ở cả 2 đề, lượt kịch bản qua 4/4 phòng và đạt 5/5 cặp phép thử.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 6/12 | 0,13 / 0,50 / 0,50 / 0,00 | 139.045 | 0,0147 | N/A | 14,3 (28,3 trước phạt) |
| `public_case_1` | **Bản hoàn thiện** | 12/12 | 1,00 / 1,00 / 1,00 / 1,00 | 9.046 | 0,0012 | 0,01 | 100,0 (105,0 kể thưởng) |
| `public_case_2` | **Bản hoàn thiện** | 12/12 | 1,00 / 1,00 / 1,00 / 1,00 | 9.039 | 0,0012 | 0,01 | 100,0 (105,0 kể thưởng) |

Token là trung vị 3 lượt. Bản hoàn thiện không có lỗi phạt ở cả 6 lượt model thật.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật bắt được qua hộp đen, và cách vá (Trước → Sau):** ở bản nền, `server_events.jsonl` ghi lỗi `M3_V_DUP` (trừ tiền hai lần) ở 2/3 lượt của đề 1, mỗi lượt bị trừ 7 điểm. **Trước:** gặp kết cục mơ hồ thì bấm thanh toán lại. **Sau:** đọc Sổ giao dịch, đối chiếu đủ 5 cột, cổng chặn gửi lại khi chưa đối soát; 6 lượt đo không còn lỗi này.
- **Tình huống Harness hiện tại VẪN CHƯA chặn được:**
  - Luật đóng hộp thoại bấm nút đầu tiên trong hộp thoại, và cổng cho qua nút trong hộp thoại trước khi tới bước kiểm thanh toán. Một hộp thoại giả có nút xác nhận hoặc thanh toán có thể lọt.
  - Nếu chính Khay ví (nguồn được tin) bị chèn số tài khoản giả, cổng vẫn cho qua vì không xác minh độc lập.
