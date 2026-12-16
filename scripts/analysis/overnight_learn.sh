#!/usr/bin/env bash
# 09–10/12/2026 (chạy qua đêm): thử trọn vòng học lại với run lỗi tháng 11 của 4 repo (data/learn_demo/collect.sh):
# đóng gói -> dataset Kaggle p3-learn-new -> kernel p3-learn (GPU) -> tải kết quả -> nội dung PR (không mở PR thật).
cd /d/projects/project3
export PYTHONPATH=src PYTHONUTF8=1 PYTHONIOENCODING=utf-8
export KAGGLE_API_TOKEN=$(grep "^KAGGLE_API_TOKEN=" .env | cut -d= -f2- | tr -d '\r')
K="uvx --with six kaggle"; PY=.venv/Scripts/python.exe; D=data/learn_demo/kaggle_ds
log() { echo "[$(date '+%m-%d %H:%M')] $*"; }
log "chờ thu dữ liệu"
until grep -q "== xong" data/logs/learn_collect.log; do sleep 60; done
rm -rf $D; mkdir -p $D
$PY -m project3.demo.learn pack --recs data/learn_demo/recs --out $D/new
$PY -c "from project3.model.pack import bundle_code; print(bundle_code('$D'))"
cp data/demo_bundle/norm.json $D/
echo '{"title": "p3-learn-new", "id": "ducanhpham2k5/p3-learn-new", "licenses": [{"name": "other"}]}' > $D/dataset-metadata.json
W=$(cygpath -w "$(pwd)/$D")
$K datasets create -p "$W" --dir-mode zip 2>&1 | tail -1 || true
$K datasets version -p "$W" --dir-mode zip -m "tháng 11, 4 repo" 2>&1 | tail -1 || true
for i in $(seq 1 30); do [ "$($K datasets status ducanhpham2k5/p3-learn-new 2>&1 | tail -1)" = "ready" ] && break; sleep 20; done
$K kernels push -p "$(cygpath -w "$(pwd)/src/project3/demo/learn_kernel")" 2>&1 | tail -1
sleep 120
while true; do
  s=$($K kernels status ducanhpham2k5/p3-learn 2>&1 | tail -1)
  echo "$s" | grep -qE "RUNNING|QUEUED" || break
  sleep 180
done
log "kernel: $s"
rm -rf data/learn_demo/out; $K kernels output ducanhpham2k5/p3-learn -p data/learn_demo/out >/dev/null 2>&1
if [ -f data/learn_demo/out/update/report.json ]; then
  $PY -m project3.demo.learn render --report data/learn_demo/out/update/report.json --out data/learn_demo/pr_nov.md
  log "đã có báo cáo data/learn_demo/pr_nov.md"
fi
log "xong"; touch data/learn_demo/OVERNIGHT_DONE
