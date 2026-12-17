"""Tập kiểm tra người gán: log CI đa ngôn ngữ, đa nền tảng. KHÔNG dùng để huấn luyện, KHÔNG hiện gợi ý nhãn.

    python robust_log/src/label_test.py sample   # rút mẫu theo QUOTA (chạy lại được: chỉ thêm phần còn thiếu)
    python robust_log/src/label_test.py serve    # giao diện gán ở http://localhost:8765
    python robust_log/src/label_test.py stats

Mỗi repo tối đa một log. Repo đã rút ghi ở items.jsonl; khi dựng tập huấn luyện phải loại các repo này.
Nhãn ghi nối vào labels.jsonl (dòng sau cùng của mỗi id là nhãn hiện hành), nên không mất khi tắt giữa chừng.
"""
import argparse
import hashlib
import json
import sys
import time
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import logtext  # noqa: E402

DATA = Path("data/robust")
DIR = DATA / "human_test"
ITEMS, LABELS = DIR / "items.jsonl", DIR / "labels.jsonl"
UI = Path(__file__).resolve().parents[1] / "ui" / "label.html"
CHUNKS = Path("data/external/logchunks/raw/LogChunks/logs")
QUOTA = {"github": 160, "gitlab": 50, "travis": 40, "jenkins": 30, "azure": 20}   # tự đặt, chưa có căn cứ
MIN_LINES = 5


def rows(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def pool() -> list:
    """Mọi log ứng viên, bỏ dòng trùng id."""
    out = {}
    for f in (DATA / "gh" / "jobs.jsonl", DATA / "other" / "jobs.jsonl"):
        for r in rows(f):
            out.setdefault(r["id"], {**r, "path": str(DATA / r["file"])})
    for p in CHUNKS.glob("*/*/failed/*.log"):
        out[f"tv-{p.stem}"] = {"id": f"tv-{p.stem}", "source": "travis", "repo": p.parts[-3].replace("@", "/"),
                               "lang": p.parts[-4], "path": str(p)}
    return list(out.values())


def order(s: str) -> str:
    """Thứ tự ngẫu nhiên nhưng cố định theo id, để lấy thêm không làm đổi phần đã rút."""
    return hashlib.sha256(("robust-test-1" + s).encode()).hexdigest()


def sample() -> None:
    have = rows(ITEMS)
    repos, count, new = {r["repo"].lower() for r in have}, Counter(r["source"] for r in have), []
    for r in sorted(pool(), key=lambda r: order(r["id"])):
        s = r["source"]
        if count[s] >= QUOTA.get(s, 0) or r["repo"].lower() in repos:
            continue
        if sum(bool(l.strip()) for l in logtext.clean(logtext.read(r["path"]))) < MIN_LINES:
            continue
        repos.add(r["repo"].lower())
        count[s] += 1
        new.append({k: r.get(k) for k in ("id", "source", "host", "repo", "lang", "workflow", "job", "stage",
                                          "failed_steps", "path") if r.get(k)})
    new.sort(key=lambda r: order("trộn" + r["id"]))          # trộn các nguồn
    DIR.mkdir(parents=True, exist_ok=True)
    with ITEMS.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in new)
    print(f"thêm {len(new)}, tổng {len(have) + len(new)}/{sum(QUOTA.values())}", dict(count))


def current() -> dict:
    return {r["id"]: r for r in rows(LABELS)}


def log_view(item: dict) -> dict:
    lines = logtext.clean(logtext.read(item["path"]))
    seen, hits = Counter(), []
    for i, l in enumerate(lines):
        if logtext.ERR.search(l):
            k = logtext.re.sub(r"[\d\W_]+", " ", l)[:80]
            seen[k] += 1
            if seen[k] == 1:
                hits.append(i)
    return {"lines": [l[:2000] for l in lines], "hits": hits}


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype="application/json; charset=utf-8", code=200) -> None:
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self) -> None:
        u = urlparse(self.path)
        if u.path == "/":
            self._send(UI.read_bytes(), "text/html; charset=utf-8")
        elif u.path == "/items":
            self._send({"items": [{k: v for k, v in r.items() if k != "path"} for r in rows(ITEMS)], "labels": current()})
        elif u.path == "/log":
            it = next((r for r in rows(ITEMS) if r["id"] == parse_qs(u.query).get("id", [""])[0]), None)
            self._send(log_view(it) if it else {"error": "không có id"}, code=200 if it else 404)
        else:
            self._send({"error": "không có"}, code=404)

    def do_POST(self) -> None:
        # chỉ nhận JSON: trang web khác không gửi được sang cổng này nếu không qua preflight
        if self.path != "/label" or "application/json" not in self.headers.get("Content-Type", ""):
            return self._send({"error": "không hợp lệ"}, code=400)
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        row = {k: d.get(k) for k in ("id", "label", "alt", "unsure", "evidence", "note", "seconds")}
        row["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with LABELS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._send({"ok": True})

    def log_message(self, *a) -> None:
        pass


def stats() -> None:
    items, lab = rows(ITEMS), current()
    print(f"đã gán {sum(r['id'] in lab for r in items)}/{len(items)}", dict(Counter(r["source"] for r in items)))
    print(Counter(l["label"] for l in lab.values()).most_common())
    sec = sorted(l["seconds"] for l in lab.values() if l.get("seconds"))
    if sec:
        print("thời gian trung vị mỗi log:", sec[len(sec) // 2], "giây")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "serve", "stats"])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if a.cmd == "serve":
        print(f"http://localhost:{a.port}  (Ctrl+C để dừng)", flush=True)
        if not a.no_browser:
            webbrowser.open(f"http://localhost:{a.port}")
        ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
    else:
        {"sample": sample, "stats": stats}[a.cmd]()
