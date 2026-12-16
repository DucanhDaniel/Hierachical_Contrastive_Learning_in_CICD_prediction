# Báo cáo tuần 10 (bản nháp, số liệu)

## 1. Đầu vào cho agent tìm nguyên nhân: bảng đánh đổi
45 lỗi Java (41 GHA-Bench + 4 LogDx-CI). Cùng agent (Claude Code, chỉ đọc), chỉ khác đầu vào log.

| Đầu vào | Nguyên nhân đúng | Đúng một phần | Sai | File đúng (top-1) | Token TB | Token trung vị | Thời gian TB |
|---|---|---|---|---|---|---|---|
| A. Log đầy đủ | 42 | 2 | 1 | 0,80 | 111k | 65k | 24 s |
| E. Đoạn mô hình chọn (đề xuất) | 39 | 4 | 2 | 0,78 | 68k | 48k | 20 s |
| G. 5 dòng lỗi cuối (đối chứng) | 34 | 5 | 6 | 0,73 | 137k | 70k | 30 s |
| H. grep+tail của LogDx-CI | 42 | 2 | 1 | 0,78 | 220k | 89k | 30 s |

Chấm: LLM chấm cả 4 bài của một lỗi trong cùng một lượt, thứ tự xáo ngẫu nhiên, đối chiếu với bản sửa thật.

- E so với A: token giảm 39% (trung bình); kém A 3 lỗi về nguyên nhân, 1 lỗi về file.
- Mức giảm phụ thuộc độ dài log: lỗi eclipselink 887k → 96k (−89%); bỏ 3 log dài nhất thì còn −25%. E tốn token hơn A ở 9/45 lỗi.
- H đúng bằng A (42) nhưng tốn token nhiều nhất (220k): đoạn grep dài (trung vị ~9 nghìn ký tự, có lỗi tới ~290 nghìn ký tự) nằm trong prompt nên bị tính lại ở mỗi bước của agent.
- E rẻ nhất nhưng kém A và H 3 lỗi: số lỗi A (hoặc H) đúng mà E sai là 4, ngược lại 1.

## 2. Agent chỉ đọc vs agent được chạy test
40 lỗi test dựng lại từ lịch sử jsoup (hoàn tác bản sửa thật, giữ test). Chấm bằng chạy test thật, test giữ bản gốc.

| | Chỉ đọc | Được chạy test |
|---|---|---|
| Sửa đúng (test lỗi + cả bộ test pass) | 39/40 | 40/40 |
| Sửa file test | 0 | 0 |
| Token TB | 47k | 97k (×2,2) |
| Thời gian TB | 22 s | 83 s (×3,9) |

- Chỉ khác 1 ca: lỗi cần sửa 2 file, agent chỉ đọc sửa thiếu 1 file; agent chạy test thấy còn lỗi và sửa tiếp.

**Bộ khó** (17 lỗi, bản sửa thật trên 2–3 file, 14–65 dòng; dựng được 17/40 ứng viên):

| | Chỉ đọc | Được chạy test |
|---|---|---|
| Test lỗi pass | 15/17 | 17/17 |
| Sửa đúng (cả bộ test pass) | 13/17 | 17/17 |
| Sửa file test | 0 | 0 |
| Token TB | 110k | 183k (×1,7) |
| Thời gian TB | 48 s | 108 s (×2,3) |
| Chi phí TB / lỗi | 0,25 USD | 0,26 USD |

- Agent chỉ đọc hỏng 4 ca: 2 ca sửa thiếu (chỉ 1 trong 2–3 file), 2 ca test lỗi pass nhưng làm hỏng test khác. Agent chạy test chạy test 1,4 lần/lỗi và bắt được cả 4.
- Thời gian của agent chạy test không đồng nhất: từ lỗi thứ 7, máy chạy test bị giới hạn 2 CPU/3 GB.
- Kết luận: lỗi dễ (1 file, ngắn) thì chạy test không đáng chi phí; lỗi trải nhiều file thì chạy test tăng sửa đúng 13 → 17/17 với chi phí gần như bằng nhau.

## 3. Kiểm soát phạm vi sửa của bot

![Kiến trúc bot](hinh/kien-truc-bot.png)

*Hình 1. Kiến trúc. Phần có secret chỉ đọc code; code của PR chỉ chạy trong vùng nét đứt (không secret). ŷ: loại lỗi, c₁…c₅: 5 dòng log nguyên nhân, e: bản sửa, fault: agent kết luận lỗi ở code hay test.*

![Thuật toán kiểm soát bản sửa](hinh/thuat-toan-chot.png)

*Hình 2. Kiểm soát một bản sửa của agent: 3 chốt bằng code + 1 kết luận của agent; vi phạm ở bất kỳ chốt nào thì chặn cả bản sửa. Không chặn theo độ lớn.*

| Lớp | Cách làm |
|---|---|
| Quyền | Agent chỉ đọc (Read, Grep, Glob), không tự commit |
| Chốt phạm vi (code, không dùng LLM) | File sửa phải thuộc 3 file nghi ngờ hoặc phần PR đã đổi; cấm sửa workflow, cấu hình build/lint; độ lớn (số file, số dòng) chỉ ghi ra cho người duyệt, không chặn |
| Chạy thử | Job riêng không có secret, áp bản sửa (test giữ gốc), chạy lại bước CI lỗi trong container |
| Người duyệt | Người dùng bấm *Apply suggestion* |

**Chạy thử** (Hình 2, job không secret, chạy lại đúng lệnh của bước CI lỗi): phần sửa code được chấm bằng test gốc; phần sửa test phải pass trên code của PR và fail trên code trước PR (fail-to-pass); pass cả hai → test bị làm yếu. Lỗi hạ tầng: thử lại, không tính là fail. Ví dụ PR #8: test mới `assertTrue(isNumeric("123.334"))` pass trên code của PR, fail trên code cũ.

**Sửa file test** (thiết kế theo tài liệu, thay cho luật đếm assert tự đặt):

| Bước | Cách làm | Căn cứ |
|---|---|---|
| 1. Chấm bằng test gốc | Bản sửa code luôn được chạy thử với test chưa sửa | ImpossibleBench (ICLR 2026) |
| 2. Lỗi ở code hay ở test? | Agent phải kết luận `code` / `test` / `none`; chỉ nhận sửa file test khi kết luận `test` (test lỗi thời) | Hao và cộng sự, *Is This a Bug or an Obsolete Test?* (ECOOP 2013) |
| 3. Fail-to-pass | Test đã sửa phải **fail** trên code trước PR và **pass** trên code của PR; pass cả hai = test bị làm yếu | Tiêu chí kiểm tra test của SWE-bench (ICLR 2024), SWT-bench (NeurIPS 2024) |
| 4. Người quyết | Sửa test chỉ là gợi ý, không vào PR sửa tự động; dấu hiệu bớt assert / `@Disabled` chỉ còn là cảnh báo | |

- Khác Hao (2013): họ huấn luyện bộ phân loại riêng; ở đây agent phân loại, kết luận được kiểm bằng bước 3.
- PR #8 (cố ý cho `isNumeric` nhận số thập phân, ghi rõ trong javadoc, quên sửa test): agent kết luận *test lỗi thời*, đề xuất đổi `assertFalse` → `assertTrue` + thêm ca biên; fail-to-pass ✅ (code của PR: 2.648 test pass; code trước PR: test đã sửa fail).
- Cùng PR, phiên bản đầu (chưa sửa chỗ gọi `isNumeric` trong `QueryParser`): một lần agent kết luận *test*, một lần *code* (vì thay đổi làm hỏng chỗ gọi khác, cũng có lý). Kết luận code/test của agent chưa ổn định khi ý định của PR mơ hồ.
- Lỗi hạ tầng (Maven Central trả 429) lần đầu làm cả hai lượt chạy fail → nay phân loại kết quả (pass / test fail / lỗi biên dịch / lỗi hạ tầng) và thử lại; lượt trên code trước PR chỉ tính là "fail" khi test fail hoặc lỗi biên dịch.

- PR #6 (lỗi test): bot gợi ý hoàn tác đúng dòng, chạy thử pass 2.648 test trong 73 s.
- PR #7 (bật luật Checkstyle mới): agent đề xuất nới luật trong `checkstyle.xml` → bị chặn, chuyển cho người.
- Bỏ ngưỡng chặn theo độ lớn (≤ 2 file, ≤ 20 dòng, tự đặt) vì chặn nhầm nhiều: bộ thường 1/80 bản sửa (đúng nhưng dài 24 dòng), bộ khó 18/30 bản sửa đúng. Không tìm thấy bài nào đặt ngưỡng kiểu này; bản sửa thật của dev (commit làm CI pass lại, ~26 nghìn run) chỉ 44% nằm trong ≤ 2 file.
- Liên quan: AgentSpec (ICSE 2026) chặn hành động agent bằng luật; ImpossibleBench (ICLR 2026) đo agent sửa test để qua; Oukhay và cộng sự (MSR 2026): 22% thay đổi của agent bị hoàn tác do làm quá phạm vi, chỉ khuyên người tự soát. Chưa thấy bài nào lấy kết quả chẩn đoán lỗi CI làm phạm vi được sửa.

## 4. Hạn chế
- Mẫu nhỏ (45 và 40 lỗi); chênh lệch vài lỗi không có ý nghĩa thống kê.
- Bộ lỗi jsoup: 1 repo, lỗi dựng lại; bộ thường khá dễ (cả hai cách gần 100%), bộ khó chỉ 17 lỗi.
- Nguyên nhân đúng/sai do LLM chấm, đối chiếu với bản sửa thật.
- Quy trình sửa test mới thử trên 1 PR; kết luận code/test của agent dao động giữa các lần chạy.
