"""Cây nhãn giúp gì khi đoán: so cách giải mã theo cây (hiện dùng) với giải mã phẳng (chỉ lấy argmax đầu lá)
trên CÙNG mô hình C seed 0, 5 fold, không huấn luyện lại (18/11/2026).

- Theo cây: tầng 2 = argmax log p1(nhóm) + log p2(loại), lá = argmax p3 trong các con của loại đó (net.decode).
- Phẳng: lá = argmax p3 trên cả 13 lá, tầng 1–2 suy từ lá (như net.decode(flat=True)).
Đây KHÔNG phải ablation A3 (huấn luyện không có đầu tầng 1–2); chỉ tách tác dụng của bước giải mã theo cây.

"Giao đúng người" = đúng nhóm mà bot dùng để chọn người (bot.assignee): Dự án / cấu hình CI / chạy lại (hạ tầng).

    python scripts/analysis/hier_decode.py   # -> data/results/hier_decode/{summary,discord,examples}.csv
"""
import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from ablation_summary import macro_f1  # noqa: E402

DATA = Path("data/kaggle_log_ds")
PREDS = "data/results/c/*/C_s0_fold*.preds.parquet"
OUT = Path("data/results/hier_decode")


def main(n_boot: int = 1000) -> None:
    tree = json.load(open(DATA / "label_tree.json", encoding="utf-8"))
    l1, l2, l3 = tree["l1"], tree["l2"], tree["l3"]
    m3 = {x: i for i, x in enumerate(l3)}
    to2 = np.array([l2.index(tree["parent"][x]) for x in l3])
    to1 = np.array([l1.index(tree["group"][x]) for x in l2])
    route_names = ["du_an", "cau_hinh_ci", "chay_lai"]
    route2 = np.array([0 if tree["group"][c] == "du_an" else (1 if c == "cau_hinh_ci" else 2) for c in l2])
    g = np.array([l1.index(tree["group"][c]) for c in l2])
    kids = [np.where(to2 == c)[0] for c in range(len(l2))]
    runs = pd.read_parquet(DATA / "runs.parquet", columns=["run_id", "repository", "leaf"]).set_index("run_id")

    rows, disc, ex = [], [], []
    for t in ("full", "masked"):
        parts = []
        for f in sorted(glob.glob(PREDS)):
            p = pd.read_parquet(f, columns=["test", "run_id", "pred", "logp"])
            p = p[p.test == t].copy()
            p["fold"] = Path(f).stem.split("_fold")[1].split(".")[0]
            parts.append(p)
        p = pd.concat(parts, ignore_index=True)
        p = p[p.run_id.isin(runs.index) & runs.reindex(p.run_id).leaf.isin(l3).values].reset_index(drop=True)
        lp = np.stack(p.logp.values).astype(np.float32)
        lp1, lp2, lp3 = lp[:, :len(l1)], lp[:, len(l1):len(l1) + len(l2)], lp[:, len(l1) + len(l2):]
        s2 = lp1[:, g] + lp2
        c2 = s2.argmax(1)
        hier = np.array([kids[c][lp3[i, kids[c]].argmax()] for i, c in enumerate(c2)])
        flat = lp3.argmax(1)
        stored = p.pred.map(m3).values
        assert (stored == hier).mean() > 0.999, "giải mã lại không khớp pred đã lưu"
        y = runs.loc[p.run_id, "leaf"].map(m3).values
        reps, ri = np.unique(runs.loc[p.run_id, "repository"].values, return_inverse=True)
        by_rep = [np.where(ri == r)[0] for r in range(len(reps))]

        def sc(idx, q):
            return np.array([macro_f1(y[idx], q[idx], len(l3)), macro_f1(to2[y[idx]], to2[q[idx]], len(l2)),
                             macro_f1(to1[to2[y[idx]]], to1[to2[q[idx]]], len(l1)),
                             (route2[to2[y[idx]]] == route2[to2[q[idx]]]).mean()])

        a = np.arange(len(y))
        bh, bf = sc(a, hier), sc(a, flat)
        rng = np.random.default_rng(0)
        d = np.array([sc(b, hier) - sc(b, flat) for b in
                      (np.concatenate([by_rep[r] for r in rng.integers(0, len(reps), len(reps))]) for _ in range(n_boot))])
        for j, lv in enumerate(("lá macro-F1", "tầng 2 macro-F1", "tầng 1 macro-F1", "giao đúng nhóm người (tỉ lệ)")):
            lo, hi = np.percentile(d[:, j], [2.5, 97.5])
            rows.append(dict(test=t, chỉ_số=lv, n=len(y), repos=len(reps), theo_cây=bh[j], phẳng=bf[j],
                             chênh=bh[j] - bf[j], CI95=f"[{lo:+.3f}; {hi:+.3f}]"))
        # các run hai cách đoán khác nhau
        rt = route2[to2[y]]
        rh, rf = route2[to2[hier]], route2[to2[flat]]
        diff = hier != flat
        disc.append(dict(test=t, n=len(y), khác_lá=int(diff.sum()),
                         lá_cây_đúng_phẳng_sai=int(((hier == y) & (flat != y)).sum()),
                         lá_phẳng_đúng_cây_sai=int(((flat == y) & (hier != y)).sum()),
                         nhóm_người_cây_đúng_phẳng_sai=int(((rh == rt) & (rf != rt)).sum()),
                         nhóm_người_phẳng_đúng_cây_sai=int(((rf == rt) & (rh != rt)).sum()),
                         lá_sai_mà_tầng1_đúng_cây=float(((to1[to2[hier]] == to1[to2[y]]) & (hier != y)).sum() / max((hier != y).sum(), 1)),
                         lá_sai_mà_tầng1_đúng_phẳng=float(((to1[to2[flat]] == to1[to2[y]]) & (flat != y)).sum() / max((flat != y).sum(), 1))))
        if t == "full":
            for i in np.where((rh == rt) & (rf != rt))[0]:
                ex.append(dict(run_id=int(p.run_id[i]), repo=runs.loc[p.run_id[i], "repository"], fold=p.fold[i],
                               đúng=l3[y[i]], theo_cây=l3[hier[i]], phẳng=l3[flat[i]],
                               p_nhóm_dự_án=float(np.exp(lp1[i, 0])),
                               p_lá_phẳng=float(np.exp(lp3[i, flat[i]])), p_lá_cây=float(np.exp(lp3[i, hier[i]]))))
    OUT.mkdir(parents=True, exist_ok=True)
    r, dc, e = pd.DataFrame(rows), pd.DataFrame(disc), pd.DataFrame(ex)
    r.to_csv(OUT / "summary.csv", index=False)
    dc.to_csv(OUT / "discord.csv", index=False)
    e.to_csv(OUT / "examples.csv", index=False)
    pd.set_option("display.width", 250)
    print(r.round(3).to_string(index=False))
    print(dc.round(3).T.to_string())
    if len(e):
        print(e.groupby(["đúng", "theo_cây", "phẳng"]).size().sort_values(ascending=False).head(15).to_string())


if __name__ == "__main__":
    main()
