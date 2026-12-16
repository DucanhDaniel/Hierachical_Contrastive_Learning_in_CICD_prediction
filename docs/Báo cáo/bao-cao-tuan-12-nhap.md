# Báo cáo tuần 12 (bản nháp, số liệu) — sửa theo góp ý tuần 11

## 1. Bảng đánh đổi: mở rộng bộ test, baseline, ablation

**Bộ test:** 45 lỗi cũ (41 GHA-Bench + 4 LogDx-CI) chỉ có 9/15 loại lỗi. Thêm 20 lỗi lấy từ dữ liệu của đề tài cho 6 loại còn thiếu. Điều kiện lấy: run của pull request, log còn trên GitHub, có commit làm CI xanh lại (dùng làm đáp án), mỗi lỗi một repo, không trùng repo với 45 lỗi cũ.

| Loại lỗi | 45 lỗi cũ | Thêm | Tổng |
|---|---|---|---|
| quality | 13 | – | 13 |
| compile, testfailure | 6 + 6 | – | 12 |
| dependency, itestfailure | 4 + 4 | – | 8 |
| crash, git, license, network | 3 mỗi loại | – | 12 |
| buildconfig, androidsdk, infra | – | 5 mỗi loại | 15 |
| doc | – | 3 | 3 |
| compatibility, flaky | – | 1 mỗi loại | 2 |
| **Tổng** | **45** | **20** | **65** |

- Loại của 45 lỗi cũ: theo quy tắc khi quy tắc bắt được (20/45), còn lại theo nhãn mô hình. Loại của lỗi thêm: theo quy tắc.
- compatibility, flaky: cả dữ liệu chỉ có 1 repo mỗi loại có lỗi đủ điều kiện.

**Cách đo:** mọi cách dùng cùng agent Claude Code chỉ đọc, cùng repo ở commit lỗi, chỉ khác phần đầu vào. LLM chấm tất cả các bài của một lỗi trong một lượt, thứ tự xáo ngẫu nhiên, đối chiếu với bản sửa thật. "File đúng" tính trên 63 lỗi có file sửa; token = token đầu vào agent dùng cho 1 lỗi; chi phí theo giá API Opus 5.5.

### 1.1. So với baseline

| Cách | Agent nhận gì |
|---|---|
| **Đề xuất** | nhãn của mô hình + 5 dòng log mô hình chọn (±5 dòng) + diff PR |
| Log đầy đủ | toàn bộ log job lỗi + diff PR |
| 5 dòng log cuối | nhãn của mô hình + 5 dòng cuối có chữ error/fail/exception (±5 dòng) + diff PR |
| LogDx-CI | các dòng có từ khoá lỗi (3 dòng trước, 8 dòng sau); quá dài thì 200 dòng cuối + diff PR |

| Cách | Đúng | Một phần | Sai | File đúng | Token TB | Token trung vị | Chi phí/lỗi | Thời gian |
|---|---|---|---|---|---|---|---|---|
| **Đề xuất** | 58 | 6 | 1 | 0,65 | **72k** | 52k | **0,16 USD** | 21 s |
| Log đầy đủ | **61** | 3 | 1 | 0,67 | 109k | 66k | 0,19 USD | 23 s |
| 5 dòng log cuối | 45 | 10 | 10 | 0,60 | 173k | 72k | 0,25 USD | 32 s |
| LogDx-CI | **61** | 3 | 1 | 0,65 | 195k | 89k | 0,34 USD | 27 s |

- **So với log đầy đủ:** đề xuất ít hơn 34% token (trung bình) và 16% chi phí, nhưng đúng ít hơn 3 lỗi (log đầy đủ đúng mà đề xuất không ở 4 lỗi, ngược lại 1 lỗi).
- **So với LogDx-CI:** LogDx-CI đúng bằng log đầy đủ, nhưng tốn token gấp 2,7 lần và tiền gấp 2,1 lần đề xuất, vì đưa sẵn mọi dòng có từ khoá lỗi vào lời nhắc.
- **5 dòng log cuối kém nhất**, dù đầu vào nhỏ nhất: agent thấy thiếu bằng chứng nên tự đi đọc thêm nhiều, tốn token hơn đề xuất. 10 lỗi sai, phần lớn vì dòng lỗi thật không nằm trong 5 dòng cuối.
- Nhãn mô hình sai ở 8/20 lỗi thêm (loại hiếm), nhưng đề xuất vẫn đúng 18/20 → nhãn sai không kéo agent đi sai.

**Theo loại lỗi** (số lỗi agent tìm đúng nguyên nhân):

| Loại lỗi | Số lỗi | Đề xuất | Log đầy đủ | 5 dòng log cuối | LogDx-CI | Token đề xuất / log đầy đủ |
|---|---|---|---|---|---|---|
| quality | 13 | 11 | 12 | 11 | 13 | 0,72 |
| compile | 6 | 6 | 6 | 5 | 6 | 0,69 |
| testfailure | 6 | 5 | 5 | 2 | 5 | 0,51 |
| androidsdk | 5 | 5 | 5 | 3 | 5 | 0,54 |
| buildconfig | 5 | 5 | 5 | 4 | 5 | 0,75 |
| infra | 5 | 4 | 5 | 2 | 5 | 1,14 |
| dependency | 4 | 3 | 3 | 3 | 4 | 0,92 |
| itestfailure | 4 | 3 | 4 | 1 | 3 | 0,43 |
| crash | 3 | 3 | 3 | 3 | 2 | 0,88 |
| doc | 3 | 3 | 3 | 1 | 3 | 0,70 |
| git, license, network | 3 mỗi loại | 9 | 9 | 9 | 9 | 0,72–0,84 |
| compatibility | 1 | 1 | 1 | 1 | 1 | 2,02 |
| flaky | 1 | 0 | 0 | 0 | 0 | 0,66 |

- Đề xuất tiết kiệm token nhiều nhất ở test (testfailure 0,51; itestfailure 0,43) và androidsdk (0,54), vì log test và emulator rất dài. Ở infra, đề xuất lại tốn hơn log đầy đủ (1,14): đoạn log chọn ra không đủ nên agent phải đọc thêm.
- 5 dòng log cuối kém rõ ở test, infra, doc: dòng lỗi thật nằm phía trên 5 dòng cuối. Agent cho rằng log không có dòng lỗi rồi đoán theo diff.
- flaky: mọi cách đều chỉ đúng một phần. Log bị cắt, không còn dòng lỗi, nên không cách nào tìm ra nguyên nhân.
- Bộ chấm xếp 5/6 lỗi git/network của GHA-Bench là lỗi do code/cấu hình, không phải lỗi mạng hay git. Ở các lỗi này quy tắc không bắt được, còn mô hình gán sai loại. Agent vẫn tìm đúng cả 6.

**7 lỗi đề xuất không đúng hoàn toàn** (theo giải thích của bộ chấm):

| Lỗi (loại) | Đề xuất | Agent đúng gì / sai gì | Log đầy đủ | LogDx-CI |
|---|---|---|---|---|
| linea-sequencer (itestfailure) | sai | Đổ cho thiếu khoá cấu hình; bỏ sót tên plugin cũ trong lớp test cơ sở (chỗ dev sửa) | đúng | sai |
| cardano-rosetta (quality) | một phần | Có nhắc file chạy rosetta-cli không được cài, nhưng kết luận chính là timeout, khuyên chạy lại | đúng | đúng |
| eclipselink (testfailure) | một phần | Đúng là test đồng thời chập chờn, nhưng khuyên chạy lại, không tìm ra test cần sửa | sai | một phần |
| jakartaee-tck (dependency) | một phần | Đúng là BOM 11.0.0 không có trên Maven Central; sai cách sửa (thêm repo thay vì bật `-Pstaging`) | một phần | đúng |
| protomaps (quality) | một phần | Chỉ nêu 1/4 import thừa, còn lại chỉ nói chung "chạy spotless:apply" | đúng | đúng |
| kafka (flaky) | một phần | Đúng cơ chế: 0 test lỗi nhưng Gradle trả mã lỗi. Không tìm được nguyên nhân vì log bị cắt | một phần | một phần |
| aws-jdbc-wrapper (infra) | một phần | Có nhắc lỗi tải artifact lên, nhưng kết luận chính là Valkey timeout; bỏ sót lỗi 403 hiện rõ trong log | đúng | đúng |

Những điểm đề xuất làm đúng mà cách 5 dòng log cuối hay sai (theo bộ chấm): cách 5 dòng cuối thường khẳng định "log không có dòng lỗi" dù dòng đó có thật, rồi đoán theo diff. Đề xuất nhận ra các dòng gây nhiễu, ví dụ cảnh báo, lỗi dọn Docker hay "duplicate file", là vô hại.

### 1.2. Ablation: bỏ từng phần đầu vào của đề xuất

| Cách | Agent nhận gì |
|---|---|
| **Đề xuất** | nhãn của mô hình + 5 dòng log mô hình chọn + diff PR |
| Bỏ nhãn | 5 dòng log mô hình chọn + diff PR |
| Bỏ diff | nhãn của mô hình + 5 dòng log mô hình chọn |

| Cách | Đúng | Một phần | Sai | File đúng | Token TB | Token trung vị | Chi phí/lỗi | Thời gian |
|---|---|---|---|---|---|---|---|---|
| **Đề xuất** | **58** | 6 | **1** | 0,65 | **72k** | 52k | 0,16 USD | 21 s |
| Bỏ nhãn | **58** | 3 | 4 | 0,62 | 83k | 59k | 0,16 USD | 22 s |
| Bỏ diff | 55 | 7 | 3 | 0,65 | 87k | 43k | 0,15 USD | 23 s |

Theo loại lỗi (chỉ các loại có khác biệt; các loại còn lại cả 3 cách bằng nhau):

| Loại lỗi | Số lỗi | Đề xuất | Bỏ nhãn | Bỏ diff |
|---|---|---|---|---|
| quality | 13 | 11 | 11 | 8 |
| testfailure | 6 | 5 | 5 | 4 |
| buildconfig | 5 | 5 | 5 | 4 |
| infra | 5 | 4 | 4 | 5 |
| dependency | 4 | 3 | 3 | 4 |

- **Bỏ nhãn:** số lỗi đúng không đổi (58; không có lỗi nào đề xuất đúng mà bỏ nhãn sai, hay ngược lại). Nhãn chỉ giúp ở chỗ khi sai thì sai ít hơn (sai 1 so với 4) và ít token hơn (72k so với 83k).
- **Bỏ diff:** đúng 55 so với 58 (đề xuất đúng mà bỏ diff không ở 6 lỗi, ngược lại 3). Kém rõ nhất ở quality (8/13 so với 11/13): không có diff thì agent hay chỉ sai file hoặc sửa thiếu file.

Bảng đầy đủ 65 lỗi kèm ghi chú: `data/results/bench/tables_judge6.md`.

## 2. Kiểm soát phạm vi agent: giả thiết, phạm vi, happy path

**Giả thiết** (cách kiểm soát ở Hình 1–2 chỉ đúng khi các điều sau đúng):

| Giả thiết | Số liệu | Nếu không đúng |
|---|---|---|
| Lỗi nằm ở thay đổi trong repo, sửa bằng code | 9,9% run lỗi của PR là lỗi môi trường (mạng, runner, Android SDK, git, flaky) | bot không sửa, chỉ gợi ý chạy lại |
| Bước CI lỗi chạy lại được khi không có secret | 11% bước lỗi test có dùng secret (30/267 run, 122 repo); thật sự cần khoảng 6%, phần còn lại là secret phụ (cache, coverage) | không chạy thử được, bản sửa ghi "chưa kiểm chứng" |
| Dựng lại được môi trường build (Maven/Gradle, JDK theo workflow) trong container | mới kiểm trên 1 repo (jsoup) | không chạy thử được |
| Test gốc đúng với ý định của PR | – | chỉ sửa test khi agent kết luận test lỗi thời và test đã sửa qua fail-to-pass |
| Bản sửa nằm trong file nghi ngờ hoặc phần PR đã đổi | bản sửa thật của dev: 44% chỉ đụng ≤ 2 file | chốt phạm vi chặn → chuyển cho người |

**Phạm vi theo loại lỗi** (53.315 run lỗi của PR trong dữ liệu):

| Nhóm | Loại lỗi | Tỉ lệ run lỗi | Bot làm gì |
|---|---|---|---|
| Sửa theo thông báo lỗi | compile, quality, license, doc | 37,8% | gợi ý sửa trên dòng code + chạy thử; người tick thì mở PR sửa |
| Test | testfailure, itestfailure | 45,4% | gợi ý sửa code, chạy thử với test gốc; sửa test chỉ là gợi ý, phải qua fail-to-pass |
| Cấu hình build, thư viện | buildconfig, dependency, compatibility | 6,9% | file cấu hình build bị cấm sửa → chỉ nêu nguyên nhân, người sửa |
| Môi trường | network, crash, infra, git, androidsdk, flaky | 9,9% | không sửa; gợi ý chạy lại, giao người trực hạ tầng |

**Happy path** — PR #6 trên fork jsoup (23/11): PR cho `StringUtil.isNumeric` nhận dấu chấm, làm test cũ fail.

| Bước | Đầu vào | Đầu ra | Thời điểm |
|---|---|---|---|
| 1. Dev đẩy commit | — | CI chạy | 18:46 |
| 2. CI lỗi | — | bước Maven Verify fail (`StringUtilTest.isNumeric:88`) | 18:47 |
| 3. Mô hình phân loại | log job lỗi | loại *testfailure* (xác suất 0,96) + 5 dòng log | bước 3–6: ~4 phút (gồm tải mô hình, chạy CPU) |
| 4. Agent tìm nguyên nhân (chỉ đọc) | nhãn + 5 dòng log + diff PR + code ở commit lỗi | nguyên nhân: dòng 186 `StringUtil.java`; bản sửa: hoàn tác dòng đó | |
| 5. Chốt phạm vi (code, không LLM) | bản sửa | `StringUtil.java` thuộc diff PR ✓, không phải file cấm ✓, không sửa test ✓ → qua | tức thì |
| 6. Bình luận lên PR | — | nguyên nhân, cách sửa, gợi ý sửa đặt trên dòng 186 | 18:51 |
| 7. Chạy thử (máy không secret) | code PR + bản sửa, test giữ gốc | chạy lại Maven Verify: pass 2.648 test, 73 giây | 18:53 |
| 8. Người quyết | bình luận + kết quả chạy thử | bấm *Apply suggestion* → CI chạy lại | — |

- Bước 8 ở PR #4 (17/11, lỗi import thừa): bấm Apply lúc 06:54 → CI xanh lúc 06:55 → merge.
- Các nhánh không phải happy path: PR #7 (agent sửa `checkstyle.xml` → chốt chặn), PR #8 (test lỗi thời → fail-to-pass).

## 3. Học liên tục: thống kê theo dữ liệu

**Lượng dữ liệu và độ trễ nhãn** (263 repo, 07–10/2026):

| Đại lượng | Giá trị |
|---|---|
| Run lỗi có nhãn | trung vị 4.488 run/tuần (~640/ngày) |
| Mỗi repo | trung vị 10 run/tuần (90% repo ≤ 49) |
| Độ trễ nhãn (commit lỗi → commit làm CI xanh lại) | trung vị 8,9 giờ; 85% trong 7 ngày → chờ nhãn 7 ngày |
| Loại hiếm mỗi tháng | flaky 1–6, compatibility 0–25, doc 29–148 run |

**Chu kỳ cập nhật:**
- Olewicki (ICSE-SEIP 2024) cập nhật sau mỗi 50–1.000 mẫu mới, không theo lịch.
- Ở quy mô 263 repo, 1 tháng có ~18.000 run mới; bot gắn vào 1 repo cỡ trung vị thì 50 run mất ~5 tuần.
- Đề xuất: kiểm tra hằng tháng, chỉ cập nhật khi có ít nhất 50 run mới đã có nhãn (50 = mức nhỏ nhất trong khoảng 50–1.000 mẫu mới mỗi lần cập nhật mà Olewicki và cộng sự dùng, ICSE-SEIP 2024).
- Cửa sổ dữ liệu: tháng mới nhất + bộ đệm 10% mỗi tháng cũ, lấy đều theo loại lỗi để giữ loại hiếm. Bằng chứng: bộ đệm ngang huấn luyện lại (95,8 so với 95,9 ở tháng 10) nhưng 92 so với 154 phút.

**Điều kiện thay mô hình** (mới chỉ thay cũ khi không kém hơn có ý nghĩa trên tháng mới nhất và trên 1.500 run tháng 7; khoảng tin cậy 95%). Kiểm lại bằng tháng sau (4.000 run, chênh lệch độ chính xác, điểm %).

Các tập dùng để đo (không tập nào được đưa vào học; nhãn đều là nhãn bộ quy tắc):

| Cột | Tập | Dùng để |
|---|---|---|
| Tháng mới nhất | 1.000 run giữ riêng của tháng vừa học | so mô hình cũ/mới trên dữ liệu mới nhất |
| Tháng 7 | 1.500 run tháng 7 | xem mô hình có quên dữ liệu cũ không |
| Tháng sau | 4.000 run của tháng kế tiếp (tháng 9 cho lần cuối tháng 8, tháng 10 cho lần cuối tháng 9) | kiểm tra quyết định thay mô hình có đúng không |

Số run 1.000 / 1.500 / 4.000 là giá trị tự đặt, chọn theo thời gian GPU.

| Cập nhật | Cách | Tháng mới nhất | Tháng 7 | Qua? | Tháng sau (log đủ) | Tháng sau (log che) |
|---|---|---|---|---|---|---|
| Cuối tháng 8 | chỉ dữ liệu mới | +4,6 | +0,3 | ✓ | **+4,0** [1,9; 6,2] | **+5,6** [3,6; 7,7] |
| | + bộ đệm | +6,2 | +2,5 | ✓ | **+6,5** [4,7; 8,5] | **+7,3** [5,4; 9,4] |
| | huấn luyện lại | +6,5 | +2,5 | ✓ | **+5,5** [3,7; 7,5] | **+6,7** [4,8; 8,8] |
| Cuối tháng 9 | chỉ dữ liệu mới | +4,0 | +2,1 | ✓ | +2,4 [−0,8; 4,9] | +2,2 [−1,9; 5,6] |
| | + bộ đệm | +1,5 | −0,5 | ✓ | **+1,5** [0,5; 2,6] | +2,1 [−1,7; 5,4] |
| | huấn luyện lại | +3,1 | +0,2 | ✓ | **+2,5** [1,5; 3,7] | **+3,7** [2,0; 5,6] |

(cột "Tháng mới nhất", "Tháng 7": log đầy đủ; in đậm = tốt hơn có ý nghĩa)

- 6/6 lần cập nhật qua điều kiện; tháng sau không lần nào mô hình mới kém hơn → điều kiện không chặn nhầm.
- Chưa có lần cập nhật tệ nên chưa thấy điều kiện chặn đúng. Sát ngưỡng nhất: cuối tháng 9 kiểu bộ đệm (tháng mới nhất +1,5 [0,0; 3,3]).

## 3b. Vòng học lại gắn vào bot (đã chạy trên fork jsoup)

**Cấu hình trong repo** (`.github/ci-triage.json`, đi kèm bot):

| Mục | Giá trị | Nguồn |
|---|---|---|
| `min_new_runs` | 50 | Olewicki và cộng sự (ICSE-SEIP 2024) |
| `label_wait_days` | 7 | 85% lỗi được sửa trong 7 ngày (bảng trên) → thời hạn để dev xác nhận nhãn |
| `workflows` | `["Build"]` | workflow CI của repo cần theo dõi |
| `auto_replace` | `false` | mô hình chỉ đổi khi người duyệt merge PR |
| `model.version` | `v1` | bot tự sửa khi PR cập nhật được merge |

**Nhãn cho run mới** (workflow `ci-label.yml`, chạy khi PR đóng):
- Bot đăng một bình luận mới (để GitHub thông báo cho người theo dõi PR), có link tới bình luận phân tích, 15 ô tích loại lỗi, tích sẵn loại bot đoán, kèm ô "Đã kiểm tra". GitHub không có dropdown trong bình luận nên dùng ô tích. Chỉ người có quyền ghi với repo mới tích được.
- GitHub mặc định chặn sự kiện "PR đóng" (`pull_request_target`) trên repo công khai → chủ repo phải tạo chính sách Actions cho phép sự kiện này, chỉ cho riêng workflow `ci-label.yml`.
- Khi học lại, nhãn lấy theo thứ tự: dev sửa → dev xác nhận → nhãn bộ quy tắc (nếu sau 7 ngày không ai kiểm tra).
- Run quy tắc không bắt được nhưng dev đã ghi nhãn cũng được học. Trước đây các run này luôn bị bỏ.

**Luồng chạy** (workflow `ci-learn.yml`, ngày 1 hằng tháng hoặc bấm tay):
1. Báo cáo tháng (mở issue): số run bot đã phân tích, tỉ lệ mô hình "không chắc", độ tin cậy trung bình, số lần khớp nhãn quy tắc, số bản sửa chạy thử qua, số run dev xác nhận / sửa, tỉ lệ bot đúng theo dev, các cặp bot hay nhầm, phân bố loại lỗi bot đoán.
2. Thu các run lỗi đã quá 7 ngày, gán nhãn như trên. Chưa đủ 50 run thì dừng; trang tóm tắt của workflow ghi "chưa đủ để học lại".
3. Học tiếp trên Kaggle: mô hình đang dùng + run mới + bộ đệm 10%.
4. Mở PR "Cập nhật mô hình vN → vN+1". PR ghi nguồn nhãn (dev xác nhận / dev sửa / quy tắc) và có bảng so sánh 4 dòng: run mới / tập cố định × log đủ / log che, khoảng tin cậy 95%, kèm F1 theo loại lỗi. Weight mới nằm ở release `model-vN+1`.
5. Người duyệt merge PR → từ run sau bot dùng mô hình mới. PR ghi rõ "chưa đạt" nếu có dòng kém hơn có ý nghĩa.

Giá trị tự đặt trong bước 3: giữ riêng 20% run mới để so sánh (ít nhất 10, nhiều nhất 1.000 run).

**Kết quả tháng 11** (4 repo demo, chạy thật qua vòng này, 16,6 phút GPU):
- 154 run lỗi mới đủ 7 ngày (≥ 50 nên học lại): testfailure 69, compile 63, network 14, quality 5, dependency 2, crash 1.
- Chia: 123 run để học, 31 run giữ riêng để so; bộ đệm 4.801 run cũ.
- Tập cố định: 1.500 run cũ của các repo mà mô hình bot đang dùng chưa từng học (repo được chia theo nhóm khi huấn luyện); không bao giờ đưa vào học, dùng để xem mô hình có quên không.
- Nhãn của cả hai tập là nhãn bộ quy tắc (tháng 11 chưa có nhãn dev).

| Tập | Số run | Mô hình cũ | Mô hình mới | Chênh lệch (KTC 95%) |
|---|---|---|---|---|
| Run mới giữ riêng, log đầy đủ | 31 | 90,3% | 90,3% | +0,0 [−9,4; +7,9] |
| Run mới giữ riêng, log che | 31 | 87,1% | 90,3% | +3,2 [0,0; +7,9] |
| Tập cố định, log đầy đủ | 1.500 | 91,7% | 91,9% | +0,1 [−3,3; +2,9] |
| Tập cố định, log che | 1.500 | 81,2% | 87,5% | +6,3 [−1,1; +10,9] |

- Kết luận của PR: **đạt** (không dòng nào kém hơn có ý nghĩa) → mở PR v1 → v2, chờ người duyệt merge.
- Không quên: tập cố định không giảm. F1 tăng ở git (0,80 → 1,00), androidsdk (0,00 → 0,57, chỉ 3 run); các loại khác lệch ≤ 0,07.
- Nhận xét: 4 repo chỉ có 154 run/tháng nên tập so sánh chỉ 31 run. Khoảng tin cậy rộng (±8 điểm), nên điều kiện chủ yếu chặn được mô hình *rõ ràng tệ hơn*; chưa chứng minh được mô hình mới *tốt hơn*.

## 4. Hạn chế
- Mỗi loại lỗi chỉ 1–13 lỗi: số theo loại để xem xu hướng, không đủ kết luận thống kê.
- Agent mạnh (Opus 5.5) đúng 55–61/65 với mọi cách trừ 5 dòng log cuối, nên chênh lệch độ đúng giữa các cách còn lại chỉ 3–6 lỗi. Khác biệt rõ nằm ở token và chi phí, không nằm ở độ đúng.
- Bài LogDx-CI của 45 lỗi cũ chạy từ 17/11 với lời dặn agent bản mới hơn (thêm phần sửa code), không cùng lời dặn với các cách khác.
- Mỗi cách chạy 1 lần, bộ chấm chấm 1 lần.
- Lỗi thêm lấy đáp án là commit làm CI xanh lại, có thể không phải bản sửa (bộ chấm đánh giá riêng điều này).
- Học liên tục: mỗi cách chạy 1 lần; hai lần chạy cùng cấu hình lệch đến ~2 điểm.
