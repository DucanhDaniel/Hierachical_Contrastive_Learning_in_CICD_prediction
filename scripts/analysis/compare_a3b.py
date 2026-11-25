"""Ablation A3b (18/11/2026): mô hình phẳng hoàn toàn (--flat --variants ce: chỉ đầu lá, không đầu tầng 1–2, không HCL)
so ghép cặp với mô hình chính C (soft, 3 đầu, giải mã theo cây), cùng seed 0, cùng đầu vào, fold 0, 3, 4.

Tầng 1–2 của mô hình phẳng suy từ lá dự đoán; xác suất tầng 1 = tổng xác suất các lá thuộc nhóm.
"Giao đúng nhóm người" = nhóm bot dùng để chọn người (bot.assignee): Dự án / cấu hình CI / chạy lại.
Khoảng tin cậy 95%: lấy mẫu lại repo có hoàn lại (1000 lần), cùng mẫu cho cả hai mô hình.

    python scripts/analysis/compare_a3b.py   # -> data/results/a3b/{compare,per_leaf,uncertain}.csv
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from ablation_summary import macro_f1  # noqa: E402

DATA = Path("data/kaggle_log_ds")
REF = {0: "data/results/c/k1/C_s0_fold0.preds.parquet", 3: "data/results/c/k2/C_s0_fold3.preds.parquet",
       4: "data/results/c/k2/C_s0_fold4.preds.parquet"}
NEW = {0: "data/results/a3b/k1/A3B_s0_fold0.preds.parquet", 3: "data/results/a3b/k1/A3B_s0_fold3.preds.parquet",
       4: "data/results/a3b/k2/A3B_s0_fold4.preds.parquet"}
OUT = Path("data/results/a3b")
NAMES = ("có cây (C)", "phẳng (A3b)")


def main(n_boot: int = 1000) -> None:
    tree = json.load(open(DATA / "label_tree.json", encoding="utf-8"))
    l1, l2, l3 = tree["l1"], tree["l2"], tree["l3"]
    m3 = {x: i for i, x in enumerate(l3)}
    to2 = np.array([l2.index(tree["parent"][x]) for x in l3])
    to1 = np.array([l1.index(tree["group"][x]) for x in l2])
    route2 = np.array([0 if tree["group"][c] == "du_an" else (1 if c == "cau_hinh_ci" else 2) for c in l2])
    g = np.array([l1.index(tree["group"][c]) for c in l2])
    runs = pd.read_parquet(DATA / "runs.parquet", columns=["run_id", "repository", "leaf"]).set_index("run_id")

    rows, leaf_rows, unc = [], [], []
    for t in ("full", "masked"):
        Y, PR, Q1, CONF, REP = [], {n: [] for n in NAMES}, {n: [] for n in NAMES}, {n: [] for n in NAMES}, []
        for k in REF:
            P = {n: pd.read_parquet(f, columns=["test", "run_id", "pred", "logp"]) for n, f in zip(NAMES, (REF[k], NEW[k]))}
            P = {n: p[p.test == t].drop_duplicates("run_id").set_index("run_id") for n, p in P.items()}
            ids = np.intersect1d(*(p.index.values for p in P.values()))
            ids = ids[np.isin(runs.loc[ids, "leaf"].values, l3)]
            Y.append(runs.loc[ids, "leaf"].map(m3).values)
            REP.append(runs.loc[ids, "repository"].values)
            for n, p in P.items():
                p = p.loc[ids]
                PR[n].append(p.pred.map(m3).values)
                lp = np.exp(np.stack(p.logp.values).astype(np.float32))
                p1, p2, p3 = lp[:, :len(l1)], lp[:, len(l1):len(l1) + len(l2)], lp[:, len(l1) + len(l2):]
                if n == NAMES[0]:  # tầng 1 từ đầu tầng 1–2 (như lúc giải mã theo cây)
                    s2 = p1[:, g] * p2
                    s2 /= s2.sum(1, keepdims=True)
                    q1 = np.stack([s2[:, to1 == j].sum(1) for j in range(len(l1))], 1)
                else:  # phẳng: cộng xác suất các lá thuộc nhóm
                    q1 = np.stack([p3[:, to1[to2] == j].sum(1) for j in range(len(l1))], 1)
                Q1[n].append(q1)
                CONF[n].append(p3.max(1))
        y = np.concatenate(Y)
        pr = {n: np.concatenate(v) for n, v in PR.items()}
        q1 = {n: np.concatenate(v) for n, v in Q1.items()}
        conf = {n: np.concatenate(v) for n, v in CONF.items()}
        reps, ri = np.unique(np.concatenate(REP), return_inverse=True)
        by_rep = [np.where(ri == r)[0] for r in range(len(reps))]

        def sc(idx, q):
            return np.array([macro_f1(y[idx], q[idx], len(l3)), macro_f1(to2[y[idx]], to2[q[idx]], len(l2)),
                             macro_f1(to1[to2[y[idx]]], to1[to2[q[idx]]], len(l1)),
                             (route2[to2[y[idx]]] == route2[to2[q[idx]]]).mean()])

        a = np.arange(len(y))
        base, new = sc(a, pr[NAMES[0]]), sc(a, pr[NAMES[1]])
        rng = np.random.default_rng(0)
        d = np.array([sc(b, pr[NAMES[1]]) - sc(b, pr[NAMES[0]]) for b in
                      (np.concatenate([by_rep[r] for r in rng.integers(0, len(reps), len(reps))]) for _ in range(n_boot))])
        for j, lv in enumerate(("lá macro-F1", "tầng 2 macro-F1", "tầng 1 macro-F1", "giao đúng nhóm người")):
            lo, hi = np.percentile(d[:, j], [2.5, 97.5])
            rows.append(dict(test=t, chỉ_số=lv, n=len(y), repos=len(reps), có_cây=base[j], phẳng=new[j],
                             chênh_phẳng_trừ_cây=new[j] - base[j], CI95=f"[{lo:+.3f}; {hi:+.3f}]"))
        for i, leaf in enumerate(l3):
            f = lambda q: 2 * ((y == i) & (q == i)).sum() / max((y == i).sum() + (q == i).sum(), 1)
            leaf_rows.append(dict(test=t, lá=leaf, n=int((y == i).sum()), có_cây=f(pr[NAMES[0]]),
                                  phẳng=f(pr[NAMES[1]]), chênh=f(pr[NAMES[1]]) - f(pr[NAMES[0]])))
        y1 = to1[to2[y]]
        for n in NAMES:
            lo_ = conf[n] < 0.5
            unc.append(dict(test=t, mô_hình=n, lá_không_chắc=int(lo_.sum()),
                            lá_đúng=float((pr[n] == y)[lo_].mean()),
                            tầng1_đúng=float((q1[n].argmax(1) == y1)[lo_].mean()),
                            tầng1_chắc_trên_90=float((q1[n].max(1) > 0.9)[lo_].mean()),
                            đúng_khi_đó=float((q1[n].argmax(1) == y1)[lo_ & (q1[n].max(1) > 0.9)].mean()),
                            lá_sai_mà_tầng1_đúng=float(((to1[to2[pr[n]]] == y1) & (pr[n] != y)).sum() / max((pr[n] != y).sum(), 1))))
        rh, rf, rt = (route2[to2[pr[NAMES[0]]]], route2[to2[pr[NAMES[1]]]], route2[to2[y]])
        unc.append(dict(test=t, mô_hình="đếm cặp", lá_không_chắc=len(y),
                        lá_đúng=int(((rh == rt) & (rf != rt)).sum()), tầng1_đúng=int(((rf == rt) & (rh != rt)).sum())))
    OUT.mkdir(parents=True, exist_ok=True)
    r, lr, u = pd.DataFrame(rows), pd.DataFrame(leaf_rows), pd.DataFrame(unc)
    r.to_csv(OUT / "compare.csv", index=False)
    lr.to_csv(OUT / "per_leaf.csv", index=False)
    u.to_csv(OUT / "uncertain.csv", index=False)
    pd.set_option("display.width", 250)
    print(r.round(3).to_string(index=False))
    print(lr[lr.test == "full"].round(3).to_string(index=False))
    print(u.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
