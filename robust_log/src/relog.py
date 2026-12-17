"""Tải lại log ĐẦY ĐỦ của run đã có nhãn (bộ dữ liệu chính chỉ giữ trích đoạn), khi GitHub còn giữ log.

    python robust_log/src/relog.py list              # local: chọn job -> data/robust/relog/list.jsonl
    python robust_log/src/relog.py fetch --wait PID  # VPS: chờ tiến trình PID xong rồi tải (token từ biến môi trường)
"""
import argparse
import gzip
import json
import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
D = Path("data/robust/relog")


def make_list(total: int, cap: int, since: str) -> None:
    import duckdb
    from build_train import norm, test_repos
    con = duckdb.connect()
    con.execute("set memory_limit='700MB'; set threads=2")
    rows = con.execute("""WITH r AS (SELECT run_id, any_value(repository) repo, any_value(coalesce(label_l3, label_l2)) leaf,
            any_value(evidence) ev, any_value(repo_fold) fold, min(created_at) t FROM 'data/run_dataset/runs.parquet'
            WHERE label_l2 IS NOT NULL AND label_l2 <> '?' AND log_jobs > 0 AND created_at >= ? GROUP BY run_id),
          e AS (SELECT run_id, arg_max(job_id, has_evidence::int) job FROM 'data/run_dataset/chunks.parquet'
            GROUP BY run_id HAVING max(has_evidence::int) = 1)
        SELECT run_id, repo, leaf, ev, fold, t, job FROM r JOIN e USING (run_id) ORDER BY hash(run_id)""", [since]).fetchall()
    bad, n, out = test_repos(), Counter(), []
    per = Counter(r[2] for r in rows)
    for r in sorted(rows, key=lambda r: per[r[2]]):            # lá hiếm trước, để hạn mức tổng không cắt mất
        if norm(r[1]) not in bad and n[r[1], r[2]] < cap and n[r[2]] < total * 12 // 100:
            n[r[1], r[2]] += 1
            n[r[2]] += 1
            out.append(dict(zip(("run_id", "repo", "leaf", "ev", "fold", "t", "job"), map(lambda x: x if isinstance(x, int) else str(x), r))))
    out = sorted(out[:total], key=lambda r: r["t"])            # cũ nhất tải trước vì sắp hết hạn
    D.mkdir(parents=True, exist_ok=True)
    (D / "list.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), encoding="utf-8")
    print(len(rows), "run còn khả năng có log ->", len(out), "job,", len({r["repo"] for r in out}), "repo", Counter(r["leaf"] for r in out).most_common())


def fetch(wait: int) -> None:
    from crawl_github import GitHub, fetch_log, load_token
    while wait and Path(f"/proc/{wait}").exists():
        time.sleep(20)
    (D / "logs").mkdir(parents=True, exist_ok=True)
    todo = [json.loads(l) for l in (D / "list.jsonl").open(encoding="utf-8")]
    todo = [r for r in todo if not (D / "logs" / f"{r['job']}.txt.gz").exists()]
    tl, lock, st, tok = threading.local(), threading.Lock(), Counter(), load_token()

    def one(r):
        gh = tl.__dict__.setdefault("gh", GitHub(tok))
        try:
            got = fetch_log(gh, r["repo"], r["job"])
            k = "ok" if got else "hết hạn/không có"
            if got:
                p = D / "logs" / f"{r['job']}.txt.gz"
                p.with_suffix(".tmp").write_bytes(gzip.compress(got[0], 6))
                os.replace(p.with_suffix(".tmp"), p)
        except Exception as e:
            k = type(e).__name__
        with lock:
            st[k] += 1
            if sum(st.values()) % 100 == 0:
                print(time.strftime("%H:%M:%S"), dict(st), "/", len(todo), flush=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(one, todo))
    print("XONG", dict(st), flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch"])
    ap.add_argument("--total", type=int, default=3000)
    ap.add_argument("--cap", type=int, default=12)
    ap.add_argument("--since", default="2026-09-20")
    ap.add_argument("--wait", type=int, default=0)
    a = ap.parse_args()
    make_list(a.total, a.cap, a.since) if a.cmd == "list" else fetch(a.wait)
