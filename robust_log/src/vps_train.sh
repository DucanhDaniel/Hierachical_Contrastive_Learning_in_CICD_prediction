#!/bin/bash
# VPS: chạy trọn một đợt huấn luyện trên Colab, không cần máy cá nhân.
#   bash vps_train.sh <đợt> <viec.json> [gpu=T4] [số lần được tạo lại máy=1]
# Cần data/robust/<đợt>/goi.tgz (stage2/ + train2.py). Kết quả: data/robust/<đợt>/<tên>/{pred.json,model.pt,log.txt,XONG}.
# Colab thu hồi máy khi không còn ai kết nối (~20 phút), nên cứ 2 phút gọi một lệnh ngắn vào kernel.
cd ~/project3-train; . colab/env.sh; D=$1; V=$2; G=${3:-T4}; LAI=${4:-1}; S=p3-$D; O=data/robust/$D
now() { TZ=Asia/Ho_Chi_Minh date "+%H:%M:%S"; }
TEN=$(python3 -c "import json,sys;print(*[x[0] for x in json.load(open(sys.argv[1]))])" $V)
con() { for r in $TEN; do [ -s $O/$r/XONG ] || echo $r; done; }
cat > colab/$D-bat.py <<'X'
import glob, os, subprocess
os.chdir("/content")
if not os.path.exists("stage2"):
    with open("goi.tgz", "wb") as f:
        for p in sorted(glob.glob("goi.p*")):
            f.write(open(p, "rb").read())
    subprocess.run(["tar", "xzf", "goi.tgz"], check=True)
if subprocess.run(["pgrep", "-f", r"python3? chay\.py"], capture_output=True).returncode:      # chống bật trùng
    subprocess.Popen(["nohup", "python", "chay.py"], stdout=open("chay.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
print("DA_BAT")
X
cat > colab/$D-nhip.py <<'X'
import glob, os, subprocess
if subprocess.run(["pgrep", "-f", r"python3? chay\.py"], capture_output=True).returncode: print("KHONG_CHAY")
f = max(glob.glob("/content/*.log"), key=os.path.getmtime)
print("NHIP", os.path.basename(f), [l for l in open(f, errors="replace").read().splitlines() if l.strip()][-1:], "xong:", [p.split("/")[-2] for p in glob.glob("/content/out/*/XONG")])
X
gui() { for t in 1 2 3 4; do timeout 300 colab upload -s $S $1 $2 </dev/null >/dev/null 2>&1 && return 0; sleep 10; done; echo "$(now) gửi hỏng $1"; return 1; }
bat() {
  for k in $(seq 1 20); do
    colab sessions </dev/null 2>/dev/null | grep -q "\[$S\]" && break
    colab new -s $S --gpu $G </dev/null 2>&1 | tail -1 | cut -c1-150; sleep 20
  done
  python3 - "$V" $(con) <<'X'
import json, sys
json.dump([x for x in json.load(open(sys.argv[1])) if x[0] in sys.argv[2:]], open("colab/viec.json", "w"))
X
  rm -f colab/goi.p*; split -b 6M -d $O/goi.tgz colab/goi.p          # gói lớn gửi từ VPS hay quá giờ
  for p in colab/goi.p*; do gui $p /content/$(basename $p) || return 1; done
  gui colab/viec.json /content/viec.json && gui colab_chay.py /content/chay.py &&
    timeout 300 colab exec -s $S --timeout 240 -f colab/$D-bat.py </dev/null 2>&1 | grep "^DA_BAT" || { echo "$(now) chưa bật được"; return 1; }
  echo "$(now) đã bật huấn luyện"
}
echo "$(now) bắt đầu: $(con | tr '\n' ' ')"; bat || bat || bat || { colab stop -s $S </dev/null; echo "KHÔNG BẬT ĐƯỢC, đã tắt máy"; exit 1; }; hong=0; tat=0
for k in $(seq 1 240); do                                   # tối đa 8 giờ
  [ -z "$(con)" ] && break
  sleep 120
  n=$(timeout 100 colab exec -s $S --timeout 60 -f colab/$D-nhip.py </dev/null 2>&1 | grep -E "^(NHIP|KHONG_CHAY)")
  if [ -n "$n" ]; then
    hong=0; echo "$(now) $n" | cut -c1-260
    for r in $(con); do
      grep -q "'$r'" <<<"${n##*xong:}" || continue
      mkdir -p $O/$r; for f in pred.json model.pt; do colab download -s $S /content/out/$r/$f $O/$r/$f </dev/null >/dev/null 2>&1; done
      colab download -s $S /content/$r.log $O/$r/log.txt </dev/null >/dev/null 2>&1
      [ -s $O/$r/pred.json ] && [ -s $O/$r/model.pt ] && colab download -s $S /content/out/$r/XONG $O/$r/XONG </dev/null >/dev/null 2>&1 && echo "$(now) ĐÃ TẢI $r, mã $(cat $O/$r/XONG)"
    done
    if grep -q KHONG_CHAY <<<"$n" && [ -n "$(con)" ]; then   # tiến trình trên Colab chết dù máy còn
      tat=$((tat + 1)); [ $tat -gt 2 ] && { echo "huấn luyện chết nhiều lần"; break; }; bat
    fi
  else
    hong=$((hong + 1)); echo "$(now) không gọi được ($hong)"
    if [ $hong -ge 3 ] && colab usage </dev/null 2>/dev/null | grep -q "assignments: 0"; then
      [ $LAI -le 0 ] && { echo "MẤT MÁY, hết lượt tạo lại"; break; }
      LAI=$((LAI - 1)); hong=0; echo "$(now) MẤT MÁY, tạo lại"; bat
    fi
  fi
done
colab stop -s $S </dev/null; colab usage </dev/null; [ -z "$(con)" ] && echo "$(now) TẤT CẢ XONG" || echo "$(now) CÒN THIẾU: $(con | tr '\n' ' ')"
