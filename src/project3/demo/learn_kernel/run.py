"""Kernel Kaggle (T4, 09/12/2026): một lần cập nhật mô hình của bot (project3.model.update).
Dataset p3-learn-new (do workflow ci-learn hoặc tay tạo): new/ (gói run mới, demo.learn pack), project3_code.pyz, norm.json,
và model_soft0.pt nếu mô hình đang dùng không phải bản gốc (không có thì dùng C_s0_fold3 trong p3-c-weights).
Đầu ra /kaggle/working/update: model_soft0.pt, report.json, old/new.preds.parquet.
    kaggle kernels push -p src/project3/demo/learn_kernel (workflow ci-learn.yml cũng đẩy từ đây)
"""
import glob
import os
import subprocess
import sys

g = lambda pat: sorted(glob.glob("/kaggle/input/**/" + pat, recursive=True))
base = os.path.dirname(next(p for p in g("label_tree.json") if "p3-log-data" in p))
new = [os.path.dirname(p) for p in g("runs.parquet") if "p3-learn-new" in p]
if not new:  # thư mục con tải lên bằng --dir-mode zip có khi không được Kaggle giải nén
    import zipfile
    for z in [p for p in g("*.zip") if "p3-learn-new" in p]:
        zipfile.ZipFile(z).extractall("/kaggle/working/learn_new/" + os.path.basename(z)[:-4])
    new = [os.path.dirname(p) for p in glob.glob("/kaggle/working/learn_new/**/runs.parquet", recursive=True)]
new = new[0]
months = next(p for p in g("months.parquet") if "p3-stream-data" in p)
code = next(p for p in g("project3_code.pyz*") if "p3-learn-new" in p)
norm = next(p for p in g("norm.json") if "p3-learn-new" in p)
cur = [p for p in g("model_soft0.pt") if "p3-learn-new" in p] or g("C_s0_fold3.model_soft0.pt")
print("base", base, "| new", new, "| weights", cur[0], flush=True)
env = {**os.environ, "PYTHONPATH": code, "PYTHONIOENCODING": "utf-8"}
cmd = [sys.executable, "-m", "project3.model.update", "--base", base, "--new", new, "--months", months,
       "--weights", cur[0], "--norm", norm, "--out", "/kaggle/working/update"] + \
      (["--smoke"] if os.environ.get("P3_SMOKE") else [])
print("$", " ".join(cmd), flush=True)
rc = subprocess.run(cmd, env=env).returncode
# mã lần chạy của workflow (tag.txt trong p3-learn-new) -> đầu ra, để workflow biết kernel đã học đúng phiên bản dataset
tag = [p for p in g("tag.txt") if "p3-learn-new" in p]
os.makedirs("/kaggle/working/update", exist_ok=True)
open("/kaggle/working/update/tag.txt", "w").write(open(tag[0]).read().strip() if tag else "")
sys.exit(rc)
