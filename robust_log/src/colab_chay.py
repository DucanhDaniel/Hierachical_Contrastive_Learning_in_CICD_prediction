"""Trên máy Colab, chạy TÁCH khỏi kernel: lần lượt các lần huấn luyện trong viec.json, mỗi lần ghi out/<tên>/XONG."""
import json
import os
import subprocess

os.chdir("/content")
for name, extra in json.load(open("viec.json")):
    if os.path.exists(f"out/{name}/XONG"):
        continue
    os.makedirs(f"out/{name}", exist_ok=True)
    with open(f"{name}.log", "w") as f:
        rc = subprocess.run(["python", "-u", "train2.py", "--data", "stage2", "--out", f"out/{name}", "--epochs", "3", *extra], stdout=f, stderr=subprocess.STDOUT).returncode
    open(f"out/{name}/XONG", "w").write(str(rc))
