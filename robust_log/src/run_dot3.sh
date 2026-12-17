#!/bin/bash
# Local: tạo máy Colab (L4, hết thì T4), chạy 4 cách, tải kết quả từng cách về data/robust/dot3/, rồi tắt máy.
cd /d/projects/project3; export PYTHONUTF8=1 NO_COLOR=1 PYTHONIOENCODING=utf-8 MSYS_NO_PATHCONV=1
C=~/.local/bin/colab.exe; S=p3-dot3; O=data/robust/dot3; mkdir -p $O
for g in L4 T4 T4 T4; do $C new -s $S --gpu $g 2>&1 | tail -1 | cut -c1-120; $C sessions | grep -q "\[$S\]" && break; sleep 30; done
$C sessions | grep "\[$S\]" || { echo "KHÔNG LẤY ĐƯỢC MÁY"; exit 1; }
$C usage | head -2; date +%T
tar czf $O/dot3.tgz -C data/robust stage2 -C ../../robust_log/src train2.py
$C upload -s $S $O/dot3.tgz /content/dot3.tgz || { $C stop -s $S; exit 1; }
$C exec -s $S --timeout 0 -f robust_log/src/colab_dot3.py > $O/exec.log 2>&1 &
done_=0
for k in $(seq 1 200); do                       # tối đa 200 x 2 phút
  sleep 120
  for r in cu_s1 moi_s1 cu_s2 moi_s2; do
    [ -s $O/$r/XONG ] && continue
    $C ls -s $S /content/out/$r 2>/dev/null | grep -q XONG || continue
    mkdir -p $O/$r
    for f in pred.json model.pt; do $C download -s $S /content/out/$r/$f $O/$r/$f >/dev/null 2>&1; done
    $C download -s $S /content/$r.log $O/$r/log.txt >/dev/null 2>&1
    [ -s $O/$r/pred.json ] || echo "$r: không có pred.json"
    $C download -s $S /content/out/$r/XONG $O/$r/XONG >/dev/null 2>&1
    done_=$((done_+1)); echo "$(date +%T) đã tải $r"
  done
  [ $done_ -ge 4 ] && break
  [ $((k % 5)) -eq 0 ] && ! $C sessions 2>/dev/null | grep -q "\[$S\]" && { echo "MẤT MÁY lúc $(date +%T)"; break; }
done
$C stop -s $S; $C sessions; $C usage; tail -3 $O/exec.log
