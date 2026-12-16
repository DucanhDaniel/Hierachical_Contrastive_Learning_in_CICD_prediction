"""Dev xác nhận / sửa loại lỗi sau khi xử lý xong pull request (10/12/2026).

Khi PR đóng (merge hoặc không), workflow ci-label.yml gọi `add`: với mỗi bình luận phân tích của bot, bot đăng một
BÌNH LUẬN MỚI (10/12: sửa bình luận cũ thì GitHub không thông báo cho ai) gồm link tới bình luận phân tích, 15 ô tích
(một ô mỗi loại lỗi, bot tích sẵn loại nó đoán) và ô "Đã kiểm tra". GitHub không có dropdown trong bình luận; ô tích chỉ
người có quyền ghi với repo bấm được, bấm là sửa thẳng nội dung bình luận -> không cần thêm workflow.

Đọc lại (`labels`, dùng khi học lại và trong báo cáo tháng):
  - tích "Đã kiểm tra" + đúng 1 loại          -> nhãn dev (trùng loại bot đoán = xác nhận, khác = sửa)
  - không tích "Đã kiểm tra" nhưng đổi ô loại -> vẫn tính là dev sửa
  - tích 2 loại (quên bỏ tích loại bot đoán)  -> lấy loại còn lại
  - không đụng gì / tích lung tung            -> không có nhãn dev (học lại dùng nhãn quy tắc)

    python -m project3.demo.confirm add --repo OWNER/REPO --pr 6 [--apply]
    python -m project3.demo.confirm add --repo OWNER/REPO --closed-since 2026-11-01 [--apply]
    python -m project3.demo.confirm show --repo OWNER/REPO [--since 2026-11-01]
"""
import argparse
import datetime as dt
import json
import re
import sys

from .bot import MARK
from .learn import LEAF_VI, MARK as PRED, failed_run, old_comment

CONFIRM = re.compile(r"<!-- p3-confirm (\{.*?\}) -->")
CHECKED = "Đã kiểm tra loại lỗi"
BOX = re.compile(r"^\s*- \[([ xX])\] .*?\(`([a-z]+)`\)\s*$", re.M)
DONE = re.compile(r"^\s*- \[([ xX])\] \*\*" + CHECKED, re.M)


def block(run_id: int | None, bot_leaf: str, comment_id: int | None = None, url: str = "") -> str:
    rows = [f"- [{'x' if k == bot_leaf else ' '}] {v} (`{k}`)" for k, v in LEAF_VI.items()]
    meta = json.dumps({"run_id": run_id, "bot": bot_leaf, "comment": comment_id})
    ref = f"Bot đoán (xem [phân tích lỗi CI]({url}))" if url else "Bot đoán"
    return "\n".join([
        f"<!-- p3-confirm {meta} -->",
        "### ✅ Xác nhận loại lỗi",
        f"PR đã xử lý xong. {ref} **{LEAF_VI.get(bot_leaf, bot_leaf)}** (`{bot_leaf}`) và đã tích sẵn. "
        "Nếu sai, bỏ tích loại đó và tích loại đúng, rồi tích ô *Đã kiểm tra*. Nhãn này dùng để học lại mô hình "
        "(không ai kiểm tra thì dùng nhãn của bộ quy tắc).", "",
        f"- [ ] **{CHECKED}**", "",
        f"<details><summary>Loại lỗi (bot đoán: <code>{bot_leaf}</code>)</summary>", "", *rows, "", "</details>"])


def parse(body: str) -> dict | None:
    """-> {run_id, bot, label, status: confirmed|fixed|None}; None nếu bình luận không có khối xác nhận."""
    m = CONFIRM.search(body or "")
    if not m:
        return None
    meta = json.loads(m.group(1))
    part = body[m.end():]
    done = bool((d := DONE.search(part)) and d.group(1).lower() == "x")
    ticked = [k for x, k in BOX.findall(part) if x.lower() == "x" and k in LEAF_VI]
    bot = meta.get("bot")
    other = [k for k in ticked if k != bot]
    label = (ticked[0] if len(ticked) == 1 and (done or ticked[0] != bot) else
             other[0] if len(other) == 1 and len(ticked) == 2 else None)
    status = None if not label else "confirmed" if label == bot else "fixed"
    return {"run_id": meta.get("run_id"), "bot": bot, "label": label, "status": status, "checked": done}


def labels(gh, repo: str, since: str) -> dict:
    """run_id -> kết quả parse() có nhãn, từ bình luận của bot cập nhật từ `since`."""
    out = {}
    for page in range(1, 11):
        cs = gh.get(f"/repos/{repo}/issues/comments", since=f"{since}T00:00:00Z", per_page=100, page=page)
        for c in cs:
            x = parse(c.get("body") or "")
            if x and x["run_id"] and x["label"]:  # khối xác nhận chưa ai tích -> không phải nhãn dev
                out[int(x["run_id"])] = x
        if len(cs) < 100:
            break
    return out


def add(repo: str, prs: list, apply: bool) -> int:
    from project3.crawl.github import GitHub, load_token
    from .bot import api
    gh = GitHub(load_token())
    n = 0
    for pr in prs:
        cs = gh.get(f"/repos/{repo}/issues/{pr}/comments", per_page=100)
        done = set()  # bình luận phân tích đã có khối xác nhận (bình luận riêng, hoặc kiểu cũ gắn vào cuối)
        for c in cs:
            m = CONFIRM.search(c.get("body") or "")
            if m:
                done.add(json.loads(m.group(1)).get("comment") or c["id"])
        for c in cs:
            body = c.get("body") or ""
            if MARK not in body or c["id"] in done:
                continue
            m = PRED.search(body)
            x = json.loads(m.group(1)) if m else old_comment(body)
            if not x or not x.get("leaf"):
                continue
            rid = x.get("run_id") or failed_run(gh, repo, pr, c["created_at"])
            print(f"PR #{pr} bình luận {c['id']}: run {rid}, bot đoán {x['leaf']}", flush=True)
            if apply:
                api("POST", f"/repos/{repo}/issues/{pr}/comments",
                    body=block(rid, x["leaf"], c["id"], c.get("html_url", "")))
            n += 1
    return n


def closed_prs(gh, repo: str, since: str) -> list:
    ps = gh.get(f"/repos/{repo}/pulls", state="closed", sort="updated", direction="desc", per_page=100)
    return [p["number"] for p in ps if (p.get("closed_at") or "") >= since]


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("--repo", required=True)
    s.add_argument("--pr", type=int, nargs="*", default=[])
    s.add_argument("--closed-since", help="thêm cho mọi PR đã đóng từ ngày này (chạy bù)")
    s.add_argument("--apply", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("--repo", required=True)
    s.add_argument("--since", default=(dt.date.today() - dt.timedelta(days=60)).isoformat())
    a = ap.parse_args()
    if a.cmd == "add":
        prs = a.pr
        if a.closed_since:
            from project3.crawl.github import GitHub, load_token
            prs = prs + closed_prs(GitHub(load_token()), a.repo, a.closed_since)
        print(add(a.repo, sorted(set(prs)), a.apply), "bình luận", "đã đăng khối xác nhận" if a.apply else "(chưa ghi)")
    else:
        from project3.crawl.github import GitHub, load_token
        for k, v in labels(GitHub(load_token()), a.repo, a.since).items():
            print(k, v)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
