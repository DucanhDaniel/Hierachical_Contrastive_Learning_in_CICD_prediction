"""Bước 0 của học liên tục (docs/nghien-cuu-hoc-lien-tuc.md): mô hình có kém dần theo thời gian không? Chạy CPU, local.

TF-IDF + hồi quy logistic (như baseline, train che 50% bằng chứng), chia theo THÁNG tạo run (07–10/2026). Với mỗi tháng
test m, so các cách chọn dữ liệu train (chỉ dùng tháng < m):
  static    chỉ tháng 7 (mô hình huấn luyện một lần rồi giữ nguyên)
  recent_eq tháng m-1, lấy mẫu ngẫu nhiên đúng bằng số run tháng 7  -> cùng lượng dữ liệu, chỉ khác độ mới
  recent    toàn bộ tháng m-1
  cumul     mọi tháng < m (huấn luyện lại từ đầu trên tất cả)
recent_eq - static > 0 rõ rệt  => có trôi theo thời gian, đáng làm vòng cập nhật.
Khoảng tin cậy 95% của chênh lệch: bootstrap theo repo (lấy lại repo, giữ mọi run của repo).

    python -m project3.model.drift            # -> data/results/drift/{results.json, report.md, preds.parquet}
    python -m project3.model.drift --input model   # -> data/results/drift_model_input/: TF-IDF đọc ĐÚNG đầu vào của mô hình
        chính (ngữ cảnh CI + các khối quanh dòng lỗi, focus_window split 1.600 ký tự) thay cho 30.000 ký tự cuối log;
        tách nguyên nhân trôi do đầu vào hay do cách biểu diễn (03/12/2026)
"""
import argparse
import json
import sys
import time

import duckdb
import numpy as np
import pandas as pd

from .config import PACK, RESULTS, RUN_DATASET, SEED
from .data import mix50
from .labels import GROUP, PARENT
from .metrics import hier_scores
from .tfidf import make_classifier, make_vectorizer

OUT = RESULTS / "drift"
MONTHS = ["07", "08", "09", "10"]


def load(source: str = "log") -> pd.DataFrame:
    runs = duckdb.sql(f"""
        SELECT p.run_id, p.repository, p.leaf, strftime(min(d.created_at)::TIMESTAMP, '%m') AS month
        FROM '{PACK / "runs.parquet"}' p JOIN '{RUN_DATASET / "runs.parquet"}' d USING (run_id)
        GROUP BY ALL""").df()
    if source == "log":
        return runs.merge(pd.read_parquet(PACK / "tfidf_text.parquet"), on="run_id")
    from .data import load_pack
    from .inputs import focus_window
    from .text import ci_context, mask_text
    pr, chunks, _ = load_pack(PACK)
    pr = pr.drop_duplicates("run_id").set_index("run_id").fillna({"key": "", "workflow": "", "failed_job_names": "", "failed_steps": ""})

    def text(r, masked):
        x = pr.loc[r]
        k = (x.key or "") if masked else ""
        ctx = ci_context(x.workflow or "", x.failed_job_names or "", x.failed_steps or "")[:400]
        return ctx + "\n" + "\n".join(focus_window(mask_text(t, k) if k else t, 1600, "split")
                                       for job in chunks.get(r, []) for t in job)
    runs["full"] = [text(r, False) for r in runs.run_id]
    runs["masked"] = [text(r, True) for r in runs.run_id]
    return runs


def boot_diff(df: pd.DataFrame, a: str, b: str, n: int, rng) -> dict:
    """Chênh lệch (b - a) acc và macro-F1 lá, bootstrap theo repo: cộng ma trận nhầm lẫn của từng repo (nhanh)."""
    classes = sorted(set(df.leaf) | set(df[a]) | set(df[b]))
    ci = {c: i for i, c in enumerate(classes)}
    K, repos = len(classes), sorted(df.repository.unique())
    ri = df.repository.map({r: i for i, r in enumerate(repos)}).to_numpy()
    t = df.leaf.map(ci).to_numpy()

    def per_repo(col):
        cm = np.zeros((len(repos), K, K))
        np.add.at(cm, (ri, t, df[col].map(ci).to_numpy()), 1)
        return cm

    def score(cm):
        tp, sup, pred = np.diag(cm), cm.sum(1), cm.sum(0)
        f1 = np.divide(2 * tp, sup + pred, out=np.zeros(K), where=(sup + pred) > 0)
        return tp.sum() / sup.sum(), f1[sup > 0].mean()

    A, B = per_repo(a), per_repo(b)
    out = {"acc": [], "f1": []}
    for _ in range(n):
        w = np.bincount(rng.integers(0, len(repos), len(repos)), minlength=len(repos))
        (aa, fa), (ab, fb) = score(np.tensordot(w, A, 1)), score(np.tensordot(w, B, 1))
        out["acc"].append(ab - aa)
        out["f1"].append(fb - fa)
    return {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in out.items()}


def main(a) -> None:
    t0 = time.time()
    global OUT
    if a.input == "model":
        OUT = RESULTS / "drift_model_input"
    OUT.mkdir(parents=True, exist_ok=True)
    runs = load(a.input)
    mix = mix50(runs.run_id)
    rng = np.random.default_rng(SEED)
    n7 = int((runs.month == "07").sum())
    print(f"{len(runs)} run; theo tháng {runs.month.value_counts().sort_index().to_dict()}", flush=True)

    def train_doc(r):
        return r.masked if mix[r.run_id] else r.full

    fitted = {}

    def fit(name, ids):
        key = tuple(sorted(ids))
        if key not in fitted:
            tr = runs[runs.run_id.isin(ids)]
            vec = make_vectorizer()
            clf = make_classifier().fit(vec.fit_transform([train_doc(r) for r in tr.itertuples()]), tr.leaf)
            fitted[key] = (vec, clf)
            print(f"  fit {name}: {len(tr)} run ({time.time() - t0:.0f}s)", flush=True)
        return fitted[key]

    months = lambda ms: runs.run_id[runs.month.isin(ms)].tolist()
    results, preds = {}, []
    for i, m in enumerate(MONTHS[1:], start=1):
        prev = MONTHS[i - 1]
        plans = {"static": months(["07"]), "cumul": months(MONTHS[:i])}
        if prev != "07":
            plans["recent"] = months([prev])
            plans["recent_eq"] = np.random.default_rng(SEED + int(m)).choice(plans["recent"], n7, replace=False).tolist()
        te = runs[runs.month == m].reset_index(drop=True)
        P = {}
        for name, ids in plans.items():
            f = OUT / "cache" / f"{m}_{name}.parquet"
            if not f.exists():
                f.parent.mkdir(exist_ok=True)
                vec, clf = fit(f"{name} -> {m}", ids)
                pd.DataFrame({t: clf.predict(vec.transform(te[t])) for t in ("full", "masked")}).to_parquet(f)
                fitted.clear()
            P[name] = pd.read_parquet(f)
        for test in ("full", "masked"):
            df = te[["run_id", "repository", "leaf"]].copy()
            for name, ids in plans.items():
                df[name] = P[name][test].to_numpy()
                s = hier_scores(df.leaf.tolist(), df[name].tolist(), PARENT, GROUP)
                results[f"{m}|{test}|{name}"] = {**s, "n_train": len(ids)}
            if "recent_eq" in plans:
                results[f"{m}|{test}|diff_recent_eq_vs_static"] = boot_diff(df, "static", "recent_eq", a.boot, rng)
                results[f"{m}|{test}|diff_cumul_vs_static"] = boot_diff(df, "static", "cumul", a.boot, rng)
            preds.append(df.melt(id_vars=["run_id", "repository", "leaf"], var_name="train", value_name="pred")
                         .assign(month=m, test=test))
            print(f"  tháng {m} test {test} xong ({time.time() - t0:.0f}s)", flush=True)
    pd.concat(preds).to_parquet(OUT / "preds.parquet", index=False)
    (OUT / "results.json").write_text(json.dumps({"n_jul": n7, "boot": a.boot, "seed": SEED, "results": results},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")

    lines = ["| Tháng test | Test | Train | Số run train | acc lá | macro-F1 lá | macro-F1 tầng 2 |",
             "|---|---|---|---:|---:|---:|---:|"]
    for k, v in results.items():
        m, t, n = k.split("|")
        if not n.startswith("diff"):
            lines.append(f"| {m} | {t} | {n} | {v['n_train']} | {v['acc_l3']:.3f} | {v['macroF1_l3']:.3f} | "
                         f"{v['macroF1_l2']:.3f} |")
    lines += ["", "| Tháng test | Test | So sánh | CI 95% chênh acc | CI 95% chênh macro-F1 lá |", "|---|---|---|---|---|"]
    for k, v in results.items():
        m, t, n = k.split("|")
        if n.startswith("diff"):
            lines.append(f"| {m} | {t} | {n[5:]} | [{v['acc'][0]:+.3f}, {v['acc'][1]:+.3f}] | "
                         f"[{v['f1'][0]:+.3f}, {v['f1'][1]:+.3f}] |")
    (OUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"{(time.time() - t0) / 60:.1f} phút")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", choices=["log", "model"], default="log",
                    help="log: 30.000 ký tự cuối log | model: đúng đầu vào của mô hình chính")
    ap.add_argument("--boot", type=int, default=1000, help="số lần bootstrap theo repo")
    main(ap.parse_args())
