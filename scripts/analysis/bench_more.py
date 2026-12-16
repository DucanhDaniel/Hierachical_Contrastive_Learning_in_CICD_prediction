"""Bổ sung bộ test agent (09/12/2026, góp ý GVHD trên báo cáo tuần 11: 45 lỗi chưa phủ các loại lỗi).

45 lỗi cũ (41 GHA-Bench + 4 LogDx-CI) theo nhãn mô hình chỉ có 9/15 loại. Lấy thêm lỗi của chính dữ liệu đề tài cho 6 loại
còn thiếu: buildconfig, doc, compatibility, androidsdk, infra, flaky (QUOTA lỗi/loại, mỗi lỗi một repo khác nhau, repo không
trùng 45 lỗi cũ). Điều kiện chọn (như rca_agent.py, người dùng duyệt 14/11): run của PR, có diff, có commit làm CI xanh lại
trên cùng nhánh (đáp án); loại Dự án cần đáp án 1–3 file nằm trong diff PR (commit sửa đổi ≤ 3 file). Run tạo từ 20/09/2026
để log GitHub (giữ 90 ngày) còn tải được.

    python scripts/analysis/bench_more.py pick     # -> data/results/bench/more/sample.parquet
    python scripts/analysis/bench_more.py build    # tải run + log (GitHub API) -> more/recs/<case>.json
    # dự đoán của mô hình: kernel Kaggle p3-bench-pred (scripts/kaggle/bench_pred) -> more/pred/<case>.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from bench_extract import OUT, cases as cases45  # noqa: E402
from rca_agent import fix_changes, ground_truth  # noqa: E402

MORE = OUT / "more"
QUOTA = {"buildconfig": 5, "doc": 3, "compatibility": 3, "androidsdk": 5, "infra": 5, "flaky": 3}  # 09/12: người dùng nâng buildconfig, androidsdk, infra lên 5
SPARE = 2          # chọn dư gấp đôi phòng log/clone lỗi (tự đặt)
SINCE = "2026-09-20"
SEED = 0


def candidates() -> pd.DataFrame:
    tree = json.load(open("data/kaggle_log_ds/label_tree.json", encoding="utf-8"))
    project = {x for x in tree["parent"] if tree["group"][tree["parent"][x]] == "du_an"}
    lab = pd.read_parquet("data/kaggle_log_ds/runs.parquet", columns=["run_id", "leaf", "repo_fold"])
    runs = pd.read_parquet("data/run_dataset/runs.parquet",
                           columns=["run_id", "repository", "event", "head_sha", "created_at", "workflow",
                                    "failed_job_names", "diff_path", "diff_ok", "evidence"]).merge(lab, on="run_id")
    runs = runs[runs.leaf.isin(QUOTA) & (runs.event == "pull_request") & runs.diff_ok.fillna(False)
                & (runs.created_at >= SINCE)]
    commits = pd.read_parquet("data/processed/commits_all.parquet",
                              columns=["repository", "event", "sequence", "head_sha", "first_run_at", "outcome"])
    commits = commits[commits.event == "pull_request"].sort_values("first_run_at")
    nxt = {}
    for _, g in commits.groupby("sequence", sort=False):
        s, o = g.head_sha.tolist(), g.outcome.tolist()
        for i in range(len(s)):
            if o[i] == "fail":
                j = next((j for j in range(i + 1, len(s)) if o[j] == "pass"), None)
                if j is not None:
                    nxt[(g.repository.iloc[0], s[i])] = s[j]
    runs["fix_sha"] = [nxt.get((r, s)) for r, s in zip(runs.repository, runs.head_sha)]
    runs["project"] = runs.leaf.isin(project)
    return runs[runs.fix_sha.notna()]


def pick() -> None:
    c = candidates()
    old = {x["repo"] for x in cases45()}
    c = c[~c.repository.isin(old)]
    print("ứng viên theo loại:", c.groupby("leaf").agg(run=("run_id", "size"), repo=("repository", "nunique")).to_dict())
    sel, used = [], set()
    for lf, q in QUOTA.items():
        g = ground_truth(c[c.leaf == lf].sample(frac=1, random_state=SEED))
        if g.project.any():
            ok = g.gt_files.map(lambda x: x is not None and 1 <= len(x) <= 3) & (g.n_outside == 0) & (g.n_touched <= 3)
            # loại quá hiếm (compatibility: 2 run / 1 repo): không có run nào đạt thì nới, chỉ cần đáp án có ≥ 1 file
            g = g[ok] if ok.any() else g[g.gt_files.map(lambda x: x is not None and len(x) >= 1)]
        g = g[g.cand.notna()]
        g = g[~g.repository.isin(used)].drop_duplicates("repository").head(q * SPARE)
        used |= set(g.repository)
        print(lf, len(g), "run,", g.repository.nunique(), "repo")
        sel.append(g)
    sel = pd.concat(sel)
    sel["case"] = "p3_" + sel.repository.str.replace("/", "_") + "_" + sel.run_id.astype(str)
    MORE.mkdir(parents=True, exist_ok=True)
    sel.to_parquet(MORE / "sample.parquet", index=False)
    print(sel[["case", "leaf", "gt_files", "n_touched", "created_at"]].to_string())


def build() -> None:
    from project3.crawl.github import GitHub, load_token
    from project3.demo.predict import fetch_run
    gh = GitHub(load_token())
    (MORE / "recs").mkdir(parents=True, exist_ok=True)
    s = pd.read_parquet(MORE / "sample.parquet")
    for r in s.itertuples():
        f = MORE / "recs" / f"{r.case}.json"
        if f.exists():
            continue
        try:
            rec = fetch_run(f"https://github.com/{r.repository}/actions/runs/{r.run_id}", gh)
        except Exception as e:  # noqa: BLE001
            print(r.case, "lỗi tải:", str(e)[:150], flush=True)
            continue
        logs = [j for j in rec["jobs"] if j.get("log")]
        if not logs or not any(len(j["log"]) > 200 for j in logs):
            print(r.case, "không có log (hết hạn?)", flush=True)
            continue
        f.write_text(json.dumps({"rec": rec}, ensure_ascii=False), encoding="utf-8")
        print(r.case, r.leaf, "ok", len(logs), "job có log", flush=True)


def cases():
    """Lỗi bổ sung theo khuôn của bench_extract.cases(); chỉ lỗi đã có bản ghi + dự đoán, tối đa QUOTA mỗi loại."""
    s = pd.read_parquet(MORE / "sample.parquet")
    n = {}
    for r in s.itertuples():
        fr, fp = MORE / "recs" / f"{r.case}.json", MORE / "pred" / f"{r.case}.json"
        if not (fr.exists() and fp.exists()) or n.get(r.leaf, 0) >= QUOTA[r.leaf]:
            continue
        rec = json.loads(fr.read_text(encoding="utf-8"))["rec"]
        job = next((j for j in rec["jobs"] if j.get("picked") and j.get("log")),
                   next(j for j in rec["jobs"] if j.get("log")))
        n[r.leaf] = n.get(r.leaf, 0) + 1
        yield dict(case=r.case, src="Đề tài", repo=r.repository, run_id=int(r.run_id), head_sha=r.head_sha,
                   event="pull_request", jobs=rec["jobs"], log=job["log"], labels=[],
                   fix_files=list(r.gt_files) if r.gt_files is not None else [], extra={}, leaf_rule=r.leaf,
                   row=r)


def reference(c: dict) -> str:
    ch = fix_changes(c["row"])
    if not ch.strip():
        return ("DEVELOPER FIX (failing commit -> next commit on the pull request after which CI passed)\n"
                "The next commit that passed CI did not change any file of the pull request diff (the failure went "
                "away without a change to these files, e.g. after a re-run or a change elsewhere).")
    return "DEVELOPER FIX (failing commit -> next commit on the pull request after which CI passed)\n" + ch


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"pick": pick, "build": build}[sys.argv[1]]()
