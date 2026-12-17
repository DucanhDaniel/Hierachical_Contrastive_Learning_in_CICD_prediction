"""Áp dụng các sửa nhãn sau lần rà 16/12 (người dùng đã duyệt). Chạy một lần.

Giữ bản gốc ở labels_goc.jsonl; thêm dòng mới vào labels.jsonl; danh sách thay đổi ở sua_nhan.json.
"""
import json
import shutil
from datetime import datetime
from pathlib import Path

D = Path("data/robust/human_test")
# số thứ tự: (nhãn cũ, nhãn mới, lý do)
FIX = {
    37: ("compile", "dependency", "lỗi trong mã thư viện, không khớp bản Rust"),
    95: ("compile", "dependency", "thư viện cần hàm không có trong bản Qt đang cài"),
    124: ("buildconfig", "dependency", "plugin sbt biên dịch bằng Scala mới hơn"),
    156: ("khac", "dependency", "dependency_file_not_resolvable, như #238"),
    148: ("network", "infra", "401, như #213 #235"),
    225: ("network", "infra", "tên miền bị danh sách cho phép chặn, như #285"),
    255: ("quality", "testfailure", "test hỏng vì rò rỉ bộ nhớ"),
    1: ("crash", "infra", "bản cài Bazel trên máy Jenkins bị hỏng"),
    292: ("khac", "quality", "kiểm tra phiên bản khớp nhau, như #195"),
    8: ("license", "buildconfig", "cấu hình đóng gói trỏ tới file không có"),
    145: ("dependency", "quality", "quy ước: quét lỗ hổng thư viện là quality"),
    26: ("compile", "dependency", "quy ước: mã không biên dịch được vì thư viện đổi phiên bản"),
}
ADD = {199: 13790, 21: 4877}  # thêm dòng bằng chứng

items = [json.loads(x) for x in (D / "items.jsonl").open(encoding="utf-8")]
cur = {}
for x in (D / "labels.jsonl").open(encoding="utf-8"):
    r = json.loads(x)
    cur[r["id"]] = r
goc = D / "labels_goc.jsonl"
assert not goc.exists(), "đã chạy rồi"
new, log = [], []
for n in sorted(FIX.keys() | ADD.keys()):
    r = dict(cur[items[n - 1]["id"]])
    c = {"so": n, "id": r["id"]}
    if n in FIX:
        a, b, why = FIX[n]
        assert r["label"] == a, (n, r["label"])
        r["label"], r["alt"] = b, a
        c |= {"cu": a, "moi": b, "ly_do": why}
    if n in ADD:
        assert isinstance(r["evidence"][0], int), r["evidence"]
        r["evidence"] = sorted({*r["evidence"], ADD[n]})
        c["them_dong"] = ADD[n]
    r["at"], r["by"] = datetime.now().isoformat(timespec="seconds"), "ra_soat"
    new.append(r)
    log.append(c)
shutil.copy2(D / "labels.jsonl", goc)
with (D / "labels.jsonl").open("a", encoding="utf-8", newline="\n") as f:
    f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in new)
(D / "sua_nhan.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(new), "dòng thêm")
