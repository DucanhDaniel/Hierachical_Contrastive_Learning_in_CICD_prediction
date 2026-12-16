"""Điều kiện thay mô hình (09/12/2026): áp quy tắc người dùng chọn 03/12 lên dự đoán của kernel p3-stream-gate.

Cuối tháng m, mô hình mới chỉ thay mô hình đang dùng nếu KHÔNG kém hơn có ý nghĩa (cận trên khoảng tin cậy 95% của
chênh lệch < 0 thì loại) trên val tháng m (1.000 run, mới nhất) và probe (1.500 run tháng 7 không học), cả log đủ lẫn che.
Sau đó đối chiếu với kết quả thật ở tháng sau (test tháng m+1, 4.000 run): quyết định có đúng không.
Khoảng tin cậy: lấy lại theo repo, ghép cặp (cùng run cho cả hai mô hình), 2.000 lần.

    python scripts/analysis/stream_gate_eval.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from project3.model.stream import DS, MONTHS, subsets  # noqa: E402
from project3.model.config import PACK  # noqa: E402
from project3.model.data import load_pack  # noqa: E402

G, ST = Path("data/results/stream_gate/gate"), Path("data/results/stream_kaggle/stream")
# (tháng cập nhật, mô hình đang dùng, mô hình mới, tháng kiểm chứng)
PAIRS = [("08", "S", "F8", "09"), ("08", "S", "R8", "09"), ("08", "S", "C9", "09"),
         ("09", "F8", "F9", "10"), ("09", "R8", "R9", "10"), ("09", "C9", "C10", "10")]
B = 2000


def diff_ci(a: pd.DataFrame, b: pd.DataFrame, rng) -> list:
    """a, b: run_id, ok, repository (cùng tập run). Trả [chênh lệch, cận dưới, cận trên] (điểm %)."""
    m = a.merge(b[["run_id", "ok"]], on="run_id", suffixes=("_a", "_b"))
    m["d"] = m.ok_b.astype(float) - m.ok_a.astype(float)
    r = m.groupby("repository").d.agg(["sum", "count"])
    s, c = r["sum"].to_numpy(float), r["count"].to_numpy(float)
    bs = []
    for _ in range(B):
        w = np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r))
        bs.append((w @ s) / (w @ c))
    return [round(100 * s.sum() / c.sum(), 2), round(100 * np.percentile(bs, 2.5), 2),
            round(100 * np.percentile(bs, 97.5), 2), len(m)]


def main() -> None:
    runs, _, _ = load_pack(PACK)
    months = pd.read_parquet(DS / "months.parquet").drop_duplicates("run_id").set_index("run_id").month
    runs["month"] = runs.run_id.map(months)
    runs = runs[runs.month.isin(MONTHS)].reset_index(drop=True)
    S, rid = subsets(runs, False), runs.run_id.values
    part = {r: "probe" for r in rid[S["probe"]]} | {r: f"test{m}" for m, v in S["test"].items() for r in rid[v]}
    meta = runs.drop_duplicates("run_id").set_index("run_id")[["repository", "leaf"]]

    def load(f: Path, col: str | None = None, val: str | None = None) -> pd.DataFrame:
        p = pd.read_parquet(f).join(meta, on="run_id")
        p["ok"] = p.leaf == p.pred
        if col:
            p = p[p.run_id.map(part) == val]
        return p

    rng, rows = np.random.default_rng(20261209), []
    for m, old, new, nxt in PAIRS:
        row = dict(thang=m, cu=old, moi=new)
        for t in ("full", "masked"):
            vo, vn = load(G / f"gate_{old}_{m}.preds.parquet"), load(G / f"gate_{new}_{m}.preds.parquet")
            row[f"val_{t}"] = diff_ci(vo[vo.test == t], vn[vn.test == t], rng)
            po, pn = load(ST / f"{old}.preds.parquet", "part", "probe"), load(ST / f"{new}.preds.parquet", "part", "probe")
            row[f"probe_{t}"] = diff_ci(po[po.test == t], pn[pn.test == t], rng)
            g2 = Path("data/results/stream_gate2/gate") / f"gate_{old}_{nxt}.preds.parquet"  # p3-stream-gate2 (09/12)
            to = load(g2) if g2.exists() else load(ST / f"{old}.preds.parquet", "part", f"test{nxt}")
            tn = load(ST / f"{new}.preds.parquet", "part", f"test{nxt}")
            row[f"next_{t}"] = diff_ci(to[to.test == t], tn[tn.test == t], rng)
        gate = [row[k][2] for k in row if k.startswith(("val_", "probe_"))]
        row["thay"] = all(u >= 0 for u in gate)
        nx = [row["next_full"], row["next_masked"]]
        row["thang_sau"] = ("mới tốt hơn" if any(x[1] > 0 for x in nx) and all(x[2] >= 0 for x in nx)
                            else "mới kém hơn" if any(x[2] < 0 for x in nx) else "ngang")
        rows.append(row)
    out = Path("data/results/stream_gate/gate_eval.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print(r["thang"], r["cu"], "->", r["moi"], "| thay:", r["thay"], "| tháng sau:", r["thang_sau"])
        for k in ("val_full", "val_masked", "probe_full", "probe_masked", "next_full", "next_masked"):
            print(f"   {k:13s} {r[k][0]:+6.2f} [{r[k][1]:+6.2f}; {r[k][2]:+6.2f}] n={r[k][3]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
