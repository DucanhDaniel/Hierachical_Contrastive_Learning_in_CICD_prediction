#!/bin/bash
# Chạy ở máy local (Git Bash): kéo log mới từ VPS về data/robust/gh theo lô nhỏ (đường truyền chậm, ~45 KB/s).
# File giải nén vào thư mục tạm, kiểm tra gzip rồi mới chuyển vào logs/; ngắt lúc nào cũng được, chạy lại sẽ tiếp tục.
set -o pipefail
cd "$(dirname "$0")/../.." || exit 1; G=data/robust/gh; IN=$G/incoming; B=${1:-60}
IP=$(grep '^VPS_IP=' .env | cut -d= -f2- | tr -d '\r"'); U=$(grep '^VPS_USERNAME=' .env | cut -d= -f2- | tr -d '\r"')
S="ssh -q -i $HOME/.ssh/project3_vps_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 $U@$IP"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; mkdir -p $IN
$S -n 'cat ~/project3-crawl/data/robust/gh/jobs.jsonl' > "$T/jobs" && $S -n 'cat ~/project3-crawl/data/robust/gh/done_repos.txt' > "$T/done" || { echo "không nối được VPS"; exit 1; }
merge() { .venv/Scripts/python.exe -X utf8 - "$(cygpath -w "$T")" <<'P'
import gzip, json, pathlib, sys
g, t = pathlib.Path("data/robust/gh"), pathlib.Path(sys.argv[1])
bad = 0
for p in (g/"incoming").glob("*.gz"):
    try: gzip.decompress(p.read_bytes()); p.replace(g/"logs"/p.name)
    except (EOFError, OSError): bad += 1; p.unlink()
have = {json.loads(l)["id"] for l in (g/"jobs.jsonl").open(encoding="utf-8")}
new = [l for l in (t/"jobs").read_text(encoding="utf-8").splitlines() if l.endswith("}") and (r := json.loads(l))["id"] not in have
       and (g.parent/r["file"]).exists()]
with (g/"jobs.jsonl").open("a", encoding="utf-8", newline="\n") as f: f.writelines(l+"\n" for l in new)
done = set((g/"done_repos.txt").read_text(encoding="utf-8").split()); add = [x for x in (t/"done").read_text(encoding="utf-8").split() if x not in done]
with (g/"done_repos.txt").open("a", encoding="utf-8", newline="\n") as f: f.writelines(x+"\n" for x in add)
print(f"+{len(new)} log (hỏng {bad}), tổng {len(have)+len(new)}", flush=True)
P
}
grep -oE '"file": "gh/logs/[0-9]+\.txt\.gz"' "$T/jobs" | cut -d/ -f3 | tr -d '"' | sort > "$T/want"
ls $G/logs | sort | comm -23 "$T/want" - > "$T/get"; echo "cần kéo $(wc -l < "$T/get")"
split -l "$B" "$T/get" "$T/b."
for b in "$T"/b.*; do
  [ -f "$b" ] || continue
  timeout 400 $S -n "cd ~/project3-crawl/data/robust/gh/logs && tar cf - $(tr '\n' ' ' < "$b")" | tar xf - -C $IN 2>/dev/null
  merge
done
merge
$S -n 'tail -1 ~/project3-crawl/data/robust/gh/logs.log; cd ~/project3-crawl; kill -0 $(cat crawl.pid) 2>/dev/null && echo "VPS: đang chạy" || echo "VPS: đã dừng"'
