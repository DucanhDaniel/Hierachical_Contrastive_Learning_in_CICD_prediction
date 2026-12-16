#!/usr/bin/env bash
# 09–10/12/2026 (chạy qua đêm): chờ dự đoán của mô hình cho 20 lỗi bổ sung (kernel Kaggle CPU hoặc GPU, bản nào xong
# trước) -> chạy agent 6 cách cho lỗi bổ sung -> chấm chung 6 bài cho cả bộ -> tổng hợp. Hết hạn mức gói Claude thì chờ.
cd /d/projects/project3
export PYTHONPATH=src PYTHONUTF8=1 PYTHONIOENCODING=utf-8
export KAGGLE_API_TOKEN=$(grep "^KAGGLE_API_TOKEN=" .env | cut -d= -f2- | tr -d '\r')
K="uvx --with six kaggle"; PY=.venv/Scripts/python.exe
log() { echo "[$(date '+%m-%d %H:%M')] $*"; }
log "bắt đầu"
while [ "$(ls data/results/bench/more/pred/*.json 2>/dev/null | wc -l)" -eq 0 ]; do
  alive=0
  for k in p3-bench-pred-cpu p3-bench-pred; do
    s=$($K kernels status ducanhpham2k5/$k 2>&1 | tail -1)
    echo "$s" | grep -qE "RUNNING|QUEUED" && alive=1
    if echo "$s" | grep -q COMPLETE; then
      rm -rf data/kaggle_bench_pred_out
      $K kernels output ducanhpham2k5/$k -p data/kaggle_bench_pred_out >/dev/null 2>&1
      mkdir -p data/results/bench/more/pred
      cp data/kaggle_bench_pred_out/pred/*.json data/results/bench/more/pred/ 2>/dev/null && log "dự đoán từ $k: $(ls data/results/bench/more/pred | wc -l) lỗi" && break
    fi
  done
  [ "$(ls data/results/bench/more/pred/*.json 2>/dev/null | wc -l)" -gt 0 ] && break
  [ $alive -eq 0 ] && { log "cả hai kernel dự đoán không chạy và không có kết quả, dừng"; exit 1; }
  sleep 120
done
for i in $(seq 1 16); do
  $PY scripts/analysis/bench_ablate.py run && $PY scripts/analysis/bench_ablate.py judge && break
  log "dừng giữa chừng (lần $i, thường do hết hạn mức gói Claude), chờ 30 phút"; sleep 1800
done
$PY scripts/analysis/bench_ablate.py score > data/results/bench/judge6_score.txt 2>&1
log "xong"; touch data/results/bench/OVERNIGHT_DONE
