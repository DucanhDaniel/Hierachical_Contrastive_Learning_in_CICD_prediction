"""Kernel Kaggle (2 x T4): học liên tục theo tháng, mô hình chính cấu hình C (project3.model.stream, 03/12/2026).

Dataset: ducanhpham2k5/p3-log-data (gói dữ liệu) + ducanhpham2k5/p3-stream-data (months.parquet, project3_code.pyz mới).
Smoke test cả hai chuỗi trên GPU 0 (vài chục run, 3 bước), lỗi thì dừng; rồi chạy chuỗi `base` trên GPU 0 và `cumul`
trên GPU 1 song song. Đầu ra /kaggle/working/stream/: summary.json, <bước>.preds.parquet, <bước>.model_soft0.pt, log.
    kaggle kernels push -p scripts/kaggle/stream
"""
import glob
import os
import subprocess
import sys
import time

T0 = time.time()
src = os.path.dirname(glob.glob("/kaggle/input/**/label_tree.json", recursive=True)[0])
extra = os.path.dirname(glob.glob("/kaggle/input/**/months.parquet", recursive=True)[0])
code = sorted(glob.glob(os.path.join(extra, "project3_code.pyz*")))[0]
work = "/kaggle/working"
print("data", src, "| months", extra, "| code", code, flush=True)
subprocess.run(["nvidia-smi"], check=False)


def cmd(chain, out, smoke=False):
    return [sys.executable, "-m", "project3.model.stream", "--data", src, "--months", os.path.join(extra, "months.parquet"),
            "--chain", chain, "--out-dir", out] + (["--smoke"] if smoke else [])


def env(gpu):
    return {**os.environ, "PYTHONPATH": code, "PYTHONIOENCODING": "utf-8", "CUDA_VISIBLE_DEVICES": str(gpu)}


for chain in ("base", "cumul"):
    c = cmd(chain, os.path.join(work, f"smoke_{chain}"), smoke=True)
    print("$ [smoke]", " ".join(c), flush=True)
    if subprocess.run(c, env=env(0)).returncode != 0:
        sys.exit(f"smoke {chain} lỗi, dừng để không tốn GPU")
print(f"smoke xong sau {(time.time() - T0) / 60:.1f} phút", flush=True)

out = os.path.join(work, "stream")
os.makedirs(out, exist_ok=True)
procs = {}
for gpu, chain in enumerate(("base", "cumul")):
    log = open(os.path.join(out, f"{chain}.log"), "w", encoding="utf-8")
    procs[chain] = (subprocess.Popen(cmd(chain, out), env=env(gpu), stdout=log, stderr=subprocess.STDOUT), log)
    print(f"$ [GPU {gpu}] {chain}", flush=True)
while any(p.poll() is None for p, _ in procs.values()):
    time.sleep(300)
    print(f"... {(time.time() - T0) / 3600:.2f} giờ", flush=True)
for chain, (p, log) in procs.items():
    log.close()
    print(f"===== {chain} (mã thoát {p.returncode}) =====", flush=True)
    print(open(os.path.join(out, f"{chain}.log"), encoding="utf-8").read()[-20000:], flush=True)
print(f"xong sau {(time.time() - T0) / 3600:.2f} giờ", flush=True)
