"""Kernel Kaggle (T4, 09/12/2026): mô hình của demo (phân loại C + dòng nguyên nhân CAUSED, 5 fold, repo đã có trong dữ
liệu -> mô hình của fold chưa thấy repo) dự đoán các lỗi bổ sung của bộ test agent (scripts/analysis/bench_more.py), thay cho
endpoint /predict_record trên Colab. Đầu ra /kaggle/working/pred/<case>.json = {o, agent_in} như bench/pred.
    kaggle kernels push -p scripts/kaggle/bench_pred
"""
import glob
import json
import os
import sys
import zipfile

g = lambda pat: glob.glob("/kaggle/input/**/" + pat, recursive=True)
demo = os.path.dirname([p for p in g("repo_fold.json")][0])
src = g("p3demo_code/src")
if not src:
    z = g("p3demo_code.zip")[0]
    zipfile.ZipFile(z).extractall("/kaggle/working/p3demo_code")
    src = ["/kaggle/working/p3demo_code/src"]
sys.path.insert(0, src[0])
w = os.path.dirname(g("C_s0_fold0.model_soft0.pt")[0])
cw = os.path.dirname(g("CAUSED_s0_fold0.model_soft0.pt")[0])
print("bundle", demo, "| code", src[0], "| weights", w, cw, flush=True)

from project3.demo.predict import Predictor, agent_input  # noqa: E402

p = Predictor(demo, w + "/C_s0_fold{fold}.model_soft0.pt", cause_weights=cw + "/CAUSED_s0_fold{fold}.model_soft0.pt")
os.makedirs("/kaggle/working/pred", exist_ok=True)
recs = [f for f in g("*.json") if "p3-bench-more" in f]
if not recs:  # dataset tải lên ở dạng recs.zip có khi không được giải nén
    for z in [f for f in g("*.zip") if "p3-bench-more" in f]:
        zipfile.ZipFile(z).extractall("/kaggle/working/recs_in")
    recs = glob.glob("/kaggle/working/recs_in/**/*.json", recursive=True)
print(len(recs), "bản ghi", flush=True)
for f in sorted(recs):
    case = os.path.basename(f)[:-5]
    rec = json.load(open(f, encoding="utf-8"))["rec"]
    try:
        o = p.predict(rec)
    except Exception as e:  # noqa: BLE001
        print(case, "LỖI", type(e).__name__, e, flush=True)
        continue
    slim = {k: v for k, v in o.items() if k != "chunks"}
    json.dump({"o": slim, "agent_in": agent_input(o)}, open(f"/kaggle/working/pred/{case}.json", "w", encoding="utf-8"),
              ensure_ascii=False, default=str)
    print(case, (o.get("pred") or {}).get("leaf"), o.get("error", ""), o.get("seconds"), flush=True)
