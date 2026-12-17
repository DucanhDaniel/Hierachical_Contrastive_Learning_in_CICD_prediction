#!/bin/bash
# Chạy trên VPS: đọc token từ stdin vào biến môi trường của tiến trình (không ghi file), chạy crawl nền, ưu tiên thấp.
cd ~/project3-crawl || exit 1
if [ -f crawl.pid ] && kill -0 "$(cat crawl.pid)" 2>/dev/null; then echo "đang chạy rồi, pid $(cat crawl.pid)"; exit 0; fi
read -r GITHUB_ACCESS_TOKEN; export GITHUB_ACCESS_TOKEN PYTHONUTF8=1
setsid nohup nice -n 15 .venv/bin/python robust_log/src/crawl_github.py logs --hours "${1:-9}" >> data/robust/gh/logs.log 2>&1 < /dev/null &
echo $! > crawl.pid; echo "pid $!"
