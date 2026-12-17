"""Chấm bản cũ và bản mới (3 seed mỗi bản, theo dot3/chot.json) trên 300 log. Không dùng để chỉnh mô hình."""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.metrics import f1_score

sys.stdout.reconfigure(encoding="utf-8")
D, R = Path("data/robust/human_test"), Path("data/robust")
load = lambda p: {(r := json.loads(x))["id"]: r for x in p.open(encoding="utf-8")}
items, lab = load(D / "items.jsonl"), load(D / "labels.jsonl")
known = [i for i in items if lab[i]["label"] not in ("khac", "unclear")]
evi = [i for i in items if lab[i]["label"] != "unclear"]
SRC = ("github", "gitlab", "travis", "jenkins", "azure")
y = [lab[i]["label"] for i in known]
rng = np.random.default_rng(0)
ci = lambda x: np.quantile(x[rng.integers(0, len(x), (4000, len(x)))].mean(1), [.025, .975])
SO = json.loads((R / (sys.argv[1] if len(sys.argv) > 1 else "dot3/chot.json")).read_text(encoding="utf-8"))["so"]
V0, V1 = SO                     # mốc, bản cần so
A = {}
for v, ps in SO.items():
    M = {k: [] for k in ("loại lỗi", "kể cả nhãn phụ", "dòng top1", "dòng top3", "dòng top10", "cả hai")}
    f1, conf, q_all = [], [], []
    for p in ps:
        P = json.loads((R / p / "pred.json").read_text(encoding="utf-8"))
        T = P["test"]
        q = {i: P["leaves"][int(np.argmax(T[i]["p"]))] for i in items}
        hit = lambda i, n: bool(set(lab[i]["evidence"]) & set(T[i]["lines"][:n]))
        M["loại lỗi"].append([q[i] == lab[i]["label"] for i in known])
        M["kể cả nhãn phụ"].append([q[i] in (lab[i]["label"], lab[i].get("alt")) for i in known])
        M["cả hai"].append([q[i] == lab[i]["label"] and hit(i, 3) for i in known])
        for n in (1, 3, 10):
            M[f"dòng top{n}"].append([hit(i, n) for i in evi])
        f1.append(f1_score(y, [q[i] for i in known], average="macro", zero_division=0, labels=sorted(set(y))))
        conf.append([max(T[i]["p"]) for i in known])
        q_all.append([q[i] for i in known])
    A[v] = {k: np.array(x, float) for k, x in M.items()} | {"f1": f1, "conf": np.array(conf), "q": q_all}
    print(f"== {v}: macro-F1 {np.mean(f1):.3f} ({', '.join(f'{x:.3f}' for x in f1)}), tự tin trung bình {np.mean(conf):.2f}")
    for k in M:
        x = A[v][k]
        lo, hi = ci(x.mean(0))
        g = known if x.shape[1] == len(known) else evi
        print(f"  {k:15s} {x.mean():.3f} [{lo:.3f}; {hi:.3f}] seed {', '.join(f'{s:.3f}' for s in x.mean(1))} | " +
              " ".join(f"{s} {x[:, [items[i]['source'] == s for i in g]].mean():.2f}" for s in SRC))
    o = [np.array(a)[np.argsort(-c)] for a, c in zip(A[v]["loại lỗi"], A[v]["conf"])]
    print("  đúng khi chỉ trả lời phần tự tin nhất 25/50/75%:", "/".join(f"{np.mean([x[:int(len(x) * f)].mean() for x in o]):.2f}" for f in (.25, .5, .75)))
print(f"== {V1} - {V0} (theo cặp)")
for k in M:
    d = A[V1][k].mean(0) - A[V0][k].mean(0)
    lo, hi = ci(d)
    print(f"  {k:15s} {d.mean():+.3f} [{lo:+.3f}; {hi:+.3f}]")
print(f"== theo nhãn: số log, đúng TB {V0} -> {V1}")
for l, n in Counter(y).most_common():
    m = [t == l for t in y]
    print(f"  {l:13s} {n:3d}  {A[V0]['loại lỗi'][:, m].mean():.2f} -> {A[V1]['loại lỗi'][:, m].mean():.2f}")
c = Counter((t, b) for q in A[V1]["q"] for t, b in zip(y, q) if t != b)
print("nhầm nhiều (bản so, TB mỗi seed):", [(a, b, round(n / 3, 1)) for (a, b), n in c.most_common(14)])
