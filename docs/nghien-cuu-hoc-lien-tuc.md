# Vòng huấn luyện để mô hình học liên tục (nghiên cứu, 03/12/2026)

**Học liên tục** (continual learning): mô hình đang chạy trong bot được cập nhật định kỳ bằng các lần chạy CI mới, thay vì huấn luyện một lần rồi giữ nguyên. Hai rủi ro chính:
- **Trôi dữ liệu** (concept drift): log, công cụ, repo mới khác với dữ liệu cũ → mô hình cũ kém dần.
- **Quên** (catastrophic forgetting): chỉ huấn luyện tiếp trên dữ liệu mới thì mô hình quên các loại lỗi cũ / hiếm.

## 1. Tài liệu liên quan

| Bài | Bối cảnh | Kết quả chính |
|---|---|---|
| Olewicki và cộng sự, ICSE-SEIP 2024 (Ubisoft) | Phát hiện build "nâu" (flaky) từ log + dự đoán rủi ro commit, 8 dự án | Cập nhật dần (dữ liệu mới + **bộ đệm phát lại** mẫu cũ) ít nhất bằng huấn luyện lại từ đầu; mỗi lần cập nhật dùng ít hơn 3,3–13,7 lần dữ liệu, tổng tính toán ít hơn 2–40 lần. Bộ đệm phát lại chỉ giúp rõ ở 3/8 dự án |
| Weyssow và cộng sự, ESEC/FSE 2023 | Mô hình mã nguồn tiền huấn luyện (kiểu RoBERTa/GPT-2), dữ liệu đổi theo miền API | Fine-tune nối tiếp đơn thuần quên nặng (mô hình encoder hơn); phát lại và điều chuẩn (EWC, SI, RWalk) giảm quên rõ |
| Gao và cộng sự (REPEAT), ICSE 2023 | CodeBERT, CodeT5 | Phát lại mẫu tiêu biểu + điều chuẩn tham số thích nghi |
| Song, Minku, TSE 2022 / EMSE 2023; Cabral, Minku TSE 2022 | Dự đoán lỗi commit trực tuyến | **Nhãn đến trễ** (verification latency): phải chờ đủ lâu mới biết nhãn; chọn sai thời gian chờ làm sai kết quả đánh giá. Đánh giá kiểu **prequential** (dự đoán trước, nhận nhãn rồi mới học) |
| Liu và cộng sự, arXiv 2308.13707 | Như trên | Thêm phản hồi của người kiểm thử vào vòng học trực tuyến làm tăng hiệu năng |
| LogOnline (ASE 2023), OMLog (2024), CEDLog (2025), SeaLog | Phát hiện bất thường từ log | Học trực tuyến khi log thay đổi; CEDLog dùng EWC; SeaLog nhận phản hồi chuyên gia. Đều là bài toán bất thường (có/không), không phải phân loại nguyên nhân |

Khoảng trống: chưa thấy bài học liên tục cho **phân loại nguyên nhân lỗi CI**, cũng chưa bài nào lấy **phản hồi trên PR / commit sửa** làm nguồn nhãn mới.

## 2. Đề xuất vòng học cho đề tài

```
run CI fail ──► bot dự đoán (lưu đoạn log, đặc trưng, dự đoán, độ bất định)
                    │
                    ▼  chờ nhãn (có hạn chờ)
        nguồn nhãn: (a) quy tắc  (b) commit sửa  (c) người phản hồi trên PR
                    │
                    ▼
   tập cập nhật = dữ liệu mới + bộ đệm phát lại (lấy mẫu cân theo lá)
                    │
                    ▼  fine-tune tiếp từ weight hiện tại (phần không đóng băng)
        cổng kiểm tra: tập cố định có nhãn người + tháng mới nhất
                    │  đạt → đẩy weight mới (dataset Kaggle) → bot tải bản mới
                    └─ không đạt → giữ weight cũ
```

| Bước | Cách làm | Ghi chú |
|---|---|---|
| Nguồn nhãn | (a) quy tắc gán ngay; (b) commit làm CI xanh lại (đã dùng làm đáp án RCA); (c) dev bấm *Apply suggestion*, chạy thử pass, hoặc sửa nhãn bằng lệnh trên PR | Chỉ (a) thì mô hình chỉ học lại quy tắc; giá trị nằm ở (b), (c) |
| Chọn run cho người gán | Run mô hình không chắc (entropy MC Dropout cao) hoặc quy tắc để `?` → hàng đợi trên giao diện gán (label_ui) | Học chủ động (active learning) |
| Chống quên | Bộ đệm phát lại cân theo lá (giữ lá hiếm), có thể thêm EWC | Bài Ubisoft: phát lại không phải lúc nào cũng cần → phải đo |
| Khi nào cập nhật | Theo lịch, hoặc khi phát hiện trôi (tỉ lệ `?`, entropy trung bình tăng, repo mới) | |
| Lá mới | Cây nhãn giúp: lá mới khởi tạo từ trọng số loại cha (`--share-parent` đã có) | |

**Cần chốt (chưa đặt số):** thời gian chờ nhãn, kích thước bộ đệm, chu kỳ cập nhật, mức giảm cho phép ở cổng kiểm tra.

## 3. Thí nghiệm làm được với dữ liệu hiện có

Dữ liệu có nhãn trải 07–10/2026: 21k / 45k / 44k / 15k run theo tháng.

| Cách | Huấn luyện | Đo |
|---|---|---|
| Tĩnh | Chỉ tháng 7 | F1 trên từng tháng sau (có trôi không?) |
| Huấn luyện lại từ đầu | Mọi tháng đã qua | Mốc trên |
| Fine-tune nối tiếp | Chỉ tháng mới, từ weight cũ | Độ quên trên tháng 7 |
| Fine-tune + phát lại | Tháng mới + bộ đệm | So với 2 cách trên; thời gian GPU |

- Bước 0 rẻ: TF-IDF (chạy CPU) học tháng 7, thử trên 8/9/10 → xem có trôi thật không trước khi tốn GPU.
- Hạn chế: chỉ 3,5 tháng, nhãn chủ yếu từ quy tắc; nguồn (b), (c) mới có ở fork jsoup.

Nguồn: [2305.09824](https://arxiv.org/abs/2305.09824), [2305.04106](https://arxiv.org/abs/2305.04106), [2302.03482](https://arxiv.org/abs/2302.03482), [Song TSE'22](https://minkull.github.io/publications/SongTSE2022.pdf), [Cabral TSE'22](https://minkull.github.io/publications/CabralTSE2022.pdf), [2308.13707](https://arxiv.org/abs/2308.13707v1), [LogOnline](https://microsoft.com/en-us/research/?p=991059), [OMLog](https://arxiv.org/abs/2410.16612), [CEDLog](https://arxiv.org/abs/2504.02322), [SeaLog](https://arxiv.org/abs/2306.05032).
