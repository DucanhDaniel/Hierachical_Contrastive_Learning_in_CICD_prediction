"""Chấm dự đoán trên 300 log kiểm tra (nhãn đã chốt). Không dùng kết quả để chỉnh mô hình."""
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.metrics import f1_score

sys.path.insert(0, str(Path(__file__).parent))
import logtext as L

D = Path("data/robust/human_test")
load = lambda p: {(r := json.loads(x))["id"]: r for x in p.open(encoding="utf-8")}
items, lab, goc = load(D / "items.jsonl"), load(D / "labels.jsonl"), load(D / "labels_goc.jsonl")
pred = json.loads(Path("data/robust/step1/test_preds.json").read_text(encoding="utf-8"))
ids = list(items)
rng = np.random.default_rng(0)


def ci(x):
    x = np.asarray(x, float)
    b = x[rng.integers(0, len(x), (4000, len(x)))].mean(1)
    return f"{x.mean():.3f} [{np.quantile(b, .025):.3f}; {np.quantile(b, .975):.3f}]"


known = [i for i in ids if lab[i]["label"] not in ("khac", "unclear")]
print(f"{len(ids)} log, {len(known)} log có nhãn mà mô hình biết")
for v in ("toàn log", "đuôi log", "từ khoá", "tầng 1"):
    y, p = [lab[i]["label"] for i in known], [pred[i][v]["leaf"] for i in known]
    ok = [a == b for a, b in zip(y, p)]
    alt = [b in (lab[i]["label"], lab[i].get("alt")) for i, b in zip(known, p)]
    old = [pred[i][v]["leaf"] == goc[i]["label"] for i in known]
    allok = np.mean([pred[i][v]["leaf"] == lab[i]["label"] for i in ids])
    conf = np.array([pred[i][v]["p"] for i in known])
    top = np.argsort(-conf)[: len(known) // 4]
    print(f"{v:9s} đúng {ci(ok)} | cả 300 {allok:.3f} | nhãn gốc {np.mean(old):.3f} | tính nhãn phụ {np.mean(alt):.3f} | "
          f"macro-F1 {f1_score(y, p, average='macro', zero_division=0, labels=sorted(set(y))):.3f} | 25% tự tin nhất {np.mean(np.array(ok)[top]):.3f}")
    if v == "tầng 1":
        for s in ("github", "gitlab", "travis", "jenkins", "azure"):
            m = [o for i, o in zip(known, ok) if items[i]["source"] == s]
            print(f"   {s}: {np.mean(m):.2f} ({len(m)})")
maj = max(set(y), key=y.count)
print("luôn đoán", maj, round(y.count(maj) / len(y), 3))

hit = {k: [] for k in ("tầng 1 top1", "tầng 1 top3", "tầng 1 top10", "từ khoá cuối top1", "từ khoá cuối top3", "từ khoá đầu top1")}
src = []
for i in ids:
    if lab[i]["label"] == "unclear":
        continue
    t = L.clean(L.read(Path(items[i]["path"].replace("\\", "/"))))
    ls = t if isinstance(t, list) else t.split("\n")
    ev, r = set(lab[i]["evidence"]), pred[i]["dòng"]
    kw = [n + 1 for n, x in enumerate(ls) if L.ERR.search(x)] or [len(ls)]
    for k, c in zip(hit, (r[:1], r[:3], r, kw[-1:], kw[-3:], kw[:1])):
        hit[k].append(bool(ev & set(c)))
    src.append(items[i]["source"])
print("Dòng bằng chứng trùng đúng dòng đã gán,", len(src), "log")
for k, h in hit.items():
    print(f"  {k:18s} {ci(h)}  " + " ".join(f"{s} {np.mean([a for a, b in zip(h, src) if b == s]):.2f}" for s in ("github", "gitlab", "travis", "jenkins", "azure")))
