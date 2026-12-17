"""Crawl log job fail trên nền tảng CI KHÁC GitHub Actions (GitLab nhiều máy chủ, Apache Jenkins, Azure Pipelines).

Dùng làm tập kiểm tra "nền tảng chưa từng thấy". Chỉ dùng API công khai, không đăng nhập, mỗi project một log.

    python robust_log/src/crawl_other.py gitlab|jenkins|azure [--max 200]
"""
import argparse
import gzip
import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path("data/robust/other")
CAP = 2_000_000
GITLAB = ["gitlab.com", "gitlab.freedesktop.org", "salsa.debian.org", "gitlab.gnome.org", "invent.kde.org",
          "gitlab.archlinux.org", "framagit.org", "gitlab.inria.fr", "code.videolan.org", "gitlab.haskell.org",
          "gitlab.kitware.com"]
lock, tl = threading.Lock(), threading.local()


def get(url: str, tries: int = 3, **kw):
    s = tl.__dict__.setdefault("s", requests.Session())
    s.headers["User-Agent"] = "ci-log-research"
    for k in range(tries):
        try:
            r = s.get(url, timeout=(15, 90), **kw)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 30)))
                continue
            return r if r.ok else None
        except requests.RequestException:
            time.sleep(3 * (k + 1))
    return None


def js(r, default):
    """JSON của response; default khi không có hoặc thân rỗng (Azure trả rỗng khi build không có timeline)."""
    try:
        return r.json() if r is not None else default
    except ValueError:
        return default


def save(row: dict, content: bytes) -> bool:
    if len(content) < 300:
        return False
    row["bytes"] = len(content)
    if len(content) > CAP:
        content = content[:200_000] + b"\n[... log cut ...]\n" + content[-(CAP - 200_000):]
    d = ROOT / "logs"
    d.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w.\-]+", "_", row["id"]) + ".txt.gz"
    (d / name).write_bytes(gzip.compress(content, 6))
    row["file"] = f"other/logs/{name}"
    with lock, (ROOT / "jobs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return True


def gitlab(limit: int) -> None:
    def host(h: str) -> None:
        n, cap, api = 0, limit if h == "gitlab.com" else max(12, limit // 8), f"https://{h}/api/v4"
        for page in range(1, 13):
            r = get(f"{api}/projects", params={"visibility": "public", "order_by": "last_activity_at", "per_page": 50,
                                               "page": page, "simple": "true"})
            for p in (r.json() if r else []):
                if n >= cap:
                    print(h, n, flush=True)
                    return
                pl = get(f"{api}/projects/{p['id']}/pipelines", params={"status": "failed", "per_page": 5})
                pl = pl.json() if pl else []
                for x in pl[:2]:
                    js = get(f"{api}/projects/{p['id']}/pipelines/{x['id']}/jobs", params={"scope": "failed", "per_page": 50})
                    js = [j for j in (js.json() if js else []) if j.get("started_at")]
                    if not js:
                        continue
                    j = random.Random(x["id"]).choice(js)
                    t = get(f"https://{h}/{p['path_with_namespace']}/-/jobs/{j['id']}/raw")
                    if t is not None and "text/plain" in t.headers.get("Content-Type", "") and save(
                            {"id": f"gl-{h}-{j['id']}", "source": "gitlab", "host": h, "repo": p["path_with_namespace"],
                             "job": j["name"], "stage": j.get("stage"), "created_at": j["created_at"],
                             "reason": j.get("failure_reason")}, t.content):
                        n += 1
                        break
        print(h, n, flush=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(host, GITLAB))


def jenkins(limit: int) -> None:
    f = "name,url,color,lastFailedBuild[url,number,timestamp]"
    r = get(f"https://ci-builds.apache.org/api/json?tree=jobs[{f},jobs[{f},jobs[{f}]]]")
    by = {}

    def walk(js, top):
        for j in js or []:
            b = j.get("lastFailedBuild")
            if b:
                by.setdefault(top or j["name"], []).append((j["name"], b))
            walk(j.get("jobs"), top or j["name"])
    walk(r.json()["jobs"], None)
    picks = []
    for top, bs in by.items():
        random.Random(top).shuffle(bs)
        picks += [(top, *b) for b in bs[:5]]
    print(len(by), "project,", len(picks), "build", flush=True)

    def one(p):
        top, name, b = p
        t = get(b["url"] + "consoleText")
        if t is not None:
            save({"id": f"jk-{top}-{name}-{b['number']}", "source": "jenkins", "repo": f"apache/{top}", "job": name,
                  "created_at": b.get("timestamp")}, t.content)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, picks[:limit]))


def azure(limit: int, projects: list) -> None:
    def one(proj):
        base, seen = f"https://dev.azure.com/{quote(proj, safe='/%')}/_apis/build/builds", set()
        r = get(base, params={"resultFilter": "failed", "$top": 60, "api-version": "7.0"})
        for b in ((js(r, {}) or {}).get("value") or []):
            key = (b.get("definition", {}).get("name"), (b.get("repository") or {}).get("id"))
            if key in seen or len(seen) >= 12:
                continue
            tl_ = get(f"{base}/{b['id']}/timeline?api-version=7.0")
            recs = [x for x in ((js(tl_, {}) or {}).get("records") or [])
                    if x.get("type") == "Task" and x.get("result") == "failed" and x.get("log")]
            if not recs:
                continue
            x = random.Random(b["id"]).choice(recs)
            t = get(x["log"]["url"])
            if t is not None and save({"id": f"az-{b['id']}-{x['log']['id']}", "source": "azure", "project": proj,
                                       "repo": (b.get("repository") or {}).get("id") or proj, "job": x["name"],
                                       "created_at": b.get("finishTime")}, t.content):
                seen.add(key)
        print(proj, len(seen), flush=True)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, projects))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["gitlab", "jenkins", "azure"])
    ap.add_argument("--max", type=int, default=200)
    ap.add_argument("--projects", nargs="*", default=[])
    a = ap.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    {"gitlab": lambda: gitlab(a.max), "jenkins": lambda: jenkins(a.max), "azure": lambda: azure(a.max, a.projects)}[a.cmd]()
