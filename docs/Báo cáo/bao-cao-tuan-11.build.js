// Báo cáo tuần 11 (bản ngắn, từ bao-cao-tuan-11-nhap.md). Chạy: node bao-cao-tuan-11.build.js <đường dẫn .docx>
// Số liệu: data/results/drift (python -m project3.model.drift); hình: hinh_tuan_11.py.
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType,
  HeadingLevel, AlignmentType, LevelFormat, BorderStyle, PageNumber, Footer, ImageRun, TableLayoutType,
} = require("docx");

const W = 9638; // A4, lề 2 cm
const FONT = "Arial";

function runs(text, opts = {}) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).filter(Boolean).map((s) => {
    if (s.startsWith("**")) return new TextRun({ text: s.slice(2, -2), bold: true, ...opts });
    if (s.startsWith("`")) return new TextRun({ text: s.slice(1, -1), font: "Consolas", ...opts, size: (opts.size || 22) - 2 });
    return new TextRun({ text: s, ...opts });
  });
}
const P = (t, o = {}) => new Paragraph({ children: runs(t), spacing: { after: 120 }, ...o });
const H1 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_1, keepNext: true, children: [new TextRun(t)] });
const B = (t, level = 0) => new Paragraph({ children: runs(t), numbering: { reference: "bul", level }, spacing: { after: 60 } });
const CAP = (t) => new Paragraph({ children: [new TextRun({ text: t, italics: true, size: 18 })], spacing: { before: 60, after: 200 } });

const border = { style: BorderStyle.SINGLE, size: 4, color: "BFBFBF" };
const borders = { top: border, bottom: border, left: border, right: border };
function table(head, rows, widths, opts = {}) {
  const sum = widths.reduce((a, b) => a + b, 0);
  const ws = widths.map((w) => Math.round((w / sum) * W));
  ws[ws.length - 1] += W - ws.reduce((a, b) => a + b, 0);
  const size = opts.size || 18;
  const cell = (t, i, isHead) => new TableCell({
    width: { size: ws[i], type: WidthType.DXA }, borders,
    shading: isHead ? { type: ShadingType.CLEAR, fill: "1F4E79", color: "auto" } : undefined,
    margins: { top: 50, bottom: 50, left: 90, right: 90 },
    children: String(t).split("\n").map((line) => new Paragraph({
      alignment: i > 0 && !isHead && /^[−+\-]?[\d.,%/ ksUSD]+$/.test(line.replace(/\*\*/g, "")) ? AlignmentType.RIGHT : AlignmentType.LEFT,
      children: runs(line, isHead ? { size, color: "FFFFFF", bold: true } : { size }),
    })),
  });
  return new Table({
    width: { size: W, type: WidthType.DXA }, columnWidths: ws, layout: TableLayoutType.FIXED,
    rows: [new TableRow({ tableHeader: true, children: head.map((h, i) => cell(h, i, true)) }),
      ...rows.map((r) => new TableRow({ children: r.map((c, i) => cell(c, i, false)) }))],
  });
}
const SP = () => new Paragraph({ children: [], spacing: { after: 60 } });
function IMG(file, widthPx = 640) {
  const data = fs.readFileSync(path.join(__dirname, file));
  const w = data.readUInt32BE(16), h = data.readUInt32BE(20);
  return new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 120 }, keepNext: true,
    children: [new ImageRun({ type: "png", data, transformation: { width: widthPx, height: Math.round(widthPx * h / w) } })] });
}


const REF = (t) => new Paragraph({ children: runs(t, { size: 18 }), spacing: { after: 60 }, indent: { left: 360, hanging: 360 } });

const body = [
  new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun("BÁO CÁO TUẦN 11")] }),
  P("Đề tài: Phân loại nguyên nhân lỗi build CI/CD theo cây nhãn phân cấp"),
  P("Thời gian: thứ Sáu 27/11/2026 – thứ Năm 03/12/2026"),

  H1("1. Câu hỏi"),
  P("Mô hình phân loại trong bot được huấn luyện một lần. Log, công cụ build và repo thay đổi theo thời gian, nên câu hỏi là: mô hình có kém dần không, và có cần một vòng cập nhật định kỳ (học liên tục) không?"),
  B("**Trôi dữ liệu:** dữ liệu mới khác dữ liệu lúc huấn luyện, nên mô hình cũ kém dần."),
  B("**Quên:** nếu chỉ huấn luyện tiếp trên dữ liệu mới, mô hình quên các loại lỗi cũ hoặc hiếm."),

  H1("2. Tài liệu liên quan"),
  table(["Bài", "Bối cảnh", "Kết quả chính"], [
    ["Olewicki và cộng sự [1]", "Ubisoft: phát hiện build \"nâu\" từ log, dự đoán rủi ro commit; 8 dự án", "Cập nhật dần (dữ liệu mới + bộ đệm phát lại mẫu cũ) ít nhất bằng huấn luyện lại từ đầu; mỗi lần dùng ít hơn 3,3–13,7 lần dữ liệu, tính toán ít hơn 2–40 lần"],
    ["Weyssow và cộng sự [2]; Gao và cộng sự [3]", "Mô hình mã nguồn tiền huấn luyện, dữ liệu đổi dần", "Huấn luyện tiếp nối đơn thuần thì quên nặng; phát lại mẫu cũ và phạt thay đổi trọng số quan trọng (EWC [8]) giảm quên"],
    ["Song, Minku [4]; Cabral, Minku [5]", "Dự đoán commit lỗi theo thời gian", "Nhãn đến trễ: chọn sai thời gian chờ thì đánh giá sai; trôi dữ liệu + nhãn trễ làm mô hình kém ổn định"],
    ["Liu và cộng sự [6]", "Như trên", "Thêm phản hồi của người kiểm thử vào vòng học làm tăng hiệu năng"],
    ["LogOnline [7]", "Phát hiện bất thường từ log", "Học trực tuyến khi log thay đổi; bài toán có/không bất thường, không phân loại nguyên nhân"],
  ], [24, 30, 46]),
  CAP("Bảng 1. Tài liệu liên quan. Chưa thấy bài học liên tục cho phân loại nguyên nhân lỗi CI, hoặc dùng phản hồi trên PR / commit sửa làm nhãn mới."),

  H1("3. Thử nghiệm: mô hình có kém dần theo tháng không?"),
  P("Dữ liệu: 61.552 run có nhãn, tạo từ tháng 7 đến 25/10/2026 (tháng 7: 11.424; tháng 8: 20.189; tháng 9: 21.371; tháng 10: 8.568). Mô hình: TF-IDF + hồi quy logistic (chạy CPU, chỉ để trả lời có trôi hay không). Mỗi tháng test chỉ học từ các tháng trước nó."),
  IMG("hinh/hoc-lien-tuc.png"),
  CAP("Hình 1. TF-IDF: độ chính xác ở lá (%) theo tháng test, 4 cách chọn dữ liệu huấn luyện (số run học: tháng 7 11,4k; tháng liền trước 20–21k; mọi tháng đã qua 32k ở tháng 9, 53k ở tháng 10). Tháng 8 mọi cách đều chỉ có tháng 7. Log che: xoá dòng bằng chứng mà quy tắc dùng, mô phỏng run quy tắc không bắt được."),
  B("Học một lần: sau 3 tháng giảm 8,3 điểm (log đầy đủ), 9,1 điểm (log che)."),
  B("Cùng 11,4k run, dữ liệu tháng gần nhất hơn tháng 7: tháng 9 +2,9 điểm, tháng 10 +7,4 điểm (khoảng tin cậy 95%, lấy lại theo repo: [+1,3; +4,5] và [+3,2; +12,8])."),
  B("Không chỉ do repo mới: trên repo đã có trong tháng 7, học một lần vẫn giảm 90,5 → 88,3 → 82,0 (log che)."),
  B("Lá giảm mạnh nhất ở tháng 10 (F1, log che, học một lần → tháng liền trước cùng cỡ): dependency 0,63 → 0,86; itestfailure 0,70 → 0,86; license 0,21 → 0,67."),
  B("Một repo (NYRDS/remixed-dungeon) chiếm 267/975 run được sửa đúng nhờ dữ liệu mới; bỏ repo này kết luận không đổi (tháng 10, log che: 83,1 → 88,0)."),

  H1("4. Đề xuất vòng học cho bot"),
  table(["Bước", "Cách làm"], [
    ["Thu", "Mỗi run lỗi bot đã xử lý: lưu đoạn log, đặc trưng, dự đoán, độ không chắc chắn"],
    ["Nhãn", "Quy tắc (ngay); commit làm CI xanh lại; dev bấm Apply suggestion / chạy thử pass / sửa nhãn trên PR. Run mô hình không chắc → hàng đợi cho người gán"],
    ["Học", "Huấn luyện tiếp từ weight hiện tại trên dữ liệu mới + bộ đệm mẫu cũ lấy đều theo lá [1][3]"],
    ["Kiểm", "So mô hình mới với mô hình đang dùng trên tháng mới nhất (cả hai chưa học) và tập cố định có nhãn người; chỉ thay khi mô hình mới không kém hơn có ý nghĩa thống kê, ngược lại giữ bản cũ"],
  ], [14, 86]),
  CAP("Bảng 2. Vòng học đề xuất."),
  table(["Thông số", "Giá trị trong bài", "Cách bài chọn"], [
    ["Thời gian chờ nhãn", "15 / 30 / 60 / 90 ngày; đề xuất mặc định 15 ngày cho đánh giá [4]; 90 ngày cho huấn luyện (Cabral và cộng sự 2019, dẫn trong [4])", "Theo độ trễ nhãn thực tế của dự án (trung vị thời gian phát hiện lỗi ~90 ngày)"],
    ["Cỡ bộ đệm", "5–20% số mẫu mỗi lần cập nhật, giữ 5–15 lần gần nhất, lấy cân theo nhãn [1]; 1% dữ liệu huấn luyện [3]; 200 mẫu [2]", "[1] dò trên tập kiểm định (F1 trung vị 5 lần chạy); [2] lấy theo bài trước, không dò"],
    ["Chu kỳ cập nhật", "Mỗi 50–1.000 mẫu mới (theo số commit/job, không theo lịch) [1]; khi phát hiện trôi [5]", "[1] dò trên tập kiểm định"],
    ["Điều kiện thay mô hình", "Không bài nào đặt mức giảm cho phép; [1] giữ epoch tốt nhất trên cửa sổ kiểm định gần nhất rồi dùng luôn", "–"],
  ], [18, 50, 32]),
  CAP("Bảng 3. Thông số trong tài liệu."),
  P("**Độ trễ nhãn trên dữ liệu đề tài** (commit lỗi → commit làm CI xanh lại trên cùng nhánh/PR; commit lỗi trước 25/09, theo dõi đến 25/10): 64% trong 70.841 commit lỗi có commit sửa. Trong số đó: trung vị 8,9 giờ; 75% trong 3 ngày, 85% trong 7 ngày, 90% trong 14 ngày, 97% trong 30 ngày. Nhãn đến nhanh hơn nhiều so với dự đoán commit lỗi (~90 ngày)."),
  P("**Chọn thời gian chờ nhãn 7 ngày**, vì:"),
  B("Chờ càng lâu thì nhãn từ commit sửa càng đủ, nhưng mô hình cập nhật càng chậm; mục 3 cho thấy dữ liệu mới quan trọng."),
  B("7 ngày nhận được 85% số nhãn sẽ đến. Chờ 14 ngày chỉ thêm 5 điểm (90%) nhưng chậm gấp đôi; chờ 3 ngày mất 10 điểm (75%)."),
  B("Hết thời gian chờ mà chưa có commit sửa thì run giữ nhãn quy tắc, không bị gán nhãn khác. Khác dự đoán commit lỗi [4][5]: ở đó hết thời gian chờ thì commit bị coi là \"không lỗi\", nên chờ ngắn sinh nhãn sai; ở đây chờ ngắn chỉ làm thiếu nhãn, không làm sai nhãn."),
  B("Giá trị chọn từ phân bố trên, chưa kiểm bằng thử nghiệm; sẽ so 3 / 7 / 14 ngày khi bot có phản hồi thật."),
  P("**Điều kiện thay mô hình (chọn so với mô hình cũ):** đo độ chính xác ở lá của mô hình mới và mô hình đang dùng trên cùng hai tập: (a) phần giữ riêng của tháng mới nhất, (b) tập cố định có nhãn người. Tính khoảng tin cậy 95% của chênh lệch (lấy lại theo repo). Mô hình mới bị loại nếu kém hơn có ý nghĩa ở bất kỳ tập nào (cận trên khoảng tin cậy < 0), cả log đầy đủ lẫn log che. Không đặt mức giảm cho phép. Khác [1]: [1] luôn thay bằng mô hình mới."),
  P("Thử nghiệm ở mục 6: bộ đệm 10% mỗi tháng cũ (giá trị [1] dùng ở 6/8 dự án), cập nhật mỗi tháng; tập cố định tạm dùng 1.500 run tháng 7 không bao giờ được học (chưa có đủ nhãn người theo tháng)."),

  H1("5. Hạn chế"),
  B("Mục 3 dùng TF-IDF; ở mục 6 mỗi cách chỉ chạy một lần, hai lần chạy cùng cấu hình lệch đến 2,2 điểm."),
  B("Nhãn tháng test vẫn từ quy tắc; dữ liệu chỉ 3,5 tháng, tháng 10 thiếu."),
  B("Lỗi lặp lại qua vài lần chạy liên tiếp (cùng repo) có thể làm lợi thế của dữ liệu mới lớn hơn thực tế."),

  H1("6. Thử nghiệm với mô hình chính"),
  P("Thử nghiệm ở mục 3 lặp lại với mô hình chính (UniXcoder, cấu hình đang dùng trong bot), 4 cách cập nhật, Kaggle T4. Mỗi tháng test 4.000 run; 1.000 run của tháng mới nhất giữ riêng để chọn epoch; 1.500 run tháng 7 không bao giờ được học, dùng để đo quên."),
  IMG("hinh/mo-hinh-chinh-theo-thang.png"),
  CAP("Hình 2. Mô hình chính: độ chính xác ở lá (%) trên 4.000 run mỗi tháng, 4 cách cập nhật; vạch dọc là khoảng tin cậy 95% (lấy lại theo repo). Tháng 8 mọi cách đều chỉ có mô hình học tháng 7."),
  IMG("hinh/quen-va-thoi-gian.png"),
  CAP("Hình 3. Trái: 1.500 run tháng 7 không bao giờ được học, chấm sau mỗi lần cập nhật (giảm nghĩa là quên). Phải: thời gian mỗi lần cập nhật trên GPU T4, gồm cả chấm điểm."),
  B("Cập nhật hằng tháng tốt hơn rõ so với học một lần: tháng 10 cao hơn 6,9–9,0 điểm (log đầy đủ), khoảng tin cậy của chênh lệch không chứa 0 ở cả 3 cách. Macro-F1 ở lá tháng 10 tăng từ 0,63 lên 0,79–0,85: loại lỗi ít gặp được lợi nhiều nhất."),
  B("Bộ đệm so với chỉ học dữ liệu mới: tháng 9 +2,4 điểm [+1,2; +4,0]; tháng 10 +2,0 điểm [0,0; +4,7] (sát ranh giới có ý nghĩa)."),
  B("Bộ đệm so với huấn luyện lại từ đầu: ngang nhau (tháng 10, chênh lệch [−0,6; +0,8]), nhưng thời gian không tăng theo số tháng (92 so với 154 phút ở lần cập nhật thứ hai; huấn luyện lại tăng theo tổng dữ liệu). Khớp với kết luận của [1]."),
  B("Không thấy quên: 1.500 run tháng 7 không giảm sau các lần cập nhật mà còn tăng (95,0 → 96,9–97,7), kể cả khi chỉ học dữ liệu mới. Với 3 tháng dữ liệu, quên chưa phải vấn đề; bộ đệm có lợi chủ yếu ở tháng mới."),
  B("Học một lần cũng tụt ở mô hình chính: tháng 8 → 10 giảm 3,0 điểm (log đầy đủ), 3,2 điểm (log che); ít hơn TF-IDF (8,3 điểm, mục 3)."),
  B("Hai lần chạy cùng cấu hình lệch nhau: học một lần chạy trên Colab L4 được 89,1 ở tháng 10 (Kaggle 86,9); học tiếp chỉ dữ liệu mới được 94,5 ở tháng 9 (Kaggle 92,8). Chênh lệch dưới ~2 điểm giữa các cách chưa đủ để kết luận; lợi ích của cập nhật (≥ 4 điểm) có ở cả hai lần chạy."),
  B("Chọn cho bot: học tiếp + bộ đệm (như đề xuất ở mục 4)."),
  P("**Vì sao TF-IDF tụt nhiều hơn mô hình chính?**"),
  IMG("hinh/tfidf-va-mo-hinh-chinh.png", 600),
  CAP("Hình 4. Học một lần trên tháng 7, độ chính xác ở lá (%) trên cùng 4.000 run mỗi tháng, log đầy đủ. Nét đứt cam: TF-IDF đọc đúng phần log mà mô hình chính đọc (ngữ cảnh CI + khối quanh dòng lỗi). Hai đường xanh: hai lần chạy cùng cấu hình của mô hình chính."),
  B("Không do chọn phần log: đọc đúng đầu vào của mô hình chính, TF-IDF vẫn tụt như cũ."),
  B("Không do từ mới: tỉ lệ từ không có trong từ vựng tháng 7 gần như không đổi (32% tháng 7, 34% tháng 10)."),
  B("Do TF-IDF khớp từ cụ thể (tên dự án, job, test) với nhãn của tháng 7. Ví dụ NYRDS/remixed-dungeon: tháng 10 lỗi phụ thuộc 372 lần liên tiếp ở job \"Flavors build check\" (trước đó job này gần như không có lỗi có nhãn); TF-IDF đoán đúng 40% (nhầm sang test tích hợp), mô hình chính đúng 162/162 (cả hai lần chạy)."),
  B("Không chỉ do repo này: bỏ nó đi, TF-IDF vẫn tụt 6,7 điểm, mô hình chính 1,2 (Colab) / 4,0 (Kaggle) điểm (log che)."),
  B("Giải thích hợp lý (chưa tách riêng): mô hình chính được tiền huấn luyện trên code nên hiểu nghĩa thông báo lỗi, và có đặc trưng giai đoạn/công cụ bị lỗi, ít đổi theo tháng."),
  P("**Điều kiện thay mô hình** (đang chạy trên Kaggle): dự đoán 1.000 run giữ riêng của tháng 8 và tháng 9 bằng từng mô hình đã lưu, áp điều kiện ở mục 4 cho mỗi lần cập nhật, rồi đối chiếu quyết định với kết quả tháng sau."),

  H1("Tài liệu tham khảo"),
  REF("[1] D. Olewicki, S. Habchi, M. Nayrolles, M. Faramarzi, S. Chandar, B. Adams. On the Costs and Benefits of Adopting Lifelong Learning for Software Analytics – Empirical Study on Brown Build and Risk Prediction. ICSE-SEIP 2024. doi:10.1145/3639477.3639717"),
  REF("[2] M. Weyssow, X. Zhou, K. Kim, D. Lo, H. Sahraoui. On the Usage of Continual Learning for Out-of-Distribution Generalization in Pre-trained Language Models of Code. ESEC/FSE 2023. doi:10.1145/3611643.3616244"),
  REF("[3] S. Gao, H. Zhang, C. Gao, C. Wang. Keeping Pace with Ever-Increasing Data: Towards Continual Learning of Code Intelligence Models. ICSE 2023. arXiv:2302.03482"),
  REF("[4] L. Song, L. L. Minku. A Procedure to Continuously Evaluate Predictive Performance of Just-In-Time Software Defect Prediction Models During Software Development. IEEE Transactions on Software Engineering, 2022."),
  REF("[5] G. Cabral, L. L. Minku. Towards Reliable Online Just-in-Time Software Defect Prediction. IEEE Transactions on Software Engineering, 2022."),
  REF("[6] X. Liu, Y. Zhou, Y. Tang, J. Qian, Y. Zhou. Human-in-the-loop Online Just-in-Time Software Defect Prediction. arXiv:2308.13707, 2023."),
  REF("[7] X. Wang, J. Song, X. Zhang, J. Tang, W. Gao, Q. Lin. LogOnline: A Semi-Supervised Log-Based Anomaly Detector Aided with Online Learning Mechanism. ASE 2023. doi:10.1109/ASE56229.2023.00043"),
  REF("[8] J. Kirkpatrick và cộng sự. Overcoming Catastrophic Forgetting in Neural Networks. PNAS 114(13), 2017."),
];


const doc = new Document({
  creator: "project3",
  title: "Báo cáo tuần 11",
  styles: {
    default: { document: { run: { font: FONT, size: 22 } } },
    paragraphStyles: [
      { id: "Title", name: "Title", basedOn: "Normal", run: { font: FONT, size: 36, bold: true, color: "1F4E79" }, paragraph: { alignment: AlignmentType.CENTER, spacing: { after: 120 } } },
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 28, bold: true, color: "1F4E79" }, paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, outlineLevel: 0 } },
    ],
  },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1134, bottom: 1134, left: 1134, right: 1134 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: [PageNumber.CURRENT], size: 18 })] })] }) },
    children: body,
  }],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync(process.argv[2], b); console.log("ok", process.argv[2]); });
