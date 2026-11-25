"""Dòng log mô hình chỉ ra (attention theo dòng, --line-attn, 5 dòng cao nhất lưu ở cột `lines`): mô hình chính C
so với mô hình phẳng A3b, fold 0/3/4 seed 0, test log đầy đủ (18/11/2026).

Đáp án = dòng nguyên nhân của mẫu nhận dạng (model.inputs.cause_line_ids, cùng nhãn dùng cho đầu dòng nguyên nhân);
so khớp theo nội dung dòng (bỏ khoảng trắng hai đầu). Chỉ tính run có ít nhất một dòng nguyên nhân trong phần log mô hình đọc.

    python scripts/analysis/compare_a3b_lines.py   # -> data/results/a3b/lines.csv
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
sys.path.insert(0, str(Path(__file__).parent))
from compare_a3b import NEW, REF  # noqa: E402
from project3.model.inputs import cause_line_ids  # noqa: E402

DATA = Path("data/kaggle_log_ds")
OUT = Path("data/results/a3b")


def main() -> None:
    runs = pd.read_parquet(DATA / "runs.parquet", columns=["run_id", "repository", "leaf", "key"]).set_index("run_id")
    rows = []
    for k in REF:
        P = {n: pd.read_parquet(f, columns=["test", "run_id", "pred", "lines"]).query("test == 'full'")
             .drop_duplicates("run_id").set_index("run_id") for n, f in (("C", REF[k]), ("A3b", NEW[k]))}
        ids = np.intersect1d(P["C"].index.values, P["A3b"].index.values)
        ch = pd.read_parquet(DATA / "chunks.parquet", filters=[("run_id", "in", ids.tolist())])
        for rid, g in ch.groupby("run_id"):
            leaf, key = runs.at[rid, "leaf"], runs.at[rid, "key"]
            gold = set()
            for t in g.text:
                ls = t.split("\n")
                gold |= {ls[i].strip() for i in cause_line_ids(ls, leaf, key or "")}
            gold.discard("")
            if not gold:
                continue
            r = dict(run_id=rid, fold=k, leaf=leaf, repo=runs.at[rid, "repository"])
            top = {}
            for n, p in P.items():
                v = p.at[rid, "lines"]
                L = [str(x[4]).strip() for x in (json.loads(v) if isinstance(v, str) else v)]
                top[n] = L
                r[f"{n}_top1"] = bool(L) and L[0] in gold
                r[f"{n}_top5"] = any(x in gold for x in L[:5])
                r[f"{n}_pred_ok"] = p.at[rid, "pred"] == leaf
            r["cùng_dòng_top1"] = bool(top["C"]) and bool(top["A3b"]) and top["C"][0] == top["A3b"][0]
            r["trùng_top5"] = len(set(top["C"][:5]) & set(top["A3b"][:5]))
            rows.append(r)
    d = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "lines.csv", index=False)
    cols = ["C_top1", "A3b_top1", "C_top5", "A3b_top5", "cùng_dòng_top1"]
    print("run có dòng nguyên nhân:", len(d), "| repo:", d.repo.nunique())
    print(d[cols + ["trùng_top5"]].mean().round(3).to_string())
    print("\ntheo lá (top-1):")
    print(d.groupby("leaf")[["C_top1", "A3b_top1", "C_top5", "A3b_top5"]].mean().assign(n=d.groupby("leaf").size())
          .round(3).to_string())
    print("\nC top-1 trúng mà A3b không:", int((d.C_top1 & ~d.A3b_top1).sum()),
          "| ngược lại:", int((~d.C_top1 & d.A3b_top1).sum()))
    # trung bình theo repo để tránh vài repo lớn chi phối
    print("\ntrung bình theo repo:", d.groupby("repo")[cols].mean().mean().round(3).to_dict())


if __name__ == "__main__":
    main()
