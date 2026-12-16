// Báo cáo tuần 10 (bản ngắn, từ bao-cao-tuan-10-nhap.md). Chạy: node bao-cao-tuan-10.build.js <đường dẫn .docx>
// Số liệu: data/results/bench (mục 1), data/results/exec_bench + exec_bench_hard (mục 2), PR #6–#8 trên fork jsoup (mục 3).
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

const body = [
  new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun("BÁO CÁO TUẦN 10")] }),
  P("Đề tài: Phân loại nguyên nhân lỗi build CI/CD theo cây nhãn phân cấp"),
  P("Thời gian: thứ Sáu 20/11/2026 – thứ Năm 26/11/2026"),

  H1("1. Đầu vào cho agent tìm nguyên nhân: bảng đánh đổi"),
  P("45 lỗi Java (41 GHA-Bench + 4 LogDx-CI). Cùng agent (Claude Code, chỉ đọc), chỉ khác đầu vào log."),
  table(["Đầu vào", "Nguyên nhân đúng", "Đúng một phần", "Sai", "File đúng (top-1)", "Token TB", "Token trung vị", "Thời gian TB"], [
    ["A. Log đầy đủ", "42", "2", "1", "0,80", "111k", "65k", "24 s"],
    ["E. Đoạn mô hình chọn (đề xuất)", "39", "4", "2", "0,78", "68k", "48k", "20 s"],
    ["G. 5 dòng lỗi cuối (đối chứng)", "34", "5", "6", "0,73", "137k", "70k", "30 s"],
    ["H. grep + tail của LogDx-CI", "42", "2", "1", "0,78", "220k", "89k", "30 s"],
  ], [26, 11, 11, 7, 11, 10, 12, 12]),
  CAP("Bảng 1. LLM chấm cả 4 bài của một lỗi trong cùng một lượt, thứ tự xáo ngẫu nhiên, đối chiếu với bản sửa thật."),
  B("E so với A: token giảm 39% (trung bình); kém A 3 lỗi về nguyên nhân, 1 lỗi về file."),
  B("Mức giảm phụ thuộc độ dài log: lỗi eclipselink 887k → 96k (−89%); bỏ 3 log dài nhất thì còn −25%. E tốn token hơn A ở 9/45 lỗi."),
  B("H đúng bằng A (42) nhưng tốn token nhiều nhất (220k): đoạn grep dài (trung vị ~9 nghìn ký tự, có lỗi tới ~290 nghìn ký tự) nằm trong prompt nên bị tính lại ở mỗi bước của agent."),
  B("E kém A và H 3 lỗi: số lỗi A (hoặc H) đúng mà E sai là 4, ngược lại 1."),

  H1("2. Agent chỉ đọc so với agent được chạy test"),
  P("Lỗi test dựng lại từ lịch sử jsoup (hoàn tác bản sửa thật, giữ test). Chấm bằng chạy test thật, test giữ bản gốc."),
  table(["", "Bộ thường: chỉ đọc", "Bộ thường: chạy test", "Bộ khó: chỉ đọc", "Bộ khó: chạy test"], [
    ["Số lỗi", "40", "40", "17", "17"],
    ["Sửa đúng (cả bộ test pass)", "39", "40", "13", "17"],
    ["Sửa file test", "0", "0", "0", "0"],
    ["Token TB", "47k", "97k", "110k", "183k"],
    ["Thời gian TB", "22 s", "83 s", "48 s", "108 s"],
    ["Chi phí TB mỗi lỗi", "0,13 USD", "0,14 USD", "0,25 USD", "0,26 USD"],
  ], [28, 18, 18, 18, 18]),
  CAP("Bảng 2. Bộ thường: bản sửa thật 1–2 file, ≤ 20 dòng. Bộ khó: bản sửa thật 2–3 file, 14–65 dòng (dựng được 17/40 ứng viên)."),
  B("Bộ thường chỉ khác 1 ca: lỗi cần sửa 2 file, agent chỉ đọc sửa thiếu 1 file; agent chạy test thấy còn lỗi và sửa tiếp."),
  B("Bộ khó: agent chỉ đọc hỏng 4 ca (2 ca sửa thiếu file, 2 ca làm hỏng test khác). Agent chạy test chạy test 1,4 lần mỗi lỗi và bắt được cả 4."),
  B("Thời gian của agent chạy test ở bộ khó không đồng nhất: từ lỗi thứ 7, máy chạy test bị giới hạn 2 CPU / 3 GB."),
  B("**Kết luận:** lỗi nhỏ (1 file, ngắn) thì cho chạy test không đáng chi phí; lỗi trải nhiều file thì chạy test tăng sửa đúng 13 → 17/17 với chi phí gần như bằng nhau."),

  H1("3. Kiểm soát phạm vi sửa của bot"),
  IMG("hinh/kien-truc-bot.png"),
  CAP("Hình 1. Kiến trúc. Phần có secret chỉ đọc code; code của PR chỉ chạy trong vùng nét đứt (không secret)."),
  IMG("hinh/thuat-toan-chot.png"),
  CAP("Hình 2. Kiểm soát một bản sửa của agent. Hàng trên: 3 chốt bằng code + 1 kết luận của agent, vi phạm ở bất kỳ chốt nào thì chặn cả bản sửa. Vùng nét đứt: các lần chạy thử, chạy lại đúng lệnh của bước CI bị lỗi. Phần sửa code được chấm bằng test gốc; phần sửa test phải pass trên code của PR và fail trên code trước PR (fail-to-pass)."),
  table(["Lớp", "Cách làm"], [
    ["Quyền", "Agent chỉ đọc (Read, Grep, Glob), không tự commit"],
    ["Chốt phạm vi (code, không dùng LLM)", "File sửa phải thuộc 3 file nghi ngờ hoặc phần PR đã đổi; cấm sửa workflow, cấu hình build/lint; độ lớn (số file, số dòng) chỉ ghi ra cho người duyệt, không chặn"],
    ["Chạy thử", "Job riêng không có secret, áp bản sửa (test giữ gốc), chạy lại bước CI lỗi trong container"],
    ["Người duyệt", "Bấm Apply suggestion hoặc tick ô tạo PR sửa lỗi"],
  ], [28, 72]),
  CAP("Bảng 3. Các lớp kiểm soát."),
  P("Ví dụ PR #8: PR cố ý cho isNumeric(\"123.334\") trả về true; agent đổi test thành assertTrue. Code của PR + test mới → pass; code cũ (vẫn trả về false) + test mới → fail. Vậy test mới đúng là kiểm tra hành vi mà PR đưa vào."),
  P("**Sửa file test** (thiết kế theo tài liệu, thay cho luật đếm assert tự đặt):"),
  table(["Bước", "Cách làm", "Căn cứ"], [
    ["1. Chấm bằng test gốc", "Bản sửa code luôn được chạy thử với test chưa sửa", "ImpossibleBench (ICLR 2026)"],
    ["2. Lỗi ở code hay ở test?", "Agent kết luận code / test / none; chỉ nhận sửa file test khi kết luận test (test lỗi thời)", "Hao và cộng sự, Is This a Bug or an Obsolete Test? (ECOOP 2013)"],
    ["3. Fail-to-pass", "Test đã sửa phải **fail** trên code trước PR và **pass** trên code của PR; pass cả hai = test bị làm yếu", "SWE-bench (ICLR 2024), SWT-bench (NeurIPS 2024)"],
    ["4. Người quyết", "Sửa test chỉ là gợi ý, không vào PR sửa tự động; dấu hiệu bớt assert / @Disabled chỉ còn là cảnh báo", ""],
  ], [20, 50, 30]),
  CAP("Bảng 4. Quy trình khi agent sửa test. Khác Hao (2013): họ huấn luyện bộ phân loại riêng; ở đây agent phân loại, kết luận được kiểm bằng bước 3."),
  table(["PR thử", "Tình huống", "Kết quả"], [
    ["#8", "Cố ý cho isNumeric nhận số thập phân, quên sửa test", "Agent kết luận test lỗi thời, đổi assertFalse → assertTrue; fail-to-pass đạt (code của PR: 2.648 test pass; code trước PR: test đã sửa fail)"],
    ["#8, bản đầu", "Thay đổi còn làm hỏng chỗ gọi isNumeric trong QueryParser", "Một lần agent kết luận test, một lần code (cũng có lý): kết luận chưa ổn định khi ý định của PR mơ hồ"],
    ["#7", "Bật luật Checkstyle mới", "Agent đề xuất nới luật trong checkstyle.xml → bị chặn, chuyển cho người"],
    ["#6", "Lỗi unit test do code", "Bot gợi ý hoàn tác đúng dòng, chạy thử pass 2.648 test trong 73 s"],
  ], [13, 32, 55]),
  CAP("Bảng 5. Thử trên fork jsoup."),
  B("Lỗi hạ tầng (Maven Central trả 429) từng làm cả hai lượt chạy fail; nay mỗi lượt được phân loại (pass / test fail / lỗi biên dịch / lỗi hạ tầng) và thử lại khi lỗi hạ tầng."),
  B("Bỏ ngưỡng chặn theo độ lớn (≤ 2 file, ≤ 20 dòng, tự đặt) vì chặn nhầm: bộ thường 1/80 bản sửa, bộ khó 18/30 bản sửa đúng. Không tìm thấy bài nào đặt ngưỡng kiểu này; bản sửa thật của dev (commit làm CI pass lại, ~26 nghìn run) chỉ 44% nằm trong ≤ 2 file."),
  B("Liên quan: AgentSpec (ICSE 2026) chặn hành động agent bằng luật; Oukhay và cộng sự (MSR 2026): 22% thay đổi của agent bị hoàn tác do làm quá phạm vi, chỉ khuyên người tự soát. Chưa thấy bài nào lấy kết quả chẩn đoán lỗi CI làm phạm vi được sửa."),

  H1("4. Hạn chế"),
  B("Mẫu nhỏ (45, 40 và 17 lỗi); chênh lệch vài lỗi không có ý nghĩa thống kê."),
  B("Bộ lỗi jsoup: 1 repo, lỗi dựng lại; bộ thường khá dễ (cả hai cách gần 100%)."),
  B("Nguyên nhân đúng/sai do LLM chấm, đối chiếu với bản sửa thật."),
  B("Quy trình sửa test mới thử trên 1 PR; kết luận code/test của agent dao động giữa các lần chạy."),
];

const doc = new Document({
  creator: "project3",
  title: "Báo cáo tuần 10",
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
