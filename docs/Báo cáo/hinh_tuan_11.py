"""Hình báo cáo tuần 11 (docs/Báo cáo/hinh/).
  hoc-lien-tuc.png              TF-IDF: độ chính xác theo tháng, 4 cách chọn dữ liệu huấn luyện (data/results/drift)
  mo-hinh-chinh-theo-thang.png  mô hình chính: 4 cách cập nhật (data/results/stream_kaggle/stream/ci.json, tạo bằng
                                `python -m project3.model.stream --analyze data/results/stream_kaggle/stream`)
  quen-va-thoi-gian.png         mô hình chính: tháng 7 giữ riêng sau mỗi lần cập nhật + phút GPU (ci.json, base.log, cumul.log)
  tfidf-va-mo-hinh-chinh.png    học một lần: tháng 8 -> tháng 10, TF-IDF và mô hình chính

    uv run --with matplotlib python "docs/Báo cáo/hinh_tuan_11.py"
"""
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
R = json.loads((ROOT / "data/results/drift/results.json").read_text(encoding="utf-8"))["results"]
OUT = Path(__file__).resolve().parent / "hinh" / "hoc-lien-tuc.png"

SERIES = [  # (khoá, nhãn, màu, marker) — màu theo thứ tự cố định, đã chạy bộ kiểm tra bảng màu
    ("static", "Chỉ tháng 7 (học một lần)", "#257de0", "o"),
    ("recent_eq", "Tháng liền trước, cùng cỡ 11,4k run", "#f47230", "s"),
    ("recent", "Toàn bộ tháng liền trước", "#00b894", "^"),
    ("cumul", "Mọi tháng đã qua", "#f2a600", "D"),
]
MONTHS = ["08", "09", "10"]


def acc(month, key, test):
    k = f"{month}|{test}|{key}"
    if k not in R:  # tháng 8: mọi cách đều chỉ có tháng 7
        k = f"{month}|{test}|static"
    return R[k]["acc_l3"] * 100


plt.rcParams.update({"font.family": "Arial", "font.size": 10})
fig, axes = plt.subplots(1, 2, figsize=(9.2, 3.6), sharey=True)
for ax, (test, title) in zip(axes, [("full", "Log đầy đủ"), ("masked", "Log đã che dòng bằng chứng")]):
    for key, label, color, mk in SERIES:
        y = [acc(m, key, test) for m in MONTHS]
        ax.plot(range(3), y, color=color, lw=2, marker=mk, ms=7, mec="white", mew=1.5, label=label, zorder=3)
        ax.annotate(f"{y[-1]:.1f}".replace(".", ","), (2, y[-1]), xytext=(8, 0), textcoords="offset points",
                    va="center", fontsize=9, color="#191919")
    ax.set_title(title, fontsize=10.5, color="#191919", loc="left")
    ax.set_xticks(range(3), ["Tháng 8", "Tháng 9", "Tháng 10"])
    ax.set_xlim(-0.2, 2.45)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#bfbfbf")
    ax.tick_params(colors="#666666", length=0)
axes[0].set_ylabel("Độ chính xác ở lá (%)", color="#666666")
axes[0].set_ylim(78, 94)
fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=4, frameon=False, fontsize=8.5,
           bbox_to_anchor=(0.5, -0.01))
fig.tight_layout(rect=(0, 0.08, 1, 1))
OUT.parent.mkdir(exist_ok=True)
fig.savefig(OUT, dpi=200)
print(OUT)
plt.close(fig)

# ---------------------------------------------------------------- mô hình chính (Kaggle T4, 03/12/2026)
D = ROOT / "data/results/stream_kaggle/stream"
CI = json.loads((D / "ci.json").read_text(encoding="utf-8"))
HINH = OUT.parent
METHODS = [  # (nhãn, màu, marker, bước cập nhật cuối tháng 8, cuối tháng 9) — cùng màu với hình TF-IDF cho cùng ý
    ("Học một lần (tháng 7)", "#257de0", "o", "S", "S"),
    ("Học tiếp, chỉ dữ liệu mới", "#f47230", "s", "F8", "F9"),
    ("Học tiếp + bộ đệm 10%", "#00b894", "^", "R8", "R9"),
    ("Huấn luyện lại từ đầu", "#f2a600", "D", "C9", "C10"),
]


def fmt(v):
    return f"{v:.1f}".replace(".", ",")


def style(ax):
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color("#bfbfbf")
    ax.tick_params(colors="#666666", length=0)


def end_labels(ax, x, items, gap):
    """Nhãn ở đầu phải các đường; nhãn gần nhau được đẩy ra cho khỏi chồng."""
    items = sorted(items)
    pos = [y for y, _ in items]
    for i in range(1, len(pos)):
        pos[i] = max(pos[i], pos[i - 1] + gap)
    for (y, text), yp in zip(items, pos):
        ax.annotate(text, (x, y), xytext=(x + 0.1, yp), textcoords="data", va="center", fontsize=9, color="#191919")


def ci_bars(ax, x, v, color):
    ax.errorbar(x, [a for a, _, _ in v], yerr=[[a - lo for a, lo, _ in v], [hi - a for a, _, hi in v]], fmt="none",
                ecolor=color, elinewidth=1, alpha=0.55, zorder=2)


fig, axes = plt.subplots(1, 2, figsize=(9.2, 3.7), sharey=True)
for ax, (test, title) in zip(axes, [("full", "Log đầy đủ"), ("masked", "Log đã che dòng bằng chứng")]):
    ends = []
    for j, (label, color, mk, s8, s9) in enumerate(METHODS):
        v = [CI[f"S|test08|{test}"], CI[f"{s8}|test09|{test}"], CI[f"{s9}|test10|{test}"]]
        x = [i + (j - 1.5) * 0.06 for i in range(3)]
        ci_bars(ax, x, v, color)
        ax.plot(x, [a for a, _, _ in v], color=color, lw=2, marker=mk, ms=7, mec="white", mew=1.5, label=label, zorder=3)
        ends.append((v[-1][0], fmt(v[-1][0])))
    end_labels(ax, 2.09, ends, 1.3)
    ax.set_title(title, fontsize=10.5, color="#191919", loc="left")
    ax.set_xticks(range(3), ["Tháng 8", "Tháng 9", "Tháng 10"])
    ax.set_xlim(-0.25, 2.55)
    style(ax)
axes[0].set_ylabel("Độ chính xác ở lá (%)", color="#666666")
axes[0].set_ylim(76, 100)
fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=4, frameon=False, fontsize=8.5,
           bbox_to_anchor=(0.5, -0.01))
fig.tight_layout(rect=(0, 0.08, 1, 1))
fig.savefig(HINH / "mo-hinh-chinh-theo-thang.png", dpi=200)
plt.close(fig)

# phút GPU mỗi bước, từ mốc thời gian "== <bước>: ... (Ns)" và "xong chuỗi ... sau H giờ" trong log của kernel
minutes = {}
for log in ("base.log", "cumul.log"):
    t = (D / log).read_text(encoding="utf-8")
    marks = [(n, int(s)) for n, s in re.findall(r"^== (\w+): .*\((\d+)s\)$", t, re.M)]
    marks.append((None, float(re.search(r"xong chuỗi \w+ sau ([\d.]+) giờ", t)[1]) * 3600))
    for (name, a), (_, b) in zip(marks, marks[1:]):
        minutes[name] = (b - a) / 60

fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.2, 3.5))
for ax in (a1, a2):
    ends = []
    for j, (label, color, mk, s8, s9) in enumerate(METHODS[1:], start=1):
        x = [i + (j - 2) * 0.05 for i in range(2)]
        if ax is a1:
            v = [CI[f"{s}|probe|full"] for s in (s8, s9)]
            ci_bars(ax, x, v, color)
            y = [a for a, _, _ in v]
        else:
            y = [minutes[s8], minutes[s9]]
        ax.plot(x, y, color=color, lw=2, marker=mk, ms=7, mec="white", mew=1.5, label=label, zorder=3)
        ends.append((y[-1], fmt(y[-1]) if ax is a1 else f"{y[-1]:.0f}"))
    ref = CI["S|probe|full"][0] if ax is a1 else minutes["S"]
    ax.axhline(ref, color="#257de0", lw=1.5, ls="--", zorder=1, label="Học một lần (tháng 7)")
    ax.annotate("học một lần: " + (fmt(ref) if ax is a1 else f"{ref:.0f}"), (1.42, ref), xytext=(0, -4),
                textcoords="offset points", ha="right", va="top", fontsize=8.5, color="#666666")
    end_labels(ax, 1.05, ends, 0.55 if ax is a1 else 11)
    ax.set_xticks([0, 1], ["Cuối tháng 8", "Cuối tháng 9"])
    ax.set_xlim(-0.25, 1.45)
    style(ax)
a1.set_title("Tháng 7 giữ riêng (đo quên), log đầy đủ", fontsize=10.5, color="#191919", loc="left")
a1.set_ylabel("Độ chính xác ở lá (%)", color="#666666")
a1.set_ylim(92, 100)
a2.set_title("Thời gian mỗi lần cập nhật (GPU T4)", fontsize=10.5, color="#191919", loc="left")
a2.set_ylabel("Phút", color="#666666")
a2.set_ylim(0, 170)
h, lab = a1.get_legend_handles_labels()
idx = [lab.index(m[0]) for m in METHODS]
fig.legend([h[i] for i in idx], [lab[i] for i in idx], loc="lower center", ncol=4, frameon=False, fontsize=8.5,
           bbox_to_anchor=(0.5, -0.01))
fig.tight_layout(rect=(0, 0.08, 1, 1))
fig.savefig(HINH / "quen-va-thoi-gian.png", dpi=200)
plt.close(fig)

# học một lần: tháng 8 -> tháng 10, cùng 4.000 run test mỗi tháng, log đầy đủ
SLOPE = [  # (nhãn, màu, kiểu nét, tháng 8, tháng 10)
    ("TF-IDF, 30.000 ký tự cuối log", "#f47230", "-", 91.0, 83.5),  # drift.py chấm trên tập test của stream (03/12)
    ("TF-IDF, đúng đầu vào của mô hình chính", "#f47230", "--", 92.2, 84.8),  # drift.py --input model, cùng tập test
    ("Mô hình chính (Kaggle T4)", "#257de0", "-", CI["S|test08|full"][0], CI["S|test10|full"][0]),
    ("Mô hình chính (Colab L4, lần chạy khác)", "#257de0", "--", 89.7, 89.1),  # summary.json trên Colab
]
fig, ax = plt.subplots(figsize=(8.2, 3.6))
ends = []
for label, color, ls, a, b in SLOPE:
    ax.plot([0, 1], [a, b], color=color, lw=2, ls=ls, marker="o", ms=7, mec="white", mew=1.5, zorder=3)
    ends.append((b, f"{fmt(b)}  {label} ({'−' if b < a else '+'}{fmt(abs(b - a))})"))
end_labels(ax, 0.95, ends, 1.0)
starts = sorted((a, i) for i, (_, _, _, a, _) in enumerate(SLOPE))
pos = [a for a, _ in starts]
for i in range(1, len(pos)):
    pos[i] = max(pos[i], pos[i - 1] + 0.45)
for (a, _), yp in zip(starts, pos):
    ax.annotate(fmt(a), (0, a), xytext=(-0.05, yp), textcoords="data", ha="right", va="center", fontsize=9,
                color="#191919")
ax.set_xticks([0, 1], ["Tháng 8", "Tháng 10"])
ax.set_xlim(-0.25, 2.35)
ax.set_ylim(82, 94)
ax.set_ylabel("Độ chính xác ở lá (%)", color="#666666")
style(ax)
fig.tight_layout()
fig.savefig(HINH / "tfidf-va-mo-hinh-chinh.png", dpi=200)
plt.close(fig)
print("xong 3 hình mô hình chính")
