"""Chuẩn bị đầu vào tầng 2: dùng tầng 1 (học từ Travis; --relog1: thêm log đầy đủ tải lại, fold khác 0) rút mỗi log còn --budget ký tự, giữ số dòng gốc.

Không học từ repo nào có trong tập test.
Ra data/robust/stage2/{old,chunks,gh,test,relog}.jsonl.gz, mỗi dòng: id, repo, text (danh sách dòng), no (số dòng gốc, từ 1),
ev (chỉ số trong text), và leaf | split | step/job/workflow tuỳ nguồn. Tập test không có nhãn người.
Log Travis dùng để học được chấm bằng mô hình học từ các repo KHÁC (2 nửa), để phần rút không quá đẹp so với thực tế.
"""
import argparse
import gzip
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import logtext  # noqa: E402
import step1 as S  # noqa: E402

OUT = Path("data/robust/stage2")
GH = Path(sys.argv[sys.argv.index("--gh") + 1]) if "--gh" in sys.argv else Path("../project3-crawl/data/robust/gh")
M, B = {}, 6000


def init(models, budget):
    global B
    M.update(models)
    B = budget


def reduce(r: dict) -> dict | None:
    L = r.pop("lines", None)
    if L is None:
        try:
            L = logtext.clean(logtext.read(r.pop("path")))
        except (OSError, EOFError):
            return None
    L = L[-60_000:]
    if sum(bool(l.strip()) for l in L) < 5:
        return None
    step = (r.get("step") or "").lower()
    s = S.score_lines(M[r.pop("m", "all")], L)
    if len(step) > 3:                                     # tên bước nằm nguyên trong log: bỏ dòng đó, tránh lộ đáp án
        s[[step in l.lower() for l in L]] = -1e9
    keep = [i for i in S.pick(L, s, B) if s[i] > -1e8]
    if not keep:
        return None
    ev = set(r.pop("ev", []))
    return {**r, "n": len(L), "no": [i + 1 for i in keep], "text": [L[i][:400] for i in keep],
            "s1": [round(float(s[i]), 2) for i in keep], "ev": [k for k, i in enumerate(keep) if i in ev], "ev_all": len(ev)}


def gh_rows():
    for l in (GH / "jobs.jsonl").open(encoding="utf-8"):
        r = json.loads(l)
        if r.get("failed_steps"):
            yield {"id": r["id"], "repo": r["repo"], "lang": r["lang"], "step": r["failed_steps"][0], "job": r["job"],
                   "workflow": r["workflow"], "path": str(GH.parent / r["file"])}


def relog_rows():
    """Log đầy đủ của run cũ. Bỏ log không chứa dòng mà quy tắc dùng để gán nhãn (nhãn có thể đến từ job khác)."""
    from build_train import squash
    R = Path("data/robust/relog")
    for l in (R / "list.jsonl").open(encoding="utf-8"):
        r = json.loads(l)
        p, key = R / "logs" / f"{r['job']}.txt.gz", squash(r["ev"])[:90]
        if not p.exists() or len(key) < 8:
            continue
        try:
            L = logtext.clean(logtext.read(p))[-60_000:]
        except (OSError, EOFError):
            continue
        ev = [i for i, x in enumerate(L) if key in squash(x)][:50]
        if ev:
            yield {"id": f"old-{r['run_id']}", "repo": r["repo"], "leaf": r["leaf"], "fold": r["fold"], "src": "relog", "lines": L, "ev": ev}


def relog_fit(n: int = 600) -> list:
    """Phần log cũ dùng cho tầng 1: fold khác 0, 30-20.000 dòng, tối đa n log (tự đặt, cho nhanh)."""
    out = []
    for r in relog_rows():
        if r["fold"] != 0 and 30 < len(r["lines"]) <= 20_000 and hash_(r["id"]) % 100 < 40:
            out.append(r)
            if len(out) == n:
                break
    return out


def hash_(x: str) -> int:
    import zlib
    return zlib.crc32(x.encode())


def cv() -> None:
    """Thêm log đầy đủ cũ vào tầng 1 có lợi không? Đo chéo 2 nửa repo Travis phần HỌC, không đụng tập test."""
    test_repos = {r["repo"].lower() for r in S.load("test.jsonl.gz")}
    tr = [r for r in S.load("chunks.jsonl.gz") if r["split"] == "train" and r["repo"].lower() not in test_repos]
    half = {repo: k % 2 for k, repo in enumerate(sorted({r["repo"] for r in tr}))}
    rl = relog_fit()
    print(len(tr), "Travis,", len(rl), "log đầy đủ cũ", flush=True)
    for h in (0, 1):
        a, b = [r for r in tr if half[r["repo"]] != h], [r for r in tr if half[r["repo"]] == h]
        S.report_lines(f"nửa {h}: chỉ Travis", b, (lambda m: lambda L: S.score_lines(m, L))(S.fit_lines(a)))
        for k in (1, 3):
            w = k * len(rl) / len(a)
            m = S.fit_lines([{**r, "w": w} for r in a] + rl)
            S.report_lines(f"nửa {h}: + cũ, Travis x{k}", b, lambda L: S.score_lines(m, L))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="*", default=["chunks", "test", "old", "gh"])
    ap.add_argument("--budget", type=int, default=6000)
    ap.add_argument("--gh")
    ap.add_argument("--relog1", type=float, default=0, help="thêm log cũ vào tầng 1; tổng trọng số Travis gấp mấy lần")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ch = list(S.load("chunks.jsonl.gz"))
    test_repos = {r["repo"].lower() for r in S.load("test.jsonl.gz")}
    tr = [r for r in ch if r["split"] == "train" and r["repo"].lower() not in test_repos]
    ch = tr                                                 # split test trùng repo với 300 log kiểm tra: không dùng
    half = {repo: k % 2 for k, repo in enumerate(sorted({r["repo"] for r in tr}))}
    rl = relog_fit() if a.relog1 else []

    def fit(rows):
        return S.fit_lines([{**r, "w": a.relog1 * len(rl) / len(rows)} for r in rows] + rl) if rl else S.fit_lines(rows)
    models = {"all": fit(tr), 0: fit([r for r in tr if half[r["repo"]]]), 1: fit([r for r in tr if not half[r["repo"]]])}
    del rl
    import pickle
    pickle.dump(models["all"], open(OUT / "stage1.pkl", "wb"))
    src = {"chunks": lambda: ({**r, "m": half[r["repo"]]} for r in ch),
           "test": lambda: S.load("test.jsonl.gz"), "old": lambda: S.load("old.jsonl.gz"), "relog": relog_rows,
           "gh": lambda: (r for r in gh_rows() if r["repo"].lower() not in test_repos)}
    with ProcessPoolExecutor(a.workers, initializer=init, initargs=(models, a.budget)) as ex:
        for w in a.what:
            n = hit = has = 0
            with gzip.open(OUT / f"{w}.jsonl.gz", "wt", encoding="utf-8") as f:
                for r in ex.map(reduce, src[w](), chunksize=16):
                    if r is None:
                        continue
                    n += 1
                    if r["ev_all"]:
                        has += 1
                        hit += bool(r["ev"])
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print(f"{w}: {n} log" + (f", phần rút còn dòng bằng chứng {hit / has:.3f} ({has} log)" if has else ""), flush=True)


if __name__ == "__main__":
    cv() if sys.argv[1:2] == ["cv"] else main()
