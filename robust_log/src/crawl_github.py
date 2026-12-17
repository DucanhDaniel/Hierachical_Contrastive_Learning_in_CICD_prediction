"""Crawl log CI ĐẦY ĐỦ của job fail trên GitHub Actions, đa ngôn ngữ: nhiều repo, mỗi repo rất ít log.

Khác bộ dữ liệu chính (JVM/Android, log đã cắt bằng regex): ở đây giữ nguyên log và chỉ lấy tối đa --per-repo job
(mỗi job thuộc một workflow khác nhau) để mô hình không học thuộc repo.

    python robust_log/src/crawl_github.py repos            # tìm repo -> data/robust/gh/repos.jsonl
    python robust_log/src/crawl_github.py logs --hours 6   # tải log -> data/robust/gh/{logs/<job>.txt.gz, jobs.jsonl}
"""
import argparse
import gzip
import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from project3.crawl.github import API, GitHub, load_token  # noqa: E402

OUT = Path("data/robust/gh")
HEAD_B, TAIL_B = 200_000, 1_800_000   # log dài hơn 2 MB: giữ đầu + đuôi
MAJOR = ["Python", "JavaScript", "TypeScript", "Java", "Kotlin", "Go", "Rust", "C", "C++", "C#", "PHP", "Ruby", "Swift",
         "Shell", "Dart", "Scala"]
MINOR = ["Haskell", "Elixir", "Erlang", "Clojure", "Lua", "Perl", "R", "Julia", "Nix", "HCL", "Dockerfile", "OCaml",
         "F#", "Zig", "Objective-C", "Groovy", "PowerShell", "Vue", "Svelte", "Jupyter Notebook", "CMake", "Makefile",
         "Fortran", "Crystal", "Nim", "Solidity", "TeX", "HTML", "CSS", "Elm", "Gleam", "Lean", "GDScript", "MDX",
         "Starlark", "Racket", "Common Lisp", "Ada", "Vim Script", "Emacs Lisp", "Coq", "Astro", "Assembly", "Cuda",
         "Verilog", "SystemVerilog", "VHDL", "Smarty", "Jinja", "Puppet", "Bicep", "Cython", "D", "PLpgSQL", "QML"]
STARS = ["5..50", "51..300", "301..2000", ">2000"]


def known_repos() -> set:
    """Repo của bộ dữ liệu chính: loại ra để còn so sánh công bằng với mô hình cũ."""
    return {p.name.replace("__", "/", 1).lower() for d in ("data/crawl_pr", "data/validate") if Path(d).exists()
            for p in Path(d).iterdir() if p.is_dir()}


def find_repos(days_ago: str) -> None:
    gh, seen, skip = GitHub(load_token()), set(), known_repos()
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "repos.jsonl"
    if out.exists():
        seen = {json.loads(l)["repo"].lower() for l in out.open(encoding="utf-8")}
    with out.open("a", encoding="utf-8") as f:
        for lang in MAJOR + MINOR:
            for stars in STARS:
                n = 60 if lang in MAJOR else 20
                try:
                    r = gh.get("/search/repositories", q=f'language:"{lang}" stars:{stars} pushed:>{days_ago} archived:false '
                                                          "fork:false", sort="updated", per_page=n)
                except requests.HTTPError as e:
                    print(lang, stars, e, flush=True)
                    continue
                for it in r.get("items", []):
                    k = it["full_name"].lower()
                    if k in seen or k in skip:
                        continue
                    seen.add(k)
                    f.write(json.dumps({"repo": it["full_name"], "lang": lang, "stars": it["stargazers_count"]}) + "\n")
                f.flush()
                time.sleep(2.1)
            print(lang, len(seen), flush=True)


def fetch_log(gh: GitHub, repo: str, job: int) -> tuple[bytes, int] | None:
    for _ in range(6):
        r = gh._request(f"{API}/repos/{repo}/actions/jobs/{job}/logs", timeout=60, allow_redirects=False)
        if not gh._wait_if_needed(r):                     # chạm giới hạn API: chờ rồi gọi lại, không bỏ log
            break
    loc = r.headers.get("Location")
    if not loc:
        return None
    for k in range(3):
        try:
            size = int(requests.head(loc, timeout=30).headers.get("Content-Length", 0))
            if size <= HEAD_B + TAIL_B:
                b = requests.get(loc, timeout=(15, 60))
                b.raise_for_status()
                return b.content, len(b.content)
            a = requests.get(loc, headers={"Range": f"bytes=0-{HEAD_B - 1}"}, timeout=(15, 60))
            z = requests.get(loc, headers={"Range": f"bytes={size - TAIL_B}-"}, timeout=(15, 90))
            a.raise_for_status(), z.raise_for_status()
            return a.content + b"\n[... log cut ...]\n" + z.content, size
        except requests.RequestException:
            time.sleep(3 * (k + 1))
    return None


def crawl_logs(hours: float, per_repo: int, workers: int, since: str) -> None:
    t_end = time.time() + hours * 3600
    repos = [json.loads(l) for l in (OUT / "repos.jsonl").open(encoding="utf-8")]
    random.Random(0).shuffle(repos)
    donef, jobsf = OUT / "done_repos.txt", OUT / "jobs.jsonl"
    done = set(donef.read_text(encoding="utf-8").split()) if donef.exists() else set()
    (OUT / "logs").mkdir(exist_ok=True)
    lock, local, stat = threading.Lock(), threading.local(), {"repo": 0, "log": 0, "err": 0}
    token = load_token()

    def one(r: dict) -> None:
        if time.time() > t_end or r["repo"] in done:
            return
        gh = local.__dict__.setdefault("gh", GitHub(token))
        rng, repo, rows = random.Random(r["repo"]), r["repo"], []
        try:
            runs = gh.get(f"/repos/{repo}/actions/runs", status="failure", per_page=50,
                          created=f">={since}").get("workflow_runs", [])
            by_wf = {}
            for x in runs:
                by_wf.setdefault(x["workflow_id"], []).append(x)
            wfs = list(by_wf.values())
            rng.shuffle(wfs)
            for group in wfs[:per_repo]:
                run = rng.choice(group)
                jobs = gh.get(f"/repos/{repo}/actions/runs/{run['id']}/jobs", per_page=100).get("jobs", [])
                bad = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out") and j.get("steps")]
                if not bad:
                    continue
                j = rng.choice(bad)
                got = fetch_log(gh, repo, j["id"])
                if not got or len(got[0]) < 300:
                    continue
                (OUT / "logs" / f"{j['id']}.txt.gz").write_bytes(gzip.compress(got[0], 6))
                rows.append({"id": f"gh-{j['id']}", "source": "github", "repo": repo, "lang": r["lang"], "stars": r["stars"],
                             "run_id": run["id"], "job_id": j["id"], "sha": run["head_sha"], "event": run["event"],
                             "workflow": run["name"], "job": j["name"], "created_at": run["created_at"],
                             "failed_steps": [s["name"] for s in j["steps"] if s.get("conclusion") in ("failure", "timed_out")],
                             "bytes": got[1], "file": f"gh/logs/{j['id']}.txt.gz"})
        except Exception as e:  # repo bị xoá/riêng tư/quyền: bỏ qua, ghi lỗi
            stat["err"] += 1
            if stat["err"] <= 30:
                print("  lỗi", repo, type(e).__name__, str(e)[:120], flush=True)
        with lock:
            with jobsf.open("a", encoding="utf-8") as f:
                f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
            with donef.open("a", encoding="utf-8") as f:
                f.write(repo + "\n")
            stat["repo"] += 1
            stat["log"] += len(rows)
            if stat["repo"] % 50 == 0:
                print(time.strftime("%H:%M:%S"), stat, "còn", gh.remaining, flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, repos))
    print("XONG", stat, flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["repos", "logs"])
    ap.add_argument("--pushed-after", default="2026-12-05")
    ap.add_argument("--since", default="2026-10-01")
    ap.add_argument("--hours", type=float, default=6)
    ap.add_argument("--per-repo", type=int, default=2)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    find_repos(a.pushed_after) if a.cmd == "repos" else crawl_logs(a.hours, a.per_repo, a.workers, a.since)
