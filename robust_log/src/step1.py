"""Bước 1 (chỉ CPU): bộ chấm điểm dòng + phân loại TF-IDF. Không đọc nhãn người; chỉ ghi dự đoán cho tập kiểm tra.

    python robust_log/src/step1.py lines      # tầng 1: học dòng bằng chứng, đo trên 40 repo Travis chưa thấy
    python robust_log/src/step1.py classify   # TF-IDF: toàn log / theo từ khoá / theo tầng 1 / đuôi log

Đo: LogChunks split=test (repo khác hẳn), và fold 0 của dữ liệu cũ (repo khác, nhưng cùng hệ JVM, nhãn quy tắc).
"""
import argparse
import gzip
import json
import pickle
import re
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import sparse as sp
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.metrics import accuracy_score, f1_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
import logtext  # noqa: E402

D = Path("data/robust/train")
OUT = Path("data/robust/step1")
HV = HashingVectorizer(analyzer="char_wb", ngram_range=(3, 5), n_features=2 ** 19, alternate_sign=False, norm="l2", lowercase=True)
WORDS = HashingVectorizer(analyzer="word", token_pattern=r"[A-Za-z]{2,}", ngram_range=(1, 2), n_features=2 ** 18,
                          alternate_sign=False, norm="l2")
NEG, BUDGET = 60, 6000        # số dòng âm mỗi log khi học; số ký tự đưa sang bước phân loại (tự đặt)
rng = np.random.default_rng(0)


def load(name: str):
    with gzip.open(D / name, "rt", encoding="utf-8") as f:
        for l in f:
            yield json.loads(l)


def mask(s: str) -> str:
    """Che phần biến thiên: số, mã băm, đường dẫn chỉ giữ đuôi file."""
    s = re.sub(r"\b[0-9a-f]{7,64}\b", " HASH ", s[:400])
    s = re.sub(r"(?:[A-Za-z]:)?[\\/]?(?:[\w.@+-]+[\\/]){2,}[\w.@+-]*?(\.\w{1,5})?(?=\W|$)", r" PATH\1 ", s)
    return re.sub(r"\d+", "0", s)


def line_feats(lines: list, idx: np.ndarray):
    """Đặc trưng của dòng idx: chữ của chính nó, chữ của 2 dòng trước/sau, vị trí, độ lặp của mẫu dòng trong log."""
    n, m = len(lines), {}

    def g(i):
        if i not in m:
            m[i] = mask(lines[i]) if 0 <= i < n else ""
        return m[i]
    own = [g(i) for i in idx]
    ctx = [" ".join(g(i + d) for d in (-2, -1, 1, 2)) for i in idx]
    key = Counter(re.sub(r"[\d\W_]+", " ", l[:200])[:40] for l in lines)
    num = np.array([[(i + 1) / n, np.log1p(n - i) / 10, np.log1p(key[re.sub(r"[\d\W_]+", " ", lines[i][:200])[:40]]) / 5,
                     min(len(lines[i]), 400) / 400, float(not lines[i].strip()), float(lines[i][:1].isspace())] for i in idx])
    return sp.hstack([HV.transform(own), WORDS.transform(own), 0.5 * WORDS.transform(ctx), sp.csr_matrix(num)], format="csr")


def score_lines(clf, lines: list) -> np.ndarray:
    if not lines:
        return np.zeros(0)
    s = np.concatenate([clf.decision_function(line_feats_block(lines, a)) for a in range(0, len(lines), 4000)])
    s[[not l.strip() for l in lines]] = -1e9
    return s


def line_feats_block(lines, a):
    return line_feats(lines, np.arange(a, min(len(lines), a + 4000)))


def heur(lines: list, how: str) -> np.ndarray:
    """Điểm theo từ khoá để so sánh: đầu tiên / cuối cùng / ngẫu nhiên / đuôi."""
    n = len(lines)
    if how == "ngẫu nhiên":
        return rng.random(n)
    pos = np.arange(n) / max(n, 1)
    if how == "đuôi log":
        return pos
    e = np.array([bool(logtext.ERR.search(l)) for l in lines], float)
    return e * 10 + (pos if how == "từ khoá, dòng cuối" else -pos)


def pick(lines: list, s: np.ndarray, budget: int = BUDGET) -> list:
    """Chọn dòng điểm cao kèm 1 dòng trước + 3 dòng sau tới khi đủ ngân sách ký tự; trả chỉ số theo thứ tự log."""
    keep, used = set(), 0
    for i in np.argsort(-s)[:400]:
        for j in range(max(0, i - 1), min(len(lines), i + 4)):
            if j in keep or not lines[j].strip():
                continue
            used += min(len(lines[j]), 400) + 1
            if used > budget:
                return sorted(keep)
            keep.add(j)
    return sorted(keep)


def fit_lines(rows: list):
    X, y, w = [], [], []
    for r in rows:
        L, ev = r["lines"], np.array(r["ev"][:15], int)
        neg = np.setdiff1d(rng.choice(len(L), min(NEG, len(L)), replace=False), r["ev"])
        err = np.array([i for i, l in enumerate(L) if logtext.ERR.search(l)], int)     # âm khó: dòng có từ khoá lỗi
        err = np.setdiff1d(err if len(err) <= 30 else rng.choice(err, 30, replace=False), r["ev"])
        idx = np.unique(np.concatenate([ev, neg, err])).astype(int)
        X.append(line_feats(L, idx))
        t = np.isin(idx, ev)
        y.append(t)
        w.append(np.where(t, 0.5 / max(t.sum(), 1), 0.5 / max((~t).sum(), 1)) * r.get("w", 1.0))
    X, y, w = sp.vstack(X), np.concatenate(y), np.concatenate(w)
    return SGDClassifier(loss="log_loss", alpha=1e-6, max_iter=20, tol=1e-4, random_state=0).fit(X, y, sample_weight=w / w.mean())


def report_lines(name: str, rows: list, fn) -> dict:
    h1 = h3 = h10 = cov = 0
    for r in rows:
        s, ev = fn(r["lines"]), set(r["ev"])
        o = [i for i in np.argsort(-s)[:10]]
        h1 += o[0] in ev
        h3 += bool(ev & set(o[:3]))
        h10 += bool(ev & set(o))
        cov += bool(ev & set(pick(r["lines"], s)))
    n = len(rows)
    res = {"top1": h1 / n, "top3": h3 / n, "top10": h10 / n, "trong phần chọn": cov / n}
    print(f"  {name:24s}", "  ".join(f"{k} {v:.3f}" for k, v in res.items()), flush=True)
    return res


def cmd_lines() -> None:
    ch = list(load("chunks.jsonl.gz"))
    tr, te = [r for r in ch if r["split"] == "train"], [r for r in ch if r["split"] == "test"]
    old = [r for r in load("old.jsonl.gz") if r["ev"] and len(r["lines"]) > 30]
    otr, ote = [r for r in old if r["fold"] != 0], [r for r in old if r["fold"] == 0][:800]
    rng.shuffle(otr)
    otr = otr[:6000]
    W = {"Travis": 3 * len(otr) / len(tr)}      # hai nguồn: Travis (log đầy đủ) nặng gấp 3 tổng trọng số của nguồn cũ; tự đặt
    print("học:", len(tr), "Travis +", len(otr), "cũ | đo:", len(te), "Travis,", len(ote), "cũ", flush=True)
    models = {"học Travis": fit_lines(tr), "học dữ liệu cũ": fit_lines(otr),
              "học cả hai": fit_lines([{**r, "w": W["Travis"]} for r in tr] + otr)}
    res = {}
    for title, rows in (("Travis, 40 repo chưa thấy", te), ("dữ liệu cũ, fold 0", ote)):
        print(f"\n{title} (n={len(rows)}; repo={len({r['repo'] for r in rows})})")
        for h in ("ngẫu nhiên", "đuôi log", "từ khoá, dòng đầu", "từ khoá, dòng cuối"):
            res[title, h] = report_lines(h, rows, lambda L: heur(L, h))
        for k, m in models.items():
            res[title, k] = report_lines(k, rows, lambda L: score_lines(m, L))
    for k, m in models.items():
        pickle.dump(m, open(OUT / f"lines_{k.replace(' ', '_')}.pkl", "wb"))
    (OUT / "lines.json").write_text(json.dumps({" | ".join(k): v for k, v in res.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
    big = sorted(te, key=lambda r: len(r["lines"]))[len(te) // 2]["lines"]
    t = time.time()
    score_lines(models["học cả hai"], big)
    print(f"\ntốc độ tầng 1: {len(big)} dòng trong {time.time() - t:.2f} giây")


def cmd_classify() -> None:
    lm = pickle.load(open(OUT / "lines_học_cả_hai.pkl", "rb"))
    views = {"toàn log": lambda L: range(len(L)), "đuôi log": lambda L: pick(L, heur(L, "đuôi log")),
             "từ khoá": lambda L: pick(L, heur(L, "từ khoá, dòng cuối")), "tầng 1": lambda L: pick(L, score_lines(lm, L))}
    old, test = list(load("old.jsonl.gz")), list(load("test.jsonl.gz"))
    y = np.array([r["leaf"] for r in old])
    fold = np.array([r["fold"] for r in old])
    tr, va = fold != 0, fold == 0
    preds, res = {r["id"]: {} for r in test}, {}
    for v, f in views.items():
        t = time.time()
        txt = lambda rows: [" \n ".join(mask(r["lines"][i]) for i in f(r["lines"])) for r in rows]
        a, b = txt(old), txt(test)
        vec = TfidfVectorizer(token_pattern=r"[A-Za-z][A-Za-z_]+", ngram_range=(1, 2), min_df=3, max_features=300_000, sublinear_tf=True)
        X = vec.fit_transform([a[i] for i in np.flatnonzero(tr)])
        clf = LogisticRegression(C=10, max_iter=300, class_weight="balanced").fit(X, y[tr])
        p = clf.predict(vec.transform([a[i] for i in np.flatnonzero(va)]))
        res[v] = {"acc": accuracy_score(y[va], p), "macroF1": f1_score(y[va], p, average="macro", zero_division=0)}
        P = clf.predict_proba(vec.transform(b))
        for r, q in zip(test, P):
            preds[r["id"]][v] = {"leaf": clf.classes_[q.argmax()], "p": round(float(q.max()), 4)}
        print(f"{v:10s} fold 0 (JVM, nhãn quy tắc): đúng {res[v]['acc']:.3f}, macro-F1 {res[v]['macroF1']:.3f} | {time.time() - t:.0f} giây", flush=True)
    for r in test:
        s = score_lines(lm, r["lines"])
        preds[r["id"]]["dòng"] = [int(i) + 1 for i in np.argsort(-s)[:10]]
    (OUT / "test_preds.json").write_text(json.dumps(preds, ensure_ascii=False), encoding="utf-8")
    (OUT / "classify.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("đoán trên tập kiểm tra:", Counter(v["tầng 1"]["leaf"] for v in preds.values()).most_common())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["lines", "classify"])
    OUT.mkdir(parents=True, exist_ok=True)
    {"lines": cmd_lines, "classify": cmd_classify}[ap.parse_args().cmd]()
