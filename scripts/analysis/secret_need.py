"""25/11/2026: bước test bị lỗi trong CI có cần secret không? (để quyết định cho agent chạy test trong job KHÔNG secret)

Mẫu: run lỗi test (leaf testfailure / itestfailure) trong data/run_dataset, tối đa 3 run mỗi repo (seed 0).
Mỗi run: đọc file workflow tại head_sha, tìm job lỗi + bước lỗi, xem có tham chiếu `secrets.X` (trừ GITHUB_TOKEN) ở
(a) bước lỗi, (b) env của job / workflow hoặc bước khác trong job lỗi. Kèm: run có phải PR từ fork (khi đó secret rỗng
sẵn -> test đã chạy được không cần secret).

    python scripts/analysis/secret_need.py
"""
import json
import re
import sys
from pathlib import Path

import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from project3.crawl.github import GitHub, load_token  # noqa: E402
from project3.demo.bot import file_at  # noqa: E402

OUT = Path("data/results/secret_need.jsonl")
SEC = re.compile(r"secrets\.([A-Za-z0-9_]+)|secrets\[['\"]([^'\"]+)")


def secrets_in(x) -> set:
    s = json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x
    return {a or b for a, b in SEC.findall(s)} - {"GITHUB_TOKEN"}


def base(n: str) -> str:
    return re.sub(r"\s*\(.*\)\s*$", "", n or "").strip()


def main(n_per_repo=3, cap=400):
    a = pd.read_parquet("data/run_dataset/axes.parquet", columns=["run_id", "leaf"])
    r = pd.read_parquet("data/run_dataset/runs.parquet", columns=["run_id", "repository", "event", "head_sha",
                                                                   "failed_job_names"])
    d = r.merge(a[a.leaf.isin(["testfailure", "itestfailure"])], on="run_id")
    d = d.sample(frac=1, random_state=0).groupby("repository").head(n_per_repo).head(cap)
    ch = pd.read_parquet("data/run_dataset/chunks.parquet", columns=["run_id", "job_name", "failed_steps"])
    ch = ch[ch.run_id.isin(d.run_id)].drop_duplicates(["run_id", "job_name"])
    gh = GitHub(load_token())
    done = {json.loads(l)["run_id"] for l in OUT.read_text(encoding="utf-8").splitlines()} if OUT.exists() else set()
    for _, x in d.iterrows():
        if x.run_id in done:
            continue
        rec = {"run_id": int(x.run_id), "repo": x.repository, "event": x.event, "leaf": x.leaf}
        try:
            run = gh.get(f"/repos/{x.repository}/actions/runs/{x.run_id}")
            rec["fork"] = (run.get("head_repository") or {}).get("full_name") not in (None, x.repository)
            wf = yaml.safe_load(file_at(gh, x.repository, run["path"].split("@")[0], x.head_sha) or "") or {}
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:200]
            wf = None
        if wf:
            jobs = wf.get("jobs") or {}
            fj = ch[ch.run_id == x.run_id]
            step_s, job_s, matched = set(), set(), False
            wf_env = secrets_in(wf.get("env") or {})
            for _, j in fj.iterrows():
                jn = base(j.job_name)
                for k, job in jobs.items():
                    if not isinstance(job, dict) or base(str(job.get("name") or k)) != jn and k != jn:
                        continue
                    matched = True
                    fs = {s.strip().removeprefix("Run ") for s in (j.failed_steps or "").split("|") if s.strip()}
                    job_s |= secrets_in({kk: v for kk, v in job.items() if kk != "steps"}) | wf_env
                    for s in job.get("steps") or []:
                        sec = secrets_in(s)
                        nm = str(s.get("name") or s.get("run") or s.get("uses") or "")
                        if any(f == nm or (f and f in nm) or (nm and nm in f) for f in fs):
                            step_s |= sec
                        else:
                            job_s |= sec
                    if "uses" in job:  # job gọi workflow tái sử dụng
                        job_s |= secrets_in(job)
            rec.update(matched=matched, step_secrets=sorted(step_s), job_secrets=sorted(job_s - step_s),
                       wf_any=sorted(secrets_in(wf)))
        with OUT.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    summary()


def summary():
    e = pd.DataFrame([json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines()])
    ok = e[e.error.isna() & e.matched.fillna(False).astype(bool)] if "error" in e else e[e.matched.astype(bool)]
    print("mẫu", len(e), "| đọc được workflow + khớp job lỗi:", len(ok), "| repo:", ok.repo.nunique())
    st, jb = ok.step_secrets.str.len() > 0, ok.job_secrets.str.len() > 0
    print(f"bước lỗi dùng secret: {st.sum()} ({st.mean():.1%}) | chỉ job/workflow env hoặc bước khác: "
          f"{(jb & ~st).sum()} ({(jb & ~st).mean():.1%}) | không thấy secret: {(~st & ~jb).sum()} ({(~st & ~jb).mean():.1%})")
    print("PR từ fork (secret rỗng sẵn):", int(ok.fork.sum()), "| run có secret ở bước lỗi mà là fork:",
          int((st & ok.fork.astype(bool)).sum()))
    print("theo leaf:\n", ok.assign(step=st).groupby("leaf").step.agg(["sum", "count"]).to_string())
    print("tên secret ở bước lỗi:", pd.Series([s for l in ok.step_secrets for s in l]).value_counts().head(15).to_dict())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    summary() if sys.argv[1:] == ["summary"] else main()
