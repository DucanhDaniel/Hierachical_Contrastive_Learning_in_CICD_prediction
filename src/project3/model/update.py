"""Một lần cập nhật mô hình của bot (09/12/2026), chạy trên Kaggle GPU; cách làm như thí nghiệm học liên tục (model.stream,
báo cáo tuần 11–12): học tiếp từ weight đang dùng trên run mới + bộ đệm phát lại, rồi so mô hình mới với mô hình cũ.

Dữ liệu:
  --base  gói p3-log-data (dữ liệu đã huấn luyện) + --months (run_id -> tháng, để lấy bộ đệm theo tháng)
  --new   gói run mới do demo.learn pack tạo (runs/chunks/features.parquet, nhãn quy tắc)
Tập:
  val    VAL_FRAC run mới, giữ riêng (chọn epoch + so cũ/mới trên dữ liệu mới nhất)
  fixed  FIXED run của fold FOLD trong gói cũ (mô hình đang dùng chưa học), không bao giờ học -> đo quên
  học    run mới còn lại + bộ đệm REPLAY mỗi tháng cũ, chia đều theo lá (stream.replay)
Đặc trưng có cấu trúc chuẩn hoá bằng norm.json của mô hình đang dùng (không tính lại).
Đầu ra --out: model_soft0.pt (mô hình mới), old.preds.parquet, new.preds.parquet, report.json (report()).

    python -m project3.model.update --base B --new N --months M --weights W --norm norm.json --out O [--smoke]
"""
import argparse
import json
import sys
import time
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from .config import SEED
from .stream import C_ARGS, replay

FOLD = 3          # mô hình demo/bot dùng cho repo mới (data/demo_bundle/config.json default_fold)
FIXED = 1500      # như probe của model.stream
VAL_FRAC, VAL_MIN, VAL_MAX = 0.2, 10, 1000   # tự đặt (báo cáo tuần 12): đủ để so, không lấy quá nhiều run mới
REPLAY = 0.10     # Olewicki và cộng sự (ICSE-SEIP 2024), như model.stream
B = 2000


def merged(base: Path, new: Path, months: Path) -> tuple:
    from .data import load_pack
    r0, c0, tree = load_pack(base)
    r1, c1, _ = load_pack(new)
    assert not set(r0.run_id) & set(r1.run_id), "run mới trùng run đã học"
    mo = pd.read_parquet(months).drop_duplicates("run_id").set_index("run_id").month
    r0["month"], r1["month"], r1["repo_fold"] = r0.run_id.map(mo).fillna("?"), "new", -1
    r1 = r1[r1.leaf.isin(tree.l3)]  # lá không có trong cây (bị bỏ vì quá ít run) thì không học được
    runs = pd.concat([r0, r1[r0.columns.intersection(r1.columns)]], ignore_index=True)
    f = pd.concat([pd.read_parquet(base / "features.parquet"), pd.read_parquet(new / "features.parquet")])
    return runs, c0 | c1, tree, f


def splits(runs: pd.DataFrame, rng) -> dict:
    new = rng.permutation(np.where(runs.month.values == "new")[0])
    nv = int(min(VAL_MAX, max(VAL_MIN, round(VAL_FRAC * len(new)))))
    fixed = np.sort(rng.permutation(np.where(runs.repo_fold.values == FOLD)[0])[:FIXED])
    buf = [replay(runs, np.setdiff1d(np.where(runs.month.values == m)[0], fixed), rng)
           for m in sorted(set(runs.month) - {"new", "?"})]
    return {"val": np.sort(new[:nv]), "learn": np.sort(new[nv:]), "fixed": fixed,
            "buffer": np.sort(np.concatenate(buf)) if buf else np.array([], dtype=int)}


def paired_ci(old: pd.DataFrame, new: pd.DataFrame, rng) -> list:
    """old/new: run_id, ok, repository (cùng tập run). -> [chênh lệch, cận dưới, cận trên] điểm %, lấy lại theo repo."""
    m = old.merge(new[["run_id", "ok"]], on="run_id", suffixes=("_o", "_n"))
    m["d"] = m.ok_n.astype(float) - m.ok_o.astype(float)
    r = m.groupby("repository").d.agg(["sum", "count"])
    s, c = r["sum"].to_numpy(float), r["count"].to_numpy(float)
    bs = [(w @ s) / (w @ c) for w in (np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r)) for _ in range(B))]
    return [round(100 * s.sum() / c.sum(), 2), round(100 * float(np.percentile(bs, 2.5)), 2),
            round(100 * float(np.percentile(bs, 97.5)), 2)]


def report(old: pd.DataFrame, new: pd.DataFrame, meta: dict) -> dict:
    """old/new: dự đoán (run_id, test full|masked, pred, part val|fixed, leaf, repository). Điều kiện thay mô hình
    (người dùng chọn 03/12/2026): mới không kém hơn có ý nghĩa ở bất kỳ tập nào (cận trên khoảng tin cậy < 0 thì loại)."""
    rng, out = np.random.default_rng(SEED), {"meta": meta, "sets": {}, "leaves": {}}
    for d in (old, new):
        d["ok"] = d.leaf == d.pred
    for (part, t), g in new.groupby(["part", "test"]):
        o = old[(old.part == part) & (old.test == t)]
        out["sets"][f"{part}|{t}"] = {"n": int(len(g)), "old": round(100 * o.ok.mean(), 2),
                                      "new": round(100 * g.ok.mean(), 2), "diff": paired_ci(o, g, rng)}
    full_o, full_n = old[old.test == "full"], new[new.test == "full"]
    for leaf in sorted(set(full_n.leaf)):
        row = {}
        for k, d in (("old", full_o), ("new", full_n)):
            tp = ((d.leaf == leaf) & (d.pred == leaf)).sum()
            p, r = tp / max((d.pred == leaf).sum(), 1), tp / max((d.leaf == leaf).sum(), 1)
            row[k] = round(2 * p * r / (p + r), 3) if p + r else 0.0
        row["n"] = int((full_n.leaf == leaf).sum())
        out["leaves"][leaf] = row
    out["replace"] = all(v["diff"][2] >= 0 for v in out["sets"].values())
    out["blocked_by"] = [k for k, v in out["sets"].items() if v["diff"][2] < 0]
    return out


def main(a) -> None:
    from . import train as T
    from .inputs import focus_window
    t0 = time.time()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    runs, chunks, tree, f = merged(a.base, a.new, a.months)
    rng = np.random.default_rng(SEED)
    S = splits(runs, rng)
    if a.smoke:
        S = {k: v[:30] for k, v in S.items()}
    fp = out / "_features.parquet"
    f.drop_duplicates("run_id").to_parquet(fp, index=False)
    nm = json.loads(Path(a.norm).read_text())[str(FOLD)]
    feats, _ = T.load_feats(fp, runs, "all", S["learn"], norm=(np.array(nm["mu"]), np.array(nm["sd"])))
    clip = partial(focus_window, n=1600, mode="split")
    tr, va = np.sort(np.concatenate([S["learn"], S["buffer"]])), S["val"]
    te = np.concatenate([va, S["fixed"]])
    assert not np.isin(S["fixed"], tr).any() and not np.isin(va, tr).any()
    part = {r: "val" for r in runs.run_id.values[va]} | {r: "fixed" for r in runs.run_id.values[S["fixed"]]}
    smoke = ["--max-steps", "3", "--epochs", "1", "--val-max", "20"] if a.smoke else []
    print(f"run mới {len(S['learn']) + len(va)} (học {len(S['learn'])}, val {len(va)}), bộ đệm {len(S['buffer'])}, "
          f"cố định {len(S['fixed'])}", flush=True)
    preds = {}
    for name, args_extra, fold in (
            ("old", ["--load-model", a.weights], T.Fold(runs, chunks, tree, te, te, te, None, feats, clip)),
            ("new", [], T.Fold(runs, chunks, tree, tr, rng.permutation(va), te, None, feats, clip))):
        args = T.parser().parse_args(["--data", str(a.base), "--out", str(out / f"{name}.json"), *C_ARGS, *smoke,
                                      *args_extra])
        if name == "new":
            args.init_model = a.weights
        p = []
        res = T.run_variant(fold, "soft", 0, args, p)
        P = pd.concat(p)
        P["part"] = P.run_id.map(part)
        P = P.merge(runs.drop_duplicates("run_id")[["run_id", "leaf", "repository"]], on="run_id")
        P.drop(columns=["logp"], errors="ignore").to_parquet(out / f"{name}.preds.parquet", index=False)
        preds[name] = (P, res.get("minutes"))
        print(f"{name} xong ({time.time() - t0:.0f}s)", flush=True)
    (out / "old.model_soft0.pt").unlink(missing_ok=True)  # C_ARGS có --save-model; mô hình cũ không cần lưu lại
    (out / "new.model_soft0.pt").replace(out / "model_soft0.pt")
    meta = {"n_new": int(len(S["learn"]) + len(va)), "n_learn": int(len(S["learn"])), "n_val": int(len(va)),
            "n_buffer": int(len(S["buffer"])), "n_fixed": int(len(S["fixed"])), "minutes": preds["new"][1],
            "new_leaves": runs[runs.month == "new"].leaf.value_counts().to_dict()}
    rep = report(preds["old"][0], preds["new"][0], meta)
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    fp.unlink()
    print(json.dumps(rep["sets"], ensure_ascii=False), "| thay:", rep["replace"], flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--months", type=Path, required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--norm", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--smoke", action="store_true")
    main(ap.parse_args())
