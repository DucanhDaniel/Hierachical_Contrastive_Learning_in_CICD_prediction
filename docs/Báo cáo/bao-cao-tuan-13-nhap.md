# Báo cáo tuần 13 (bản nháp) — quy trình tích hợp bot vào repo mới

## 1. Mục tiêu

Trước đây, muốn dùng bot ở một repo khác phải chép các file workflow và dùng tài khoản Kaggle của người phát triển để tải mô hình. Tuần này bot được đóng gói và phát hành như một thư viện: repo mới chỉ cần thêm **một file**.

| | Trước | Bây giờ |
|---|---|---|
| File cần thêm | 4 file workflow (2 file để mô hình học lại, nay tách riêng) | 1 file, khoảng 15 dòng |
| Tải mô hình | Cần tài khoản Kaggle của người phát triển | Tự tải từ GitHub, có kiểm tra file |
| Secret (khóa bí mật) bắt buộc | Có | Không |
| Nhận bản mới | Chép lại file | Tự động theo phiên bản `v1` |
| Tài liệu | Chưa có | Trang web Anh – Việt |

## 2. Các bước tích hợp

1. Thêm file `.github/workflows/ci-bot.yml` vào nhánh mặc định, ghi tên workflow build của repo.
2. (Tùy chọn) Thêm token Claude vào Secrets để bot tìm nguyên nhân, đề xuất cách sửa và chạy thử bản sửa.
3. (Tùy chọn) Thêm `.github/ci-triage.json` để khai báo người phụ trách và ngôn ngữ bình luận.

Từ đó, mỗi khi CI của một pull request (PR) bị lỗi, bot tự bình luận vào PR đó. Muốn gỡ bot, chỉ cần xóa file ở bước 1.

| Bot làm được gì | Mặc định | Có token Claude |
|---|---|---|
| Phân loại lỗi, chỉ ra dòng log, gợi ý người xử lý | Có | Có |
| Tìm nguyên nhân, đề xuất cách sửa, chạy thử bản sửa | Không | Có |

## 3. Kiến trúc

Code trong PR có thể do người lạ viết, nên phần giữ khóa bí mật và phần chạy code được tách riêng:

- **Job phân tích** giữ token nhưng không chạy code của PR. Claude chỉ được đọc code.
- **Job chạy thử** chạy code của PR trong container, không có khóa bí mật và không có quyền nào.
- **Job báo cáo** chỉ ghi kết quả chạy thử vào bình luận.
- PR gửi từ repo của người ngoài (fork) mặc định không được gọi Claude.

![Hình 1. Luồng xử lý khi CI của một PR bị lỗi. Ô viền nét đứt chỉ chạy khi có token Claude.](hinh/tuan-13/kien-truc.png)

## 4. Thử nghiệm

Thử trên repo SchoolManager (Java, Maven), không có trong dữ liệu huấn luyện, với 2 PR cố ý gây lỗi:

| | PR 1: unit test lỗi | PR 2: lỗi biên dịch |
|---|---|---|
| Phân loại | Đúng | Đúng |
| Nguyên nhân (có Claude) | Đúng | Đúng |
| Chạy thử bản sửa | Đạt, 21 giây | Đạt, 25 giây |
| Token Claude | 27 nghìn | 39 nghìn |

Thời gian từ lúc CI lỗi đến khi có bình luận: khoảng 2 phút ở mức mặc định. Khi bật Claude, cả luồng mất khoảng 3 phút. Sau khi phát hành v1.1.0, chạy lại PR 2 vẫn cho kết quả đúng và bản sửa đạt.

![Hình 2. Bình luận thật của bot ở PR 1 (phần đầu).](hinh/tuan-13/binh-luan.png)

## 5. Kết quả bàn giao

- Mã nguồn và bản phát hành: github.com/DucanhDaniel/ci-triage-bot. Mới nhất là v1.1.0, thêm lựa chọn bình luận bằng tiếng Việt hoặc tiếng Anh.
- Trang tài liệu: ducanhdaniel.github.io/ci-triage-bot (tiếng Việt: thêm `/vi/`)
- Khi có phiên bản mới, hệ thống tự chạy test và thử mô hình thật trước. Nếu có bước lỗi, các repo đang dùng vẫn giữ bản cũ.

## 6. Hạn chế và việc tiếp theo

- Mới thử 2 lỗi trên 1 repo. Cần thử thêm repo Gradle, Android và nhiều loại lỗi hơn.
- Chưa thử trên PR thật: nút tạo PR sửa lỗi và PR từ fork.
- Chạy lại nhiều lần thì gợi ý sửa trên dòng code bị lặp.
- Mô hình trong bản phát hành là cố định, chưa tự học thêm từ lỗi mới.
