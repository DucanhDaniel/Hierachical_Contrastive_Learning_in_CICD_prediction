"""Vòng học lại của bot (09/12/2026): phần chạy trên CPU (GitHub Actions hoặc máy local). Huấn luyện chạy trên Kaggle GPU
(project3.model.update, kernel scripts/kaggle/learn). Cấu hình ở mục "learning" của .github/ci-triage.json trong repo:

  {"learning": {"min_new_runs": 50, "label_wait_days": 7, "workflows": ["Build"], "auto_replace": false}}

  min_new_runs   chỉ cập nhật khi có ít nhất ngần này run lỗi mới đã có nhãn (50 = mức nhỏ nhất trong khoảng 50–1.000 mẫu
                 mới mỗi lần cập nhật của Olewicki và cộng sự, ICSE-SEIP 2024; người dùng chọn 09/12)
  label_wait_days  run phải cũ hơn ngần này ngày mới dùng (độ trễ nhãn: 85% lỗi có commit làm CI xanh lại trong 7 ngày)
  auto_replace   false: luôn mở PR "Cập nhật mô hình" để người duyệt quyết; mô hình chỉ đổi khi PR được merge

Lệnh:
  collect  run lỗi của repo trong [mốc học lần trước, hôm nay - label_wait_days] -> bản ghi + nhãn quy tắc
  pack     bản ghi -> gói dữ liệu như model.pack (runs/chunks/features.parquet) để học trên Kaggle
  render   report.json của model.update -> nội dung PR (markdown)
  pr       tạo release chứa weight mới + nhánh sửa "model" trong ci-triage.json + PR có báo cáo (mặc định chỉ in ra)
  monitor  báo cáo tháng từ bình luận của bot (dự đoán đã gắn trong bình luận) + nhãn đến muộn

    python -m project3.demo.learn collect --repo OWNER/REPO --out DIR [--since YYYY-MM-DD] [--until YYYY-MM-DD]
    python -m project3.demo.learn pack --recs DIR --out DIR
    python -m project3.demo.learn render --report report.json [--out pr.md]
    python -m project3.demo.learn pr --repo OWNER/REPO --report report.json --weights model_soft0.pt [--apply]
    python -m project3.demo.learn monitor --repo OWNER/REPO [--since YYYY-MM-DD] [--apply]
"""
import argparse
import base64
import datetime as dt
import gzip
import json
import re
import sys
from pathlib import Path

DEFAULTS = {"min_new_runs": 50, "label_wait_days": 7, "workflows": [], "auto_replace": False}
MARK = re.compile(r"<!-- p3-pred (\{.*?\}) -->")  # dòng ẩn bot gắn vào bình luận (bot.comment)
OLD = "<!-- p3-ci-triage -->"  # bình luận của bot trước 09/12/2026 (chưa có dòng ẩn p3-pred)


def failed_run(gh, repo: str, pr: int, before: str) -> int | None:
    """Run lỗi mới nhất trên nhánh của PR trước lúc bot bình luận (bot bình luận ngay sau khi run lỗi)."""
    try:
        ref = gh.get(f"/repos/{repo}/pulls/{pr}")["head"]["ref"]
        runs = gh.get(f"/repos/{repo}/actions/runs", branch=ref, status="failure", per_page=50)["workflow_runs"]
    except Exception:  # noqa: BLE001 — không phải PR / nhánh đã xoá
        return None
    runs = [r for r in runs if r["updated_at"] <= before and r["name"] not in ("CI triage", "CI fix")]
    return max(runs, key=lambda r: r["updated_at"])["id"] if runs else None


def old_comment(body: str) -> dict | None:
    """Đọc dự đoán từ phần chữ của bình luận cũ: ô 'Loại lỗi' (`lá`), 'Độ tin cậy' (xác suất, đủ/chưa đủ tin cậy);
    bình luận cũ không ghi mã run lỗi (link trong đó là log chạy thử) -> failed_run() tìm theo nhánh PR."""
    if OLD not in body:
        return None
    leaf = re.search(r"\*\*Loại lỗi\*\* \|[^\n]*?\(`([a-z]+)`\)", body)
    if not leaf:
        return None
    p = re.search(r"xác suất ([0-9.]+)", body)
    return {"run_id": None, "leaf": leaf.group(1), "p": float(p.group(1)) if p else 0,
            "answered": "chưa đủ tin cậy" not in body, "model": "v1"}
LEAF_VI = {"compile": "Lỗi biên dịch", "quality": "Kiểm tra chất lượng code", "testfailure": "Unit test lỗi",
           "itestfailure": "Test tích hợp lỗi", "dependency": "Thư viện phụ thuộc", "buildconfig": "Cấu hình build",
           "doc": "Tài liệu (javadoc)", "license": "Giấy phép / header", "compatibility": "Tương thích API",
           "network": "Mạng", "crash": "Runner bị dừng / hết bộ nhớ", "infra": "Hạ tầng khác", "git": "Git / checkout",
           "androidsdk": "Android SDK / emulator", "flaky": "Test chập chờn"}


def config(gh, repo: str) -> dict:
    try:
        c = gh.get(f"/repos/{repo}/contents/.github/ci-triage.json")
        cfg = json.loads(base64.b64decode(c["content"]))
    except Exception:  # noqa: BLE001 — repo chưa có cấu hình
        cfg = {}
    return {**DEFAULTS, **(cfg.get("learning") or {})} | {"model": cfg.get("model") or {}}


# ---------------------------------------------------------------- collect
def collect(repo: str, out: Path, since: str = None, until: str = None, max_runs: int = None) -> int:
    from project3.crawl.github import GitHub, load_token
    from .predict import fetch_run, preprocess
    gh = GitHub(load_token())
    cfg = config(gh, repo)
    until = until or (dt.date.today() - dt.timedelta(days=cfg["label_wait_days"])).isoformat()
    since = since or cfg["model"].get("trained_until") or (dt.date.fromisoformat(until) - dt.timedelta(days=30)).isoformat()
    out.mkdir(parents=True, exist_ok=True)
    runs, page = [], 1
    while True:  # API trả tối đa 1.000 kết quả cho một truy vấn -> chia theo ngày
        r = gh.get(f"/repos/{repo}/actions/runs", status="failure", created=f"{since}..{until}", per_page=100, page=page)
        runs += r.get("workflow_runs", [])
        if len(r.get("workflow_runs", [])) < 100 or page >= 10:
            break
        page += 1
    if cfg["workflows"]:
        runs = [r for r in runs if r["name"] in cfg["workflows"]]
    if max_runs:  # giới hạn số lần gọi API (thử nghiệm)
        runs = runs[:max_runs]
    from .confirm import labels as dev_labels
    dev = dev_labels(gh, repo, since)  # dev xác nhận / sửa trên bình luận của bot (confirm.py), ưu tiên hơn quy tắc
    n, src = 0, {"dev_confirmed": 0, "dev_fixed": 0, "rule": 0}
    for r in runs:
        f = out / f"{r['id']}.json.gz"
        if f.exists():
            n += 1
            src[(json.loads(gzip.decompress(f.read_bytes())).get("label") or {}).get("source", "rule")] += 1
            continue
        try:
            rec = fetch_run(r["html_url"], gh)
            x = preprocess(rec)
        except Exception as e:  # noqa: BLE001
            print(r["id"], "bỏ:", str(e)[:120], flush=True)
            continue
        d = dev.get(r["id"])
        leaf = d["label"] if d else x["rule"]["leaf"]
        if not x["chunks"] or not leaf:  # không có nhãn dev thì chỉ học run quy tắc gán được lá
            continue
        source = f"dev_{d['status']}" if d else "rule"
        rec["rule"] = x["rule"]
        rec["label"] = {"leaf": leaf, "source": source, "rule_leaf": x["rule"]["leaf"]}
        src[source] += 1
        f.write_bytes(gzip.compress(json.dumps(rec, ensure_ascii=False).encode("utf-8")))
        n += 1
        print(r["id"], leaf, source, flush=True)
    meta = {"repo": repo, "since": since, "until": until, "n_failed_runs": len(runs), "n_labeled": n, "sources": src,
            "min_new_runs": cfg["min_new_runs"], "enough": n >= cfg["min_new_runs"]}
    (out / "collect.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return n


# ---------------------------------------------------------------- pack
def pack(recs: Path, out: Path) -> None:
    """Như model.pack.build_data cho từng bản ghi: đoạn log theo cấu trúc, chọn đoạn trên log đã che dòng bằng chứng,
    đặc trưng có cấu trúc (log đủ và log che), đặc trưng diff; nhãn = lá của quy tắc."""
    import pandas as pd
    from project3.crawl.gha import FULL_TAIL_BYTES
    from project3.model.inputs import chunk_score, select_chunks, struct_features
    from project3.model.pack import MAX_CHUNKS, MAX_CHUNK_CHARS
    from project3.model.text import mask_text
    from project3.pipeline.run_dataset import chunk_log, clean
    from .predict import diff_vector, failed_jobs
    rows, chunks, feats = [], [], []
    for f in sorted(recs.glob("*.json.gz")):
        rec = json.loads(gzip.decompress(f.read_bytes()))
        failed = failed_jobs(rec)
        jobs = []
        for j in sorted(failed, key=lambda j: j["id"]):
            if not j.get("log") or not j.get("picked", True):
                continue
            tail = j["log"].encode("utf-8")[-FULL_TAIL_BYTES:].decode("utf-8", errors="ignore")
            fs = " | ".join(s["name"] for s in j["steps"] if s["conclusion"] == "failure")[:300]
            cs = [dict(c, failed_steps=fs, job_id=j["id"]) for c in chunk_log(tail)]
            if cs:
                jobs.append(cs)
        if not jobs:
            continue
        key = clean(rec["rule"]["evidence"] or "")[:120].strip()
        masked = [[mask_text(c["text"], key) for c in job] for job in jobs]
        scores = [[chunk_score(t, ci == len(job) - 1) for ci, t in enumerate(job)] for job in masked]
        names = list(dict.fromkeys(s for job in jobs for c in job for s in c["failed_steps"].split(" | ") if s))
        kinds = list({c["kind"] for job in jobs for c in job})
        for j, c in select_chunks(scores, MAX_CHUNKS):
            chunks.append({"run_id": rec["run_id"], "job_id": jobs[j][c]["job_id"], "chunk_idx": c,
                           "text": jobs[j][c]["text"][-MAX_CHUNK_CHARS:]})
        feats.append({"run_id": rec["run_id"],
                      "struct_full": struct_features([c["text"] for job in jobs for c in job], names, kinds, len(failed)),
                      "struct_masked": struct_features([t for job in masked for t in job], names, kinds, len(failed)),
                      "diff": rec["diff"]["vector"] if "vector" in rec["diff"] else diff_vector(rec["diff"], rec["event"])})
        rows.append({"run_id": rec["run_id"], "repository": rec["repo"], "workflow": rec["workflow"],
                     "failed_job_names": " ".join(j["name"] for j in failed)[:500], "label_l2": rec["rule"]["label_l2"],
                     "diff_ok": True, "event": rec["event"], "failed_jobs": len(failed), "key": key,
                     "failed_steps": " | ".join(names)[:300],
                     "leaf": (rec.get("label") or {}).get("leaf") or rec["rule"]["leaf"],
                     "created_at": rec.get("created_at")})
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(out / "runs.parquet", index=False)
    pd.DataFrame(chunks).to_parquet(out / "chunks.parquet", index=False)
    pd.DataFrame(feats).to_parquet(out / "features.parquet", index=False)
    print(len(rows), "run ->", out, pd.Series([r["leaf"] for r in rows]).value_counts().to_dict())


# ---------------------------------------------------------------- render / pr
def render(rep: dict, version: str = "?", current: str = "?") -> str:
    m, s = rep["meta"], rep["sets"]
    name = {"val|full": "Run mới (giữ riêng), log đầy đủ", "val|masked": "Run mới (giữ riêng), log che dòng bằng chứng",
            "fixed|full": "Tập cố định (đo quên), log đầy đủ", "fixed|masked": "Tập cố định (đo quên), log che"}
    ok = "✅ Đạt điều kiện thay mô hình" if rep["replace"] else \
        "❌ Không đạt: mô hình mới kém hơn có ý nghĩa ở " + ", ".join(name.get(k, k) for k in rep["blocked_by"])
    lines = [f"<!-- p3-model-update {version} -->", f"## 🧠 Cập nhật mô hình phân loại: `{current}` → `{version}`", "",
             f"**{ok}.** Mô hình chỉ đổi khi PR này được merge.", "",
             f"Học tiếp từ mô hình đang dùng trên **{m['n_learn']} run lỗi mới** (giữ riêng {m['n_val']} run để so) "
             f"và **{m['n_buffer']} run cũ** (bộ đệm 10% mỗi tháng, lấy đều theo loại lỗi); "
             f"{m.get('minutes') or '?'} phút GPU." + (
                 f" Nhãn của run mới: dev xác nhận {m['sources'].get('dev_confirmed', 0)}, dev sửa "
                 f"{m['sources'].get('dev_fixed', 0)}, bộ quy tắc {m['sources'].get('rule', 0)} (không ai kiểm tra)."
                 if m.get("sources") else ""), "",
             "| Tập | Số run | Mô hình đang dùng | Mô hình mới | Chênh lệch (khoảng tin cậy 95%) |", "|---|---|---|---|---|"]
    for k in ("val|full", "val|masked", "fixed|full", "fixed|masked"):
        if k in s:
            d = s[k]["diff"]
            flag = " ⚠️" if d[2] < 0 else " ⬆️" if d[1] > 0 else ""
            lines.append(f"| {name[k]} | {s[k]['n']} | {s[k]['old']:.1f}% | {s[k]['new']:.1f}% | "
                         f"{d[0]:+.1f} [{d[1]:+.1f}; {d[2]:+.1f}]{flag} |")
    lines += ["", "Điều kiện: mô hình mới không được kém hơn có ý nghĩa (cận trên < 0) ở bất kỳ dòng nào. "
              "Khoảng tin cậy lấy lại theo repo.", "", "<details><summary>F1 theo loại lỗi (log đầy đủ)</summary>", "",
              "| Loại lỗi | Số run | Đang dùng | Mới | |", "|---|---|---|---|---|"]
    for leaf, v in sorted(rep["leaves"].items(), key=lambda x: -x[1]["n"]):
        d = v["new"] - v["old"]
        lines.append(f"| {LEAF_VI.get(leaf, leaf)} (`{leaf}`) | {v['n']} | {v['old']:.2f} | {v['new']:.2f} | "
                     f"{'🔻' if d < -0.05 else '🔺' if d > 0.05 else ''} |")
    nl = ", ".join(f"`{k}` {v}" for k, v in sorted(m["new_leaves"].items(), key=lambda x: -x[1]))
    lines += ["", "</details>", "", f"Run mới theo loại lỗi (nhãn bộ quy tắc): {nl}."]
    return "\n".join(lines)


def with_sources(rep: dict, collect_json: Path | None) -> dict:
    """Thêm nguồn nhãn (collect.json của lần thu) vào báo cáo của kernel để PR ghi rõ."""
    if collect_json and collect_json.exists():
        rep["meta"]["sources"] = json.loads(collect_json.read_text(encoding="utf-8")).get("sources")
    return rep


def pr(repo: str, report: Path, weights: Path, apply: bool, until: str = None, collect_json: Path = None) -> None:
    from project3.crawl.github import GitHub, load_token
    gh = GitHub(load_token())
    rep = with_sources(json.loads(report.read_text(encoding="utf-8")), collect_json)
    c = gh.get(f"/repos/{repo}/contents/.github/ci-triage.json")
    cfg = json.loads(base64.b64decode(c["content"]))
    cur = (cfg.get("model") or {}).get("version", "v1")
    ver = f"v{int(cur.lstrip('v') or 1) + 1}"
    body = render(rep, ver, cur)
    new_cfg = {**cfg, "model": {**(cfg.get("model") or {}), "version": ver, "release": f"model-{ver}",
                                "trained_until": until or dt.date.today().isoformat()}}
    if not apply:
        print(body)
        print("\n--- ci-triage.json sau khi merge ---\n" + json.dumps(new_cfg, ensure_ascii=False, indent=2))
        return
    import requests
    from .bot import api, gh_token
    tag, br = f"model-{ver}", f"model-update/{ver}"
    # chạy lại được (bấm Re-run): release / nhánh / PR đã có từ lần trước thì dùng lại và ghi đè
    try:
        rel = gh.get(f"/repos/{repo}/releases/tags/{tag}")
        api("PATCH", f"/repos/{repo}/releases/{rel['id']}", body=body)
        for a in rel.get("assets", []):
            if a["name"] == "model_soft0.pt":
                api("DELETE", f"/repos/{repo}/releases/assets/{a['id']}")
    except PermissionError:
        raise
    except Exception:  # noqa: BLE001 — chưa có release
        rel = api("POST", f"/repos/{repo}/releases", tag_name=tag, name=f"Mô hình {ver}", body=body, prerelease=True)
    up = rel["upload_url"].split("{")[0]
    requests.post(f"{up}?name=model_soft0.pt", data=weights.read_bytes(), timeout=600,
                  headers={"Authorization": f"Bearer {gh_token()}", "Content-Type": "application/octet-stream"}
                  ).raise_for_status()
    base = gh.get(f"/repos/{repo}")["default_branch"]
    sha = gh.get(f"/repos/{repo}/git/ref/heads/{base}")["object"]["sha"]
    try:
        api("POST", f"/repos/{repo}/git/refs", ref=f"refs/heads/{br}", sha=sha)
    except RuntimeError as e:
        if "422" not in str(e):
            raise
        api("PATCH", f"/repos/{repo}/git/refs/heads/{br}", sha=sha, force=True)  # nhánh cũ -> đưa về base rồi sửa lại
    api("PUT", f"/repos/{repo}/contents/.github/ci-triage.json", message=f"Cập nhật mô hình phân loại lên {ver}",
        branch=br, sha=c["sha"],
        content=base64.b64encode((json.dumps(new_cfg, ensure_ascii=False, indent=2) + "\n").encode()).decode())
    owner = repo.split("/")[0]
    old = gh.get(f"/repos/{repo}/pulls", head=f"{owner}:{br}", state="open")
    if old:
        p = api("PATCH", f"/repos/{repo}/pulls/{old[0]['number']}", body=body)
        print("đã cập nhật PR", p["html_url"])
        return
    try:
        p = api("POST", f"/repos/{repo}/pulls", title=f"Cập nhật mô hình phân loại lỗi CI lên {ver}", head=br,
                base=base, body=body)
        print("đã mở PR", p["html_url"])
    except RuntimeError as e:
        if "not permitted to create" not in str(e):
            raise
        # repo chưa bật Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests"
        print(f"\n> ⚠️ GitHub Actions chưa được phép mở PR. Nhánh `{br}` và release `{tag}` đã sẵn sàng — "
              f"mở PR bằng tay: https://github.com/{repo}/compare/{base}...{br}?expand=1 "
              f"(hoặc bật Settings → Actions → General → Allow GitHub Actions to create and approve pull requests).")


# ---------------------------------------------------------------- monitor
def monitor(repo: str, since: str = None, apply: bool = False) -> str:
    """Báo cáo tháng: lấy dự đoán bot đã gắn trong bình luận (dòng ẩn p3-pred), so với nhãn quy tắc của run (nhãn đến
    muộn) và phản hồi của dev (bấm Apply suggestion = commit của dev có thay đổi trùng gợi ý); chỉ số không cần nhãn:
    tỉ lệ 'không chắc', phân bố loại lỗi, độ tin cậy trung bình."""
    from collections import Counter
    from project3.crawl.github import GitHub, load_token
    from .predict import fetch_run, preprocess
    gh = GitHub(load_token())
    since = since or (dt.date.today() - dt.timedelta(days=30)).isoformat()
    preds = []
    for c in gh.get(f"/repos/{repo}/issues/comments", since=f"{since}T00:00:00Z", per_page=100):
        body = c.get("body") or ""
        m = MARK.search(body)
        x = json.loads(m.group(1)) if m else old_comment(body)
        if x:
            if not x.get("run_id"):
                x["run_id"] = failed_run(gh, repo, int(c["issue_url"].rsplit("/", 1)[1]), c["created_at"])
            # kết quả chạy thử do job report của ci-triage.yml điền vào sau (bình luận cũ không có chữ "code")
            x["verify"] = ("pass" if re.search(r"✅ Bản sửa (code )?\*\*chạy qua\*\*", body) else
                           "fail" if re.search(r"❌ Bản sửa (code )?\*\*chưa qua\*\*", body) else None)
            preds.append(x)
    lab, agree = 0, 0
    for p in preds:
        if not p.get("run_id"):
            continue
        try:
            x = preprocess(fetch_run(f"https://github.com/{repo}/actions/runs/{p['run_id']}", gh))
        except Exception:  # noqa: BLE001 — log hết hạn
            continue
        if x["rule"]["leaf"]:
            lab += 1
            agree += x["rule"]["leaf"] == p["leaf"]
    from .confirm import labels as dev_labels
    dev = dev_labels(gh, repo, since)
    ok = sum(d["status"] == "confirmed" for d in dev.values())
    pairs = Counter((d["bot"], d["label"]) for d in dev.values() if d["status"] == "fixed").most_common()
    n = len(preds)
    unsure = sum(not p.get("answered", True) for p in preds)
    lines = [f"## 📊 Báo cáo tháng của bot phân loại lỗi CI ({since} → {dt.date.today().isoformat()})", "",
             "| Chỉ số | Giá trị |", "|---|---|", f"| Run lỗi bot đã phân tích | {n} |",
             f"| Mô hình \"không chắc\" | {unsure} ({100 * unsure / max(n, 1):.0f}%) |",
             f"| Độ tin cậy trung bình | {sum(p.get('p', 0) for p in preds) / max(n, 1):.2f} |",
             f"| Khớp nhãn quy tắc (run quy tắc gán được) | {agree}/{lab} |",
             f"| Bản sửa chạy thử pass | {sum(p.get('verify') == 'pass' for p in preds)}/"
             f"{sum(bool(p.get('verify')) for p in preds)} |",
             f"| Dev đã xác nhận / sửa loại lỗi | {len(dev)} (xác nhận {ok}, sửa {len(dev) - ok}) |",
             f"| Bot đúng theo dev | {ok}/{len(dev)} |", "", "Loại lỗi bot đoán: " +
             ", ".join(f"`{k}` {v}" for k, v in Counter(p["leaf"] for p in preds).most_common()), ""]
    if pairs:
        lines += ["Dev sửa nhãn (bot đoán → dev): " + ", ".join(f"`{b}` → `{d}` {k}" for (b, d), k in pairs), ""]
    body = "\n".join(lines)
    print(body, flush=True)
    if apply:
        title = f"Báo cáo tháng bot CI {dt.date.today():%m/%Y}"
        from .bot import api
        try:  # chạy lại trong tháng -> sửa issue cùng tên thay vì mở thêm
            same = [i for i in gh.get(f"/repos/{repo}/issues", state="open", per_page=100)
                    if i["title"] == title and "pull_request" not in i]
            i = (api("PATCH", f"/repos/{repo}/issues/{same[0]['number']}", body=body) if same else
                 api("POST", f"/repos/{repo}/issues", title=title, body=body))
            print(f"\nIssue báo cáo: {i.get('html_url')}")
        except Exception as e:  # noqa: BLE001 — repo tắt Issues (fork mặc định tắt) -> báo cáo chỉ nằm ở trang tóm tắt của workflow
            print(f"\n> ⚠️ Không mở được issue báo cáo ({str(e)[:120]}). Bật Issues trong Settings của repo để nhận báo cáo.")
    return body


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("collect")
    s.add_argument("--repo", required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--since")
    s.add_argument("--until")
    s.add_argument("--max-runs", type=int)
    s = sub.add_parser("pack")
    s.add_argument("--recs", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("render")
    s.add_argument("--report", type=Path, required=True)
    s.add_argument("--out", type=Path)
    s.add_argument("--version", default="?")
    s.add_argument("--current", default="?")
    s.add_argument("--collect", type=Path, help="collect.json: ghi nguồn nhãn (dev / quy tắc) vào báo cáo")
    s = sub.add_parser("pr")
    s.add_argument("--repo", required=True)
    s.add_argument("--report", type=Path, required=True)
    s.add_argument("--weights", type=Path, required=True)
    s.add_argument("--until", help="mốc cuối của dữ liệu đã học (collect.json), lần sau thu từ đây")
    s.add_argument("--collect", type=Path, help="collect.json: ghi nguồn nhãn (dev / quy tắc) vào báo cáo")
    s.add_argument("--apply", action="store_true")
    s = sub.add_parser("monitor")
    s.add_argument("--repo", required=True)
    s.add_argument("--since")
    s.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.cmd == "collect":
        collect(a.repo, a.out, a.since, a.until, a.max_runs)
    elif a.cmd == "pack":
        pack(a.recs, a.out)
    elif a.cmd == "render":
        md = render(with_sources(json.loads(a.report.read_text(encoding="utf-8")), a.collect), a.version, a.current)
        a.out.write_text(md, encoding="utf-8") if a.out else print(md)
    elif a.cmd == "pr":
        pr(a.repo, a.report, a.weights, a.apply, a.until, a.collect)
    else:
        monitor(a.repo, a.since, a.apply)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
