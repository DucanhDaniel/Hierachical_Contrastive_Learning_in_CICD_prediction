"""Dựng dữ liệu huấn luyện thống nhất (jsonl.gz, một dòng một log) từ hai nguồn có nhãn sẵn:

  old.jsonl.gz     run của bộ dữ liệu chính: nhãn lá theo quy tắc + dòng bằng chứng (log phần lớn là trích đoạn)
  chunks.jsonl.gz  LogChunks: log Travis đầy đủ + đoạn nêu lý do lỗi do người đánh dấu (không có nhãn loại lỗi)

Loại mọi repo có mặt ở nguồn kiểm tra (Jenkins, GitLab, Azure, 40 repo Travis trong items.jsonl).
Trường: id, repo, leaf, fold, split, lines, ev (số dòng từ 0).   --cap: số run tối đa mỗi cặp (repo, lá), tự đặt.
"""
import argparse
import gzip
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import label_test as T  # noqa: E402
import logtext  # noqa: E402

OUT = Path("data/robust/train")
CH = Path("data/external/logchunks/raw/LogChunks")
MAXC = 150_000      # ký tự tối đa mỗi log cũ (giữ phần cuối)


def norm(repo: str) -> str:
    return re.sub(r"[^a-z0-9/]", "", repo.lower())


def test_repos() -> set:
    bad = {norm(r["repo"]) for r in T.rows(T.ITEMS)}
    return bad | {norm(r["repo"]) for r in T.rows(T.DATA / "other" / "jobs.jsonl")}


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", logtext.STAMP.sub("", logtext.ANSI.sub("", s))).strip()


def build_old(cap: int) -> None:
    import duckdb
    con = duckdb.connect()
    con.execute("set memory_limit='700MB'; set threads=2; set preserve_insertion_order=false")
    runs = con.execute("""SELECT run_id, any_value(repository), any_value(coalesce(label_l3, label_l2)), any_value(evidence),
        any_value(repo_fold), any_value(log_source) FROM 'data/run_dataset/runs.parquet'
        WHERE label_l2 IS NOT NULL AND label_l2 <> '?' AND log_jobs > 0 GROUP BY run_id ORDER BY hash(run_id)""").fetchall()
    bad, n, pick, dropped = test_repos(), Counter(), {}, set()
    for rid, repo, leaf, ev, fold, src in runs:
        if norm(repo) in bad:
            dropped.add(repo)
            continue
        if n[repo, leaf] < cap:
            n[repo, leaf] += 1
            pick[rid] = (repo, leaf, ev, fold, src)
    print(f"{len(pick)}/{len(runs)} run; loại {len(dropped)} repo trùng nguồn kiểm tra: {sorted(dropped)[:8]}…", flush=True)
    ids, found, tot = list(pick), 0, 0
    with gzip.open(OUT / "old.jsonl.gz", "wt", encoding="utf-8") as f:
        for a in range(0, len(ids), 1500):
            part, texts = ids[a:a + 1500], {}
            for rid, t in con.execute(f"""SELECT run_id, text FROM 'data/run_dataset/chunks.parquet'
                    WHERE run_id IN ({','.join(map(str, part))}) ORDER BY run_id, job_id, chunk_idx""").fetchall():
                texts.setdefault(rid, []).append(t)
            for rid in part:
                if rid not in texts:
                    continue
                repo, leaf, ev, fold, src = pick[rid]
                lines, seen = [], []
                for c in texts[rid]:                      # các khối chồng nhau vài dòng: bỏ phần lặp
                    ls = logtext.clean(c)
                    k = next((k for k in range(min(12, len(ls), len(seen)), 0, -1) if seen[-k:] == ls[:k]), 0)
                    lines += ls[k:]
                    seen = ls
                while len(lines) > 1 and sum(map(len, lines)) > MAXC:
                    lines = lines[len(lines) // 10 + 1:]
                key = squash(ev or "")[:90]
                e = [i for i, l in enumerate(lines) if key in squash(l)] if len(key) >= 8 else []
                found += bool(e)
                tot += 1
                f.write(json.dumps({"id": f"old-{rid}", "repo": repo, "leaf": leaf, "fold": fold, "src": src, "lines": lines,
                                    "ev": e[:50]}, ensure_ascii=False) + "\n")
            print(f"  {a + len(part)}/{len(ids)}", flush=True)
    print("old:", tot, "| có dòng bằng chứng:", found, "|", Counter(v[1] for v in pick.values()).most_common())


def build_chunks() -> None:
    test = {norm(r["repo"]) for r in T.rows(T.ITEMS) if r["source"] == "travis"}
    n, st = Counter(), Counter()
    with gzip.open(OUT / "chunks.jsonl.gz", "wt", encoding="utf-8") as f:
        for x in sorted((CH / "build-failure-reason").glob("*/*.xml")):
            for ex in ET.parse(x).getroot().iter("Example"):
                p, chunk = CH / "logs" / ex.findtext("Log").strip(), ex.findtext("Chunk") or ""
                if not p.exists():
                    st["thiếu log"] += 1
                    continue
                lines = logtext.clean(logtext.read(p))
                sq = [squash(l) for l in lines]
                want = [w for w in (squash(l) for l in logtext.clean(chunk)) if w]
                best, where = 0, None                     # cửa sổ liên tục khớp nhiều dòng của đoạn người đánh dấu nhất
                if want:
                    ws, L = set(want), len(want)
                    hit = [s in ws and len(s) > 3 for s in sq]
                    c = sum(hit[:L + 5])
                    for a in range(len(sq)):
                        if c > best:
                            best, where = c, a
                        c += (hit[a + L + 5] if a + L + 5 < len(hit) else 0) - hit[a]
                ev = [i for i in range(where, min(len(sq), where + L + 5)) if hit[i]] if where is not None else []
                repo = p.parts[-3].replace("@", "/")
                split = "test" if norm(repo) in test else "train"
                st["khớp" if ev else "không khớp"] += 1
                n[split] += bool(ev)
                if ev:
                    f.write(json.dumps({"id": f"tv-{p.stem}", "repo": repo, "split": split, "lines": lines, "ev": ev},
                                       ensure_ascii=False) + "\n")
    print("LogChunks:", dict(st), dict(n))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--cap", type=int, default=25)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    build_chunks()
    build_old(a.cap)
