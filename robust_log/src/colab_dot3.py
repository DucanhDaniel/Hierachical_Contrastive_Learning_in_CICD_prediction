"""Chạy trong kernel Colab: bản cũ (cu) và bản có nhãn từ tên bước (moi), seed 1 và 2, giữ kernel bận để máy không bị thu hồi, tự trả máy khi xong.

Local tải kết quả về (run_dot3.sh) rồi tạo /content/DA_TAI; không thấy thì 60 phút sau vẫn trả máy.
"""
import os
import subprocess
import time

os.chdir("/content")
subprocess.run(["tar", "xzf", "dot3.tgz"], check=True)
RUNS = [(f"{n}_s{s}", ["--head", "match", "--seed", str(s), *x]) for s in (1, 2) for n, x in (("cu", []), ("moi", ["--weak", "3"]))]
try:
    for name, extra in RUNS:
        if os.path.exists(f"out/{name}/XONG"):
            continue
        t = time.time()
        with open(f"{name}.log", "w") as f:
            p = subprocess.Popen(["python", "-u", "train2.py", "--data", "stage2", "--out", f"out/{name}", "--epochs", "3", *extra],
                                 stdout=f, stderr=subprocess.STDOUT)
            while p.poll() is None:
                time.sleep(60)
                last = [l for l in open(f"{name}.log", errors="replace").read().splitlines() if "ep" in l or "Error" in l][-1:]
                print(time.strftime("%H:%M"), name, f"{(time.time() - t) / 60:.0f} phút", *last, flush=True)
        os.makedirs(f"out/{name}", exist_ok=True)
        open(f"out/{name}/XONG", "w").write(str(p.returncode))
        print("KET_THUC", name, p.returncode, f"{(time.time() - t) / 60:.1f} phút", flush=True)
    print("TAT_CA_XONG", flush=True)
    for _ in range(120):
        if os.path.exists("DA_TAI"):
            break
        time.sleep(30)
finally:
    from google.colab import runtime
    runtime.unassign()
