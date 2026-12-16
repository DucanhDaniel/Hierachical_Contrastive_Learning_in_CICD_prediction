"""Kernel Kaggle (T4, 09/12): như p3-stream-gate nhưng --gate-test (mô hình cũ trên test tháng 10) — dự đoán val tháng mới nhất của từng mô hình đã lưu bởi kernel p3-stream
(project3.model.stream --gate, 03/12/2026). Đầu vào: output của p3-stream (kernel_sources) + p3-log-data + p3-stream-data.
Đầu ra /kaggle/working/gate/gate_<bước>_<tháng>.preds.parquet. Phân tích ở máy local.
    kaggle kernels push -p scripts/kaggle/stream_gate
"""
import glob
import os
import subprocess
import sys

src = os.path.dirname(glob.glob("/kaggle/input/**/label_tree.json", recursive=True)[0])
extra = os.path.dirname(glob.glob("/kaggle/input/**/months.parquet", recursive=True)[0])
code = sorted(glob.glob(os.path.join(extra, "project3_code.pyz*")))[0]
weights = os.path.dirname([p for p in glob.glob("/kaggle/input/**/S.model_soft0.pt", recursive=True)
                           if "smoke" not in p][0])  # output p3-stream có cả weight của lần chạy thử smoke_*
print("data", src, "| months", extra, "| code", code, "| weights", weights, flush=True)
env = {**os.environ, "PYTHONPATH": code, "PYTHONIOENCODING": "utf-8"}
cmd = [sys.executable, "-m", "project3.model.stream", "--data", src, "--months", os.path.join(extra, "months.parquet"),
       "--out-dir", "/kaggle/working/gate", "--gate", weights, "--gate-test"]
print("$", " ".join(cmd), flush=True)
sys.exit(subprocess.run(cmd, env=env).returncode)
