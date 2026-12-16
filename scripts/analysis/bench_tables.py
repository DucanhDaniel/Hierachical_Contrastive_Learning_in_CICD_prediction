"""Bảng cho báo cáo tuần 12 mục 1 từ data/results/bench/agent_scores_judge6.csv (bench_ablate.py score).
-> data/results/bench/tables_judge6.md: bảng chung 6 cách, theo loại lỗi, theo nguồn, ghi chú đúng/sai từng lỗi.

    python scripts/analysis/bench_tables.py
"""
import sys
from pathlib import Path

import pandas as pd

OUT = Path("data/results/bench")
NAME = {"A": "A. Log đầy đủ", "E": "E. Đoạn mô hình chọn (đề xuất)", "G": "G. 5 dòng lỗi cuối (đối chứng)",
        "H": "H. Baseline LogDx-CI (grep + tail)", "L": "L. E bỏ nhãn mô hình", "D": "D. E bỏ diff PR"}
SHORT = {"correct": "đúng", "partially_correct": "một phần", "wrong": "sai"}


def k(x: float) -> str:
    return f"{x / 1000:.0f}k"


def main() -> None:
    d = pd.read_csv(OUT / "agent_scores_judge6.csv")
    d = d[d.judge.notna()]
    d["loai"] = d.leaf_rule.fillna(d.leaf_model)
    n = d.case.nunique()
    md = [f"# Bảng tuần 12 (tự sinh) — {n} lỗi đã chấm đủ 6 cách", ""]
    md += ["## Bảng chung", "", "| Cách | Đúng | Một phần | Sai | File đúng top-1 | Token TB | Token trung vị | Thời gian TB |",
           "|---|---|---|---|---|---|---|---|"]
    for c in "AEGHLD":
        g = d[d.cond == c]
        vc = g.judge.value_counts()
        md.append(f"| {NAME[c]} | {vc.get('correct', 0)} | {vc.get('partially_correct', 0)} | {vc.get('wrong', 0)} | "
                  f"{g.top1.mean():.2f} | {k(g.in_tok.mean())} | {k(g.in_tok.median())} | {g.seconds.mean():.0f} s |")
    w = d.pivot_table(index="case", columns="cond", values="judge", aggfunc="first").eq("correct")
    md += ["", "Cặp (số lỗi cách trước đúng mà cách sau không | ngược lại):"]
    for x, y in [("A", "E"), ("H", "E"), ("E", "L"), ("E", "D"), ("E", "G")]:
        md.append(f"- {x} vs {y}: {(w[x] & ~w[y]).sum()} | {(w[y] & ~w[x]).sum()}")
    for src in sorted(d.src.unique()):
        g = d[d.src == src]
        md.append(f"- Nguồn {src} ({g.case.nunique()} lỗi): đúng " +
                  ", ".join(f"{c} {(g[g.cond == c].judge == 'correct').sum()}" for c in "AEGHLD"))
    md += ["", "## Theo loại lỗi (số lỗi nguyên nhân đúng / số lỗi)", "",
           "| Loại lỗi | Số lỗi | " + " | ".join("AEGHLD") + " | Token E / A |", "|---|---|" + "---|" * 7]
    for loai, g in sorted(d.groupby("loai"), key=lambda x: -x[1].case.nunique()):
        m = g.case.nunique()
        cells = [f"{(g[g.cond == c].judge == 'correct').sum()}/{m}" for c in "AEGHLD"]
        ratio = g[g.cond == "E"].in_tok.mean() / max(g[g.cond == "A"].in_tok.mean(), 1)
        md.append(f"| {loai} | {m} | " + " | ".join(cells) + f" | {ratio:.2f} |")
    kind = d.drop_duplicates("case").groupby("loai").kind.value_counts().unstack(fill_value=0)
    md += ["", "Bộ chấm phân loại lỗi (do code/cấu hình build hay do hạ tầng), theo loại lỗi:", "",
           kind.to_markdown() if hasattr(kind, "to_markdown") else kind.to_string()]
    md += ["", "## Ghi chú từng lỗi (A, E và H; bộ chấm giải thích)", "",
           "| Lỗi | Loại | A | E | H | Ghi chú của bộ chấm cho E |", "|---|---|---|---|---|---|"]
    for case, g in d.groupby("case"):
        v = g.set_index("cond")
        note = str(v.reason.get("E", "")).replace("|", "/").replace("\n", " ")
        md.append(f"| {case} | {v.loai.iloc[0]} | " + " | ".join(SHORT.get(v.judge.get(c), "?") for c in "AEH") +
                  f" | {note} |")
    (OUT / "tables_judge6.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:40]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
