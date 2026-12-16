#!/usr/bin/env bash
# 09/12/2026: chạy agent cho bench_ablate (L, D trên 45 lỗi cũ; đủ 6 cách cho lỗi bổ sung khi đã có dự đoán), rồi chấm.
cd /d/projects/project3
export PYTHONPATH=src PYTHONUTF8=1 PYTHONIOENCODING=utf-8
PY=.venv/Scripts/python.exe
echo "== bắt đầu $(date)"
$PY scripts/analysis/bench_ablate.py run || { echo "run dừng $(date)"; exit 1; }
if [ "$1" = "judge" ]; then
  $PY scripts/analysis/bench_ablate.py judge || { echo "judge dừng $(date)"; exit 1; }
  $PY scripts/analysis/bench_ablate.py score
fi
echo "== xong $(date)"
