"""Học liên tục theo tháng với mô hình chính (cấu hình C), chạy trên Kaggle GPU (03/12/2026; docs/Báo cáo/bao-cao-tuan-11-nhap.md).

Dữ liệu: gói p3-log-data + months.parquet (run_id -> tháng tạo run, `python -m project3.model.stream --export-months`).
Chia theo thời gian (không chia theo repo). Tập cố định (seed SEED):
  probe   PROBE run tháng 7 không bao giờ được học -> đo QUÊN (độ chính xác trên dữ liệu cũ sau các lần cập nhật)
  test    TEST run mỗi tháng 8/9/10 -> độ chính xác trên tháng kế tiếp
  val     VAL run của tháng mới nhất trong dữ liệu học, giữ riêng để chọn epoch (như --val-max của train)
Hai chuỗi (mỗi chuỗi một GPU):
  base  S   học tháng 7                                   -> test tháng 8, 9, 10 + probe   (học một lần)
        F8  học tiếp từ S trên tháng 8                    -> test tháng 9 + probe          (chỉ dữ liệu mới)
        F9  học tiếp từ F8 trên tháng 9                   -> test tháng 10 + probe
        R8  học tiếp từ S trên tháng 8 + bộ đệm tháng 7   -> test tháng 9 + probe          (thêm phát lại)
        R9  học tiếp từ R8 trên tháng 9 + bộ đệm 7, 8     -> test tháng 10 + probe
  cumul C9  học lại từ đầu trên tháng 7 + 8               -> test tháng 9 + probe          (huấn luyện lại từ đầu)
        C10 học lại từ đầu trên tháng 7 + 8 + 9           -> test tháng 10 + probe
Bộ đệm phát lại (Olewicki và cộng sự, ICSE-SEIP 2024, Bảng 5): mỗi tháng cũ lấy REPLAY = 10% số run (giá trị dùng ở 6/8
dự án của bài), cùng số run cho mỗi lá (lá ít run hơn thì lấy hết).
Chuẩn hoá đặc trưng có cấu trúc: theo tập học tháng 7, dùng chung mọi bước.

    python -m project3.model.stream --export-months                      # local -> data/kaggle_stream_ds/months.parquet
    python -m project3.model.stream --data D --months M --chain base --out-dir O [--smoke]   # Kaggle
    python -m project3.model.stream --analyze data/results/stream_kaggle/stream   # local -> ci.json (hình tuần 11)
"""
import argparse
import json
import sys
import time
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from .config import PACK, RUN_DATASET, SEED

DS = Path("data/kaggle_stream_ds")
PROBE, TEST, VAL = 1500, 4000, 1000   # tự đặt theo thời gian GPU (xem báo cáo), không ảnh hưởng cách học
REPLAY = 0.10
MONTHS = ["07", "08", "09", "10"]
C_ARGS = ["--variants", "soft", "--feats", "all", "--chunks", "error", "--max-tokens", "512", "--window", "1600",
          "--window-mode", "split", "--line-attn", "--ev-loss", "0.5", "--epochs", "2", "--save-model"]
STEPS = {  # tên: (khởi tạo từ, tháng học mới, tháng phát lại, tháng test)
    "base": [("S", None, ["07"], [], ["08", "09", "10"]),
             ("F8", "S", ["08"], [], ["09"]), ("F9", "F8", ["09"], [], ["10"]),
             ("R8", "S", ["08"], ["07"], ["09"]), ("R9", "R8", ["09"], ["07", "08"], ["10"])],
    "cumul": [("C9", None, ["07", "08"], [], ["09"]), ("C10", None, ["07", "08", "09"], [], ["10"])],
}


# Điều kiện thay mô hình (người dùng chọn 03/12/2026: so với mô hình cũ): lúc cập nhật cuối tháng m, mô hình mới chỉ thay
# mô hình đang dùng nếu không kém hơn có ý nghĩa (khoảng tin cậy 95%) trên val tháng m (mới nhất, cả hai chưa học) và trên
# probe (dữ liệu cũ cố định). --gate DIR: dự đoán val tháng m của từng mô hình đã lưu (DIR/<bước>.model_soft0.pt).
GATE = {"08": ["S", "F8", "R8", "C9"], "09": ["F8", "F9", "R8", "R9", "C9", "C10"]}
GATE_TEST = {"10": ["F8", "R8", "C9"]}


def export_months() -> None:
    import duckdb
    DS.mkdir(parents=True, exist_ok=True)
    m = duckdb.sql(f"""SELECT p.run_id, strftime(min(d.created_at)::TIMESTAMP, '%m') AS month
                       FROM (SELECT DISTINCT run_id FROM '{PACK / "runs.parquet"}') p
                       JOIN '{RUN_DATASET / "runs.parquet"}' d USING (run_id) GROUP BY 1""").df()
    m.to_parquet(DS / "months.parquet", index=False)
    print(len(m), m.month.value_counts().sort_index().to_dict())


def subsets(runs: pd.DataFrame, smoke: bool) -> dict:
    """Chỉ số cố định: probe (tháng 7), test[m], val[m], pool[m] = phần còn lại của tháng m dùng để học."""
    rng = np.random.default_rng(SEED)
    n = (lambda k: min(k, 30)) if smoke else (lambda k: k)
    out = {"test": {}, "val": {}, "pool": {}}
    for m in MONTHS:
        idx = rng.permutation(np.where(runs.month.values == m)[0])
        if m == "07":
            out["probe"], idx = np.sort(idx[:n(PROBE)]), idx[n(PROBE):]
        else:  # tập test của tháng m vẫn được học khi tháng m thành quá khứ (learn())
            out["test"][m], idx = np.sort(idx[:n(TEST)]), idx[n(TEST):]
        out["val"][m], rest = np.sort(idx[:n(VAL)]), idx[n(VAL):]
        out["pool"][m] = np.sort(rest[:120] if smoke else rest)
    return out


def learn(S: dict, m: str, latest: bool) -> np.ndarray:
    """Run tháng m được học: mọi run trừ probe; tháng mới nhất giữ riêng val để chọn epoch."""
    parts = [S["pool"][m], S["test"].get(m, np.array([], dtype=int))] + ([] if latest else [S["val"][m]])
    return np.concatenate(parts).astype(int)


def replay(runs: pd.DataFrame, pool: np.ndarray, rng) -> np.ndarray:
    """REPLAY x số run của tháng, chia đều cho các lá có mặt (lá ít run hơn thì lấy hết)."""
    leaf = runs.leaf.values[pool]
    labels = sorted(set(leaf))
    q = max(1, int(round(REPLAY * len(pool))) // len(labels))
    pick = [rng.permutation(pool[leaf == l])[:q] for l in labels]
    return np.sort(np.concatenate(pick))


def analyze(d: Path) -> None:
    """Chấm lại mọi bước từ <bước>.preds.parquet (summary.json có thể bị hai chuỗi ghi đè lẫn nhau), khoảng tin cậy 95%
    lấy lại theo repo -> d/ci.json {bước|phần|test: [acc, cận dưới, cận trên]} (%), dùng cho hình báo cáo tuần 11."""
    from .data import load_pack
    runs, _, _ = load_pack(PACK)
    months = pd.read_parquet(DS / "months.parquet").drop_duplicates("run_id").set_index("run_id").month
    runs["month"] = runs.run_id.map(months)
    runs = runs[runs.month.isin(MONTHS)].reset_index(drop=True)
    S, rid = subsets(runs, False), runs.run_id.values
    part = {r: "probe" for r in rid[S["probe"]]} | {r: f"test{m}" for m, v in S["test"].items() for r in rid[v]}
    meta = runs.drop_duplicates("run_id").set_index("run_id")[["repository", "leaf"]]
    rng, out = np.random.default_rng(SEED), {}
    for f in sorted(d.glob("*.preds.parquet")):
        if f.name.startswith("gate_"):
            continue
        p = pd.read_parquet(f).join(meta, on="run_id")
        p["part"] = p.run_id.map(part)
        for (k, t), g in p.groupby(["part", "test"]):
            r = (g.leaf == g.pred).groupby(g.repository).agg(["sum", "count"])
            s, c = r["sum"].to_numpy(float), r["count"].to_numpy(float)
            b = [(w @ s) / (w @ c) for w in (np.bincount(rng.integers(0, len(r), len(r)), minlength=len(r))
                                                for _ in range(1000))]
            out[f"{f.name.split('.')[0]}|{k}|{t}"] = [100 * s.sum() / c.sum(), 100 * np.percentile(b, 2.5),
                                                       100 * np.percentile(b, 97.5)]
    (d / "ci.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(len(out), "dòng ->", d / "ci.json")


def main(a) -> None:
    from . import train as T
    from .data import load_pack
    from .inputs import focus_window
    from .metrics import hier_scores

    t0 = time.time()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    runs, chunks, tree = load_pack(a.data)
    months = pd.read_parquet(a.months).drop_duplicates("run_id").set_index("run_id").month
    runs["month"] = runs.run_id.map(months)
    assert runs.month.notna().mean() > 0.99, "thiếu tháng cho nhiều run"
    runs = runs[runs.month.isin(MONTHS)].reset_index(drop=True)
    S = subsets(runs, a.smoke)
    feats, norm = T.load_feats(Path(a.data) / "features.parquet", runs, "all", S["pool"]["07"])
    clip = partial(focus_window, n=1600, mode="split")
    if a.gate:
        # 09/12: --gate-test: mô hình đang dùng trước lần cập nhật cuối tháng 9 chấm trên test tháng 10, để đối chiếu
        # quyết định thay mô hình với kết quả tháng sau (output p3-stream chỉ có các mô hình này trên test tháng 9)
        plan = {m: (n, S["test"][m]) for m, n in GATE_TEST.items()} if a.gate_test else \
            {m: (n, S["val"][m]) for m, n in GATE.items()}
        for m, (names, va) in plan.items():
            for name in names:
                w = sorted(Path(a.gate).rglob(f"{name}.model_soft0.pt"))
                assert w, f"không thấy weight {name}"
                fold = T.Fold(runs, chunks, tree, va, va, va, None, feats, clip)
                args = T.parser().parse_args(["--data", str(a.data), "--out", str(out / f"gate_{name}_{m}.json"), *C_ARGS,
                                              "--load-model", str(w[0])])
                preds = []
                T.run_variant(fold, "soft", 0, args, preds)
                pd.concat(preds).assign(step=name, val_month=m).to_parquet(out / f"gate_{name}_{m}.preds.parquet", index=False)
                print(f"gate {name} val {m} xong ({time.time() - t0:.0f}s)", flush=True)
        return
    summary = json.loads((out / "summary.json").read_text()) if (out / "summary.json").exists() else {}
    for name, init, new, old, tests in STEPS[a.chain]:
        if name in summary:
            print(f"{name}: đã có, bỏ qua", flush=True)
            continue
        rng = np.random.default_rng(SEED + len(name))
        tr = [learn(S, m, m == new[-1]) for m in new]
        buf = [replay(runs, learn(S, m, False), rng) for m in old]
        tr = np.sort(np.concatenate(tr + buf))
        if "07" in new or "07" in old:
            assert not np.isin(S["probe"], tr).any()
        va = S["val"][new[-1]]
        te_parts = {f"test{m}": S["test"][m] for m in tests} | {"probe": S["probe"]}
        te = np.concatenate(list(te_parts.values()))
        fold = T.Fold(runs, chunks, tree, tr, rng.permutation(va), te, None, feats, clip)
        args = T.parser().parse_args(["--data", str(a.data), "--out", str(out / f"{name}.json"), *C_ARGS,
                                      *(["--max-steps", "3", "--epochs", "1", "--val-max", "20"] if a.smoke else [])])
        args.init_model = str(out / f"{init}.model_soft0.pt") if init else None
        print(f"== {name}: học {len(tr)} run (bộ đệm {sum(map(len, buf))}), val {len(va)}, test "
              f"{ {k: len(v) for k, v in te_parts.items()} }, khởi tạo {init or 'encoder gốc'} ({time.time() - t0:.0f}s)",
              flush=True)
        preds = []
        res = T.run_variant(fold, "soft", 0, args, preds)
        P = pd.concat(preds)
        P.assign(step=name).to_parquet(out / f"{name}.preds.parquet", index=False)
        rid = runs.run_id.values
        leaf_of = dict(zip(rid, runs.leaf.values))
        part = {r: k for k, v in te_parts.items() for r in rid[v]}
        P["part"], P["leaf"] = P.run_id.map(part), P.run_id.map(leaf_of)
        summary[name] = {"init": init, "new": new, "replay": old, "n_train": int(len(tr)),
                         "n_buffer": int(sum(map(len, buf))), "minutes": res["minutes"], "scores": {}}
        for (k, test), g in P.groupby(["part", "test"]):
            s = hier_scores(g.leaf.tolist(), g.pred.tolist(), tree.parent, tree.group)
            summary[name]["scores"][f"{k}|{test}"] = {x: s[x] for x in ("n", "acc_l3", "macroF1_l3", "macroF1_l2")}
            print(f"  {name} {k} {test}: acc lá {s['acc_l3']:.3f} macro-F1 lá {s['macroF1_l3']:.3f}", flush=True)
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"xong chuỗi {a.chain} sau {(time.time() - t0) / 3600:.2f} giờ", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--export-months", action="store_true")
    ap.add_argument("--data", type=Path)
    ap.add_argument("--months", type=Path)
    ap.add_argument("--chain", choices=list(STEPS))
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--gate", type=Path, default=None, help="thư mục weight của các bước: dự đoán val để xét thay mô hình")
    ap.add_argument("--gate-test", action="store_true", help="cùng --gate: chấm GATE_TEST trên test tháng sau")
    ap.add_argument("--smoke", action="store_true", help="vài chục run mỗi tập, 3 bước: kiểm tra mã trước khi chạy thật")
    ap.add_argument("--analyze", type=Path, default=None, help="thư mục output đã tải về: tính khoảng tin cậy -> ci.json")
    a = ap.parse_args()
    export_months() if a.export_months else analyze(a.analyze) if a.analyze else main(a)
