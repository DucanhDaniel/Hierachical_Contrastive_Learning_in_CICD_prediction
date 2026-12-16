# Báo cáo tuần 11 (bản nháp, số liệu)

## 1. Câu hỏi
Mô hình phân loại trong bot được huấn luyện một lần. Log, công cụ build và repo thay đổi theo thời gian, nên câu hỏi là: mô hình có kém dần không, và có cần một vòng cập nhật định kỳ (học liên tục) không?
- **Trôi dữ liệu:** dữ liệu mới khác dữ liệu lúc huấn luyện, nên mô hình cũ kém dần.
- **Quên:** nếu chỉ huấn luyện tiếp trên dữ liệu mới, mô hình quên các loại lỗi cũ hoặc hiếm.

## 2. Tài liệu liên quan
| Bài | Bối cảnh | Kết quả chính |
|---|---|---|
| Olewicki và cộng sự [1] | Ubisoft: phát hiện build "nâu" từ log, dự đoán rủi ro commit; 8 dự án | Cập nhật dần (dữ liệu mới + bộ đệm phát lại mẫu cũ) ít nhất bằng huấn luyện lại từ đầu; mỗi lần dùng ít hơn 3,3–13,7 lần dữ liệu, tính toán ít hơn 2–40 lần |
| Weyssow và cộng sự [2]; Gao và cộng sự [3] | Mô hình mã nguồn tiền huấn luyện, dữ liệu đổi dần | Huấn luyện tiếp nối đơn thuần thì quên nặng; phát lại mẫu cũ và phạt thay đổi trọng số quan trọng (EWC [8]) giảm quên |
| Song, Minku [4]; Cabral, Minku [5] | Dự đoán commit lỗi theo thời gian | Nhãn đến trễ: chọn sai thời gian chờ thì đánh giá sai; trôi dữ liệu + nhãn trễ làm mô hình kém ổn định |
| Liu và cộng sự [6] | Như trên | Thêm phản hồi của người kiểm thử vào vòng học làm tăng hiệu năng |
| LogOnline [7] | Phát hiện bất thường từ log | Học trực tuyến khi log thay đổi; bài toán có/không bất thường, không phân loại nguyên nhân |

Chưa thấy bài học liên tục cho phân loại nguyên nhân lỗi CI, hoặc dùng phản hồi trên PR / commit sửa làm nhãn mới.

## 3. Thử nghiệm: mô hình có kém dần theo tháng không?
Dữ liệu: 61.552 run có nhãn, tạo từ 07 đến 25/10/2026 (tháng 7: 11.424; 8: 20.189; 9: 21.371; 10: 8.568). Mô hình: TF-IDF + hồi quy logistic (chạy CPU, chỉ để trả lời có trôi hay không). Mỗi tháng test chỉ học từ các tháng trước nó.

![Độ chính xác theo tháng](hinh/hoc-lien-tuc.png)


Độ chính xác ở lá (%). "Che": xoá dòng bằng chứng mà quy tắc dùng, mô phỏng run quy tắc không bắt được.

- Học một lần: sau 3 tháng giảm 8,3 điểm (log đầy đủ), 9,1 điểm (log che).
- Cùng 11,4k run, dữ liệu tháng gần nhất hơn tháng 7: tháng 9 +2,9 điểm, tháng 10 +7,4 điểm (khoảng tin cậy 95%, lấy lại theo repo: [+1,3; +4,5] và [+3,2; +12,8]).
- Không chỉ do repo mới: trên repo đã có trong tháng 7, học một lần vẫn giảm 90,5 → 88,3 → 82,0 (log che).
- Lá giảm mạnh nhất ở tháng 10 (F1, log che, học một lần → tháng liền trước cùng cỡ): dependency 0,63 → 0,86; itestfailure 0,70 → 0,86; license 0,21 → 0,67.
- Một repo (NYRDS/remixed-dungeon) chiếm 267/975 run được sửa đúng nhờ dữ liệu mới; bỏ repo này kết luận không đổi (tháng 10, log che: 83,1 → 88,0).

## 4. Đề xuất vòng học cho bot
| Bước | Cách làm |
|---|---|
| Thu | Mỗi run lỗi bot đã xử lý: lưu đoạn log, đặc trưng, dự đoán, độ không chắc chắn |
| Nhãn | Quy tắc (ngay); commit làm CI xanh lại; dev bấm *Apply suggestion* / chạy thử pass / sửa nhãn trên PR. Run mô hình không chắc → hàng đợi cho người gán |
| Học | Huấn luyện tiếp từ weight hiện tại trên dữ liệu mới + bộ đệm mẫu cũ lấy đều theo lá [1][3] |
| Kiểm | So mô hình mới với mô hình đang dùng trên tháng mới nhất (cả hai chưa học) và tập cố định có nhãn người; chỉ thay khi mô hình mới không kém hơn có ý nghĩa thống kê, ngược lại giữ bản cũ |

**Thông số trong tài liệu:**

| Thông số | Giá trị trong bài | Cách bài chọn |
|---|---|---|
| Thời gian chờ nhãn | 15 / 30 / 60 / 90 ngày; đề xuất mặc định 15 ngày cho đánh giá [4]; 90 ngày cho huấn luyện (Cabral và cộng sự 2019, dẫn trong [4]) | Theo độ trễ nhãn thực tế của dự án (trung vị thời gian phát hiện lỗi ~90 ngày) |
| Cỡ bộ đệm | 5–20% số mẫu mỗi lần cập nhật, giữ 5–15 lần gần nhất, lấy cân theo nhãn [1]; 1% dữ liệu huấn luyện [3]; 200 mẫu [2] | [1] dò trên tập kiểm định (F1 trung vị 5 lần chạy); [2] lấy theo bài trước, không dò |
| Chu kỳ cập nhật | Mỗi 50–1.000 mẫu mới (theo số commit/job, không theo lịch) [1]; khi phát hiện trôi [5] | [1] dò trên tập kiểm định |
| Điều kiện thay mô hình | Không bài nào đặt mức giảm cho phép; [1] giữ epoch tốt nhất trên cửa sổ kiểm định gần nhất rồi dùng luôn | – |

**Độ trễ nhãn trên dữ liệu đề tài** (commit lỗi → commit làm CI xanh lại trên cùng nhánh/PR; commit lỗi trước 25/09, theo dõi đến 25/10): 64% trong 70.841 commit lỗi có commit sửa. Trong số đó: trung vị 8,9 giờ; 75% trong 3 ngày, 85% trong 7 ngày, 90% trong 14 ngày, 97% trong 30 ngày. Nhãn đến nhanh hơn nhiều so với dự đoán commit lỗi (~90 ngày).

**Chọn thời gian chờ nhãn 7 ngày**, vì:
- Chờ càng lâu thì nhãn từ commit sửa càng đủ, nhưng mô hình cập nhật càng chậm; mục 3 cho thấy dữ liệu mới quan trọng.
- 7 ngày nhận được 85% số nhãn sẽ đến. Chờ 14 ngày chỉ thêm 5 điểm (90%) nhưng chậm gấp đôi; chờ 3 ngày mất 10 điểm (75%).
- Hết thời gian chờ mà chưa có commit sửa thì run giữ nhãn quy tắc, không bị gán nhãn khác. Khác dự đoán commit lỗi [4][5]: ở đó hết thời gian chờ thì commit bị coi là "không lỗi", nên chờ ngắn sinh nhãn sai; ở đây chờ ngắn chỉ làm thiếu nhãn, không làm sai nhãn.
- Giá trị chọn từ phân bố trên, chưa kiểm bằng thử nghiệm; sẽ so 3 / 7 / 14 ngày khi bot có phản hồi thật.

**Điều kiện thay mô hình (chọn so với mô hình cũ):** đo độ chính xác ở lá của mô hình mới và mô hình đang dùng trên cùng hai tập: (a) phần giữ riêng của tháng mới nhất, (b) tập cố định có nhãn người. Tính khoảng tin cậy 95% của chênh lệch (lấy lại theo repo). Mô hình mới bị loại nếu kém hơn có ý nghĩa ở bất kỳ tập nào (cận trên khoảng tin cậy < 0), cả log đầy đủ lẫn log che. Không đặt mức giảm cho phép. Khác [1]: [1] luôn thay bằng mô hình mới.

Thử nghiệm ở mục 6: bộ đệm 10% mỗi tháng cũ (giá trị [1] dùng ở 6/8 dự án), cập nhật mỗi tháng; tập cố định tạm dùng 1.500 run tháng 7 không bao giờ được học (chưa có đủ nhãn người theo tháng).

## 5. Hạn chế
- Mục 3 dùng TF-IDF; ở mục 6 mỗi cách chỉ chạy một lần, hai lần chạy cùng cấu hình lệch đến 2,2 điểm.
- Nhãn tháng test vẫn từ quy tắc; dữ liệu chỉ 3,5 tháng, tháng 10 thiếu.
- Lỗi lặp lại qua vài lần chạy liên tiếp (cùng repo) có thể làm lợi thế của dữ liệu mới lớn hơn thực tế.

## 6. Thử nghiệm với mô hình chính
Thử nghiệm ở mục 3 lặp lại với mô hình chính (UniXcoder, cấu hình đang dùng trong bot), 4 cách cập nhật, Kaggle T4. Mỗi tháng test 4.000 run; 1.000 run của tháng mới nhất giữ riêng để chọn epoch; 1.500 run tháng 7 không bao giờ được học, dùng để đo quên.

![Hình 2](hinh/mo-hinh-chinh-theo-thang.png)

Hình 2. Mô hình chính theo tháng, 4 cách cập nhật, vạch dọc: khoảng tin cậy 95% theo repo.

![Hình 3](hinh/quen-va-thoi-gian.png)

Hình 3. Trái: tháng 7 giữ riêng sau mỗi lần cập nhật (đo quên). Phải: phút GPU T4 mỗi lần cập nhật.

- Cập nhật hằng tháng tốt hơn rõ so với học một lần: tháng 10 cao hơn 6,9–9,0 điểm (log đầy đủ), khoảng tin cậy của chênh lệch không chứa 0 ở cả 3 cách. Macro-F1 ở lá tháng 10 tăng từ 0,63 lên 0,79–0,85: loại lỗi ít gặp được lợi nhiều nhất.
- Bộ đệm so với chỉ học dữ liệu mới: tháng 9 +2,4 điểm [+1,2; +4,0]; tháng 10 +2,0 điểm [0,0; +4,7] (sát ranh giới có ý nghĩa).
- Bộ đệm so với huấn luyện lại từ đầu: ngang nhau (tháng 10, chênh lệch [−0,6; +0,8]), nhưng thời gian không tăng theo số tháng (92 so với 154 phút ở lần cập nhật thứ hai; huấn luyện lại tăng theo tổng dữ liệu). Khớp với kết luận của [1].
- Không thấy quên: 1.500 run tháng 7 không giảm sau các lần cập nhật mà còn tăng (95,0 → 96,9–97,7), kể cả khi chỉ học dữ liệu mới. Với 3 tháng dữ liệu, quên chưa phải vấn đề; bộ đệm có lợi chủ yếu ở tháng mới.
- Học một lần cũng tụt ở mô hình chính: tháng 8 → 10 giảm 3,0 điểm (log đầy đủ), 3,2 điểm (log che); ít hơn TF-IDF (8,3 điểm, mục 3).
- Hai lần chạy cùng cấu hình lệch nhau: học một lần chạy trên Colab L4 được 89,1 ở tháng 10 (Kaggle 86,9); học tiếp chỉ dữ liệu mới được 94,5 ở tháng 9 (Kaggle 92,8). Chênh lệch dưới ~2 điểm giữa các cách chưa đủ để kết luận; lợi ích của cập nhật (≥ 4 điểm) có ở cả hai lần chạy.
- Chọn cho bot: học tiếp + bộ đệm (như đề xuất ở mục 4).

**Vì sao TF-IDF tụt nhiều hơn mô hình chính?**

![Hình 4](hinh/tfidf-va-mo-hinh-chinh.png)

Hình 4. Học một lần: tháng 8 → tháng 10, TF-IDF và mô hình chính (hai lần chạy).

- Không do chọn phần log: đọc đúng đầu vào của mô hình chính, TF-IDF vẫn tụt như cũ.
- Không do từ mới: tỉ lệ từ không có trong từ vựng tháng 7 gần như không đổi (32% tháng 7, 34% tháng 10).
- Do TF-IDF khớp từ cụ thể (tên dự án, job, test) với nhãn của tháng 7. Ví dụ NYRDS/remixed-dungeon: tháng 10 lỗi phụ thuộc 372 lần liên tiếp ở job "Flavors build check" (trước đó job này gần như không có lỗi có nhãn); TF-IDF đoán đúng 40% (nhầm sang test tích hợp), mô hình chính đúng 162/162 (cả hai lần chạy).
- Không chỉ do repo này: bỏ nó đi, TF-IDF vẫn tụt 6,7 điểm, mô hình chính 1,2 (Colab) / 4,0 (Kaggle) điểm (log che).
- Giải thích hợp lý (chưa tách riêng): mô hình chính được tiền huấn luyện trên code nên hiểu nghĩa thông báo lỗi, và có đặc trưng giai đoạn/công cụ bị lỗi, ít đổi theo tháng.

**Điều kiện thay mô hình** (đang chạy trên Kaggle): dự đoán 1.000 run giữ riêng của tháng 8 và tháng 9 bằng từng mô hình đã lưu, áp điều kiện ở mục 4 cho mỗi lần cập nhật, rồi đối chiếu quyết định với kết quả tháng sau.

## Tài liệu tham khảo
[1] D. Olewicki, S. Habchi, M. Nayrolles, M. Faramarzi, S. Chandar, B. Adams. On the Costs and Benefits of Adopting Lifelong Learning for Software Analytics – Empirical Study on Brown Build and Risk Prediction. ICSE-SEIP 2024. doi:10.1145/3639477.3639717
[2] M. Weyssow, X. Zhou, K. Kim, D. Lo, H. Sahraoui. On the Usage of Continual Learning for Out-of-Distribution Generalization in Pre-trained Language Models of Code. ESEC/FSE 2023. doi:10.1145/3611643.3616244
[3] S. Gao, H. Zhang, C. Gao, C. Wang. Keeping Pace with Ever-Increasing Data: Towards Continual Learning of Code Intelligence Models. ICSE 2023. arXiv:2302.03482
[4] L. Song, L. L. Minku. A Procedure to Continuously Evaluate Predictive Performance of Just-In-Time Software Defect Prediction Models During Software Development. IEEE Transactions on Software Engineering, 2022.
[5] G. Cabral, L. L. Minku. Towards Reliable Online Just-in-Time Software Defect Prediction. IEEE Transactions on Software Engineering, 2022.
[6] X. Liu, Y. Zhou, Y. Tang, J. Qian, Y. Zhou. Human-in-the-loop Online Just-in-Time Software Defect Prediction. arXiv:2308.13707, 2023.
[7] X. Wang, J. Song, X. Zhang, J. Tang, W. Gao, Q. Lin. LogOnline: A Semi-Supervised Log-Based Anomaly Detector Aided with Online Learning Mechanism. ASE 2023. doi:10.1109/ASE56229.2023.00043
[8] J. Kirkpatrick và cộng sự. Overcoming Catastrophic Forgetting in Neural Networks. PNAS 114(13), 2017.
