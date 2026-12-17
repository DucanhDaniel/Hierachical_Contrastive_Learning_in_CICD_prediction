"""Chấm các bản đã chọn (data/robust/dot1/chon.json) trên 300 log, so cặp với mốc cũ. Không dùng để chỉnh mô hình."""
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.metrics import f1_score

sys.path.insert(0, str(Path(__file__).parent))
import logtext as L

D, O = Path("data/robust/human_test"), Path("data/robust/dot1")
load = lambda p: {(r := json.loads(x))["id"]: r for x in p.open(encoding="utf-8")}
items, lab = load(D / "items.jsonl"), load(D / "labels.jsonl")
moc = json.loads(Path("data/robust/step1/test_preds.json").read_text(encoding="utf-8"))
with gzip.open("data/robust/stage2/test.jsonl.gz", "rt", encoding="utf-8") as f:
    ex = {r["id"]: r for r in map(json.loads, f)}
ids = list(items)
known = [i for i in ids if lab[i]["label"] not in ("khac", "unclear")]
evi = [i for i in ids if lab[i]["label"] != "unclear"]
SRC = ("github", "gitlab", "travis", "jenkins", "azure")
rng = np.random.default_rng(0)
boot = lambda x: np.quantile(np.asarray(x, float)[rng.integers(0, len(x), (4000, len(x)))].mean(1), [.025, .975])


def show(x, name, group):
    lo, hi = boot(x)
    print(f"  {name:22s} {np.mean(x):.3f} [{lo:.3f}; {hi:.3f}]  " + " ".join(f"{s} {np.mean([a for a, i in zip(x, group) if items[i]['source'] == s]):.2f}" for s in SRC))


P = {v: json.loads((O / v / "pred.json").read_text()) for v in json.loads((O / "chon.json").read_text(encoding="utf-8"))["chon"]}
leaf = {v: {i: moc[i][v]["leaf"] for i in ids} for v in ("toàn log", "đuôi log", "từ khoá", "tầng 1")}
conf, line = {}, {}
for v, p in P.items():
    leaf[v] = {i: p["leaves"][int(np.argmax(p["test"][i]["p"]))] for i in ids}
    conf[v] = {i: max(p["test"][i]["p"]) for i in ids}
    line[v] = {i: p["test"][i]["lines"] for i in ids}
line["tầng 1 mới"] = {i: [ex[i]["no"][k] for k in np.argsort(-np.array(ex[i]["s1"]))[:10]] for i in ids}
line["từ khoá cuối"] = {}
for i in evi:
    t = L.clean(L.read(Path(items[i]["path"].replace("\\", "/"))))
    ls = t if isinstance(t, list) else t.split("\n")
    line["từ khoá cuối"][i] = ([n + 1 for n, x in enumerate(ls) if L.ERR.search(x)] or [len(ls)])[::-1][:10]
ok = {v: [leaf[v][i] == lab[i]["label"] for i in known] for v in leaf}
y = [lab[i]["label"] for i in known]
print(f"LOẠI LỖI, {len(known)} log")
for v in leaf:
    show(ok[v], v, known)
    q = [leaf[v][i] for i in known]
    s = f"     macro-F1 {f1_score(y, q, average='macro', zero_division=0, labels=sorted(set(y))):.3f}, tính cả nhãn phụ {np.mean([b in (lab[i]['label'], lab[i].get('alt')) for i, b in zip(known, q)]):.3f}"
    if v in conf:
        o = np.argsort([-conf[v][i] for i in known])
        s += ", theo tự tin 25/50/75% đầu " + "/".join(f"{np.mean(np.array(ok[v])[o[:int(len(o) * f)]]):.2f}" for f in (.25, .5, .75))
        s += f", tự tin trung bình {np.mean([conf[v][i] for i in known]):.2f}"
    print(s)
H = {}
print(f"DÒNG BẰNG CHỨNG, {len(evi)} log; nằm trong đoạn trích {np.mean([bool(set(lab[i]['evidence']) & set(ex[i]['no'])) for i in evi]):.3f}")
for v in line:
    for n in (1, 3, 10):
        H[v, n] = [bool(set(lab[i]["evidence"]) & set(line[v][i][:n])) for i in evi]
        show(H[v, n], f"{v} top{n}", evi)
print("CẢ HAI ĐÚNG (loại lỗi + dòng trong top3)")
pos = {i: k for k, i in enumerate(evi)}
for v in P:
    show([o and H[v, 3][pos[i]] for o, i in zip(ok[v], known)], v, known)
print("SO CẶP, chênh lệch [khoảng 95%]")
for a, b, A, B in [(v, "từ khoá", ok[v], ok["từ khoá"]) for v in P] + [(f"{v} top{n}", f"{b} top{n}", H[v, n], H[b, n]) for v in P for n in (1, 3) for b in ("tầng 1 mới", "từ khoá cuối")]:
    d = np.array(A, float) - np.array(B, float)
    print(f"  {a} - {b}: {d.mean():+.3f} [{boot(d)[0]:+.3f}; {boot(d)[1]:+.3f}]")
for v in P:
    print(v, "theo nhãn:", " ".join(f"{l} {sum(o for o, t in zip(ok[v], y) if t == l)}/{n}" for l, n in Counter(y).most_common()))
    print("   đoán:", dict(Counter(leaf[v][i] for i in known).most_common()))
    print("   nhầm nhiều:", Counter((t, leaf[v][i]) for t, i in zip(y, known) if t != leaf[v][i]).most_common(10))
