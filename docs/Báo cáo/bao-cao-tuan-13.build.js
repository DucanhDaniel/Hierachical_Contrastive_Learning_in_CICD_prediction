// Báo cáo tuần 13: đọc thẳng bao-cao-tuan-13-nhap.md, cùng định dạng tuần 12, thêm hình.
// Chạy: node bao-cao-tuan-13.build.js "Báo cáo tuần 13.docx"
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType,
  HeadingLevel, AlignmentType, LevelFormat, BorderStyle, PageNumber, Footer, TableLayoutType, ImageRun,
} = require("docx");

const W = 9638; // A4, lề 2 cm
const FONT = "Arial";

function runs(text, opts = {}) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/).filter(Boolean).map((s) => {
    if (s.startsWith("**")) return new TextRun({ text: s.slice(2, -2), bold: true, ...opts });
    if (s.startsWith("`")) return new TextRun({ text: s.slice(1, -1), font: "Consolas", ...opts, size: (opts.size || 22) - 2 });
    if (s.startsWith("*") && s.length > 2) return new TextRun({ text: s.slice(1, -1), italics: true, ...opts });
    return new TextRun({ text: s, ...opts });
  });
}
const P = (t) => new Paragraph({ children: runs(t), spacing: { after: 120 } });
const H1 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_1, keepNext: true, children: [new TextRun(t)] });
const H2 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_2, keepNext: true, children: [new TextRun(t)] });
const B = (t) => new Paragraph({ children: runs(t), numbering: { reference: "bul", level: 0 }, spacing: { after: 60 } });
const N = (t, inst) => new Paragraph({ children: runs(t), numbering: { reference: "num", level: 0, instance: inst }, spacing: { after: 60 } });
// hình PNG: rộng tối đa 15 cm, cao tối đa 10 cm
const IMG = (file, cap) => {
  const data = fs.readFileSync(path.join(__dirname, file));
  const w = data.readUInt32BE(16), h = data.readUInt32BE(20), k = Math.min(567 / w, 378 / h);
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 80, after: 60 }, children: [
      new ImageRun({ type: "png", data, transformation: { width: Math.round(w * k), height: Math.round(h * k) }, altText: { title: cap, description: cap, name: path.basename(file) } })] }),
    new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 160 }, children: [new TextRun({ text: cap, italics: true, size: 20 })] }),
  ];
};
const SP = () => new Paragraph({ children: [], spacing: { after: 60 } });

const border = { style: BorderStyle.SINGLE, size: 4, color: "BFBFBF" };
const borders = { top: border, bottom: border, left: border, right: border };
function table(head, rows) {
  const n = head.length;
  const plain = (s) => s.replace(/\*\*|`|\*/g, "");
  const widths = head.map((h, i) => {
    const lens = [h, ...rows.map((r) => r[i] || "")].map((s) => plain(s).length);
    return Math.min(Math.max(...lens), 55) + 4;
  });
  const sum = widths.reduce((a, b) => a + b, 0);
  const ws = widths.map((w) => Math.round((w / sum) * W));
  ws[n - 1] += W - ws.reduce((a, b) => a + b, 0);
  const size = n >= 8 ? 16 : 18;
  const cell = (t, i, isHead) => new TableCell({
    width: { size: ws[i], type: WidthType.DXA }, borders,
    shading: isHead ? { type: ShadingType.CLEAR, fill: "1F4E79", color: "auto" } : undefined,
    margins: { top: 50, bottom: 50, left: 90, right: 90 },
    children: [new Paragraph({
      alignment: i > 0 && !isHead && /^[−+\-]?[\d.,%/ ksUSD]+$/.test(plain(t)) ? AlignmentType.RIGHT : AlignmentType.LEFT,
      children: runs(t, isHead ? { size, color: "FFFFFF", bold: true } : { size }),
    })],
  });
  return new Table({
    width: { size: W, type: WidthType.DXA }, columnWidths: ws, layout: TableLayoutType.FIXED,
    rows: [new TableRow({ tableHeader: true, children: head.map((h, i) => cell(h, i, true)) }),
      ...rows.map((r) => new TableRow({ children: head.map((_, i) => cell(r[i] || "", i, false)) }))],
  });
}

const splitRow = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

const md = fs.readFileSync(path.join(__dirname, "bao-cao-tuan-13-nhap.md"), "utf8").split(/\r?\n/);
const body = [
  new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun("BÁO CÁO TUẦN 13")] }),
  P("Đề tài: Phân loại nguyên nhân lỗi build CI/CD theo cây nhãn phân cấp"),
  P("Thời gian: thứ Sáu 11/12/2026 – thứ Năm 17/12/2026"),
  P("Nội dung: quy trình tích hợp bot vào repo mới"),
];
let numInst = 0, inNum = false;
for (let i = 0; i < md.length; i++) {
  const l = md[i];
  if (/^# /.test(l) || !l.trim()) { if (!l.trim()) inNum = false; continue; }
  if (/^### /.test(l)) { body.push(H2(l.slice(4).trim())); continue; }
  if (/^## /.test(l)) { body.push(H1(l.slice(3).trim())); continue; }
  if (/^\|/.test(l)) {
    const head = splitRow(l); i += 2; // bỏ dòng |---|
    const rows = [];
    while (i < md.length && /^\|/.test(md[i])) rows.push(splitRow(md[i++]));
    i--;
    body.push(table(head, rows), SP());
    continue;
  }
  const im = l.match(/^!\[(.*)\]\((.*)\)$/);
  if (im) { body.push(...IMG(im[2], im[1])); continue; }
  if (/^- /.test(l)) { body.push(B(l.slice(2))); continue; }
  const m = l.match(/^\d+\.\s+(.*)/);
  if (m) { if (!inNum) { numInst++; inNum = true; } body.push(N(m[1], numInst)); continue; }
  body.push(P(l.trim()));
}

const doc = new Document({
  creator: "project3",
  title: "Báo cáo tuần 13",
  styles: {
    default: { document: { run: { font: FONT, size: 22 } } },
    paragraphStyles: [
      { id: "Title", name: "Title", basedOn: "Normal", run: { font: FONT, size: 36, bold: true, color: "1F4E79" }, paragraph: { alignment: AlignmentType.CENTER, spacing: { after: 120 } } },
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 28, bold: true, color: "1F4E79" }, paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true, run: { font: FONT, size: 24, bold: true, color: "2E74B5" }, paragraph: { spacing: { before: 200, after: 100 }, keepNext: true, outlineLevel: 1 } },
    ],
  },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
    { reference: "num", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1134, bottom: 1134, left: 1134, right: 1134 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: [PageNumber.CURRENT], size: 18 })] })] }) },
    children: body,
  }],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync(process.argv[2], b); console.log("ok", process.argv[2]); });
