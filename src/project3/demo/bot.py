"""Bot phân tích CI lỗi trên pull request, kiểu CodeRabbit (17/11/2026).

Chế độ phân tích (workflow ci-triage.yml, khi workflow Build của một PR lỗi):
  1. tải run + log job lỗi (GITHUB_TOKEN của Actions)          -> predict.fetch_run
  2. mô hình phân loại (CPU) + dòng nguyên nhân               -> predict.Predictor (weight tải từ Kaggle)
  3. Claude Code CHỈ ĐỌC code ở commit lỗi (gói Claude, CLAUDE_CODE_OAUTH_TOKEN) -> agent.run: nguyên nhân, cách sửa,
     thay đổi đề xuất dạng thay chuỗi (edits)
  4. người nên xử lý theo QUY TẮC (không để AI đoán tên người) -> assignee()
  5. bình luận vào PR (sửa bình luận cũ nếu có) + gợi ý sửa trên dòng code nằm trong PR (GitHub hiện nút
     "Apply suggestion") + ô "Tạo pull request sửa lỗi" cho loại lỗi được phép (compile, quality, license, doc)
Chế độ sửa (--fix, workflow ci-fix.yml, khi người có quyền ghi tick ô đó): áp ĐÚNG các thay đổi đã đề xuất (lưu trong
bình luận) lên nhánh mới từ nhánh của PR, mở pull request vào nhánh đó. Agent không bao giờ ghi file.

Chốt phạm vi (24/11): trước khi đăng, thay đổi của agent phải qua scope_check (code, không LLM): file thuộc top-3 nghi
ngờ hoặc phần PR đã đổi, không sửa workflow / cấu hình build-lint; vượt thì loại cả bộ. (26/11: bỏ giới hạn ≤2 file,
≤20 dòng — độ lớn chỉ hiển thị.) Chạy thử (24/11): ghi kế hoạch (--verify-out) để job KHÔNG có secret trong ci-triage.yml áp thay
đổi (trừ file test) và chạy lại bước CI lỗi trong container; job report điền kết quả.
Sửa test (25/11, thiết kế theo tài liệu): (1) chấm bằng test gốc (ImpossibleBench); (2) chỉ nhận sửa file test khi agent
kết luận test lỗi thời, fault = "test" (Hao và cộng sự, ECOOP 2013); (3) test đã sửa phải đạt fail-to-pass: fail trên
code trước PR, pass trên code của PR (SWE-bench, SWT-bench); (4) sửa test chỉ là gợi ý, người duyệt quyết. Luật đếm
assert / @Disabled chỉ còn là cảnh báo.

Người nên xử lý: Dự án = tác giả PR nếu file nghi ngờ nằm trong thay đổi của PR -> chủ file theo CODEOWNERS -> người
sửa gần nhất file -> tác giả PR; Cấu hình CI = người sửa gần nhất file workflow (bỏ bot) -> `ci` trong cấu hình nhóm;
Hạ tầng ngoài = gợi ý chạy lại + `infra`. Mặc định KHÔNG @nhắc tên (`mention: true` trong .github/ci-triage.json).
"""
import argparse
import base64
import fnmatch
import json
import os
import re
import sys
from pathlib import Path

MARK = "<!-- p3-ci-triage -->"
FIX_RE = re.compile(r"<!-- p3-fix:([A-Za-z0-9+/=]+) -->")
BOX = "**Tạo pull request sửa lỗi**"
BOT = ("[bot]", "dependabot", "github-actions", "renovate")
MC = 5  # số lần đoán lại (MC Dropout) trên CPU — ít hơn demo (20) để nhanh; tự đặt
FIX_LEAVES = {"compile", "quality", "license", "doc"}  # loại lỗi bot được mở PR sửa (đề xuất 17/11, người dùng duyệt)
LANG = {"vi": "Vietnamese", "en": "English"}
VERIFY = "<!-- p3-verify -->"  # chỗ job chạy thử (ci-triage.yml, job report) điền kết quả

# ---- chốt kiểm tra phạm vi (24/11/2026, ngưỡng tự đặt, người dùng duyệt): kiểm tra bằng code, không dùng LLM
SCOPE_TOP_K = 3        # file sửa phải thuộc top-3 file nghi ngờ của agent hoặc thuộc phần PR đã đổi
# 26/11: BỎ chặn theo độ lớn (≤2 file, ≤20 dòng): ngưỡng tự đặt, chặn 18/30 bản sửa đúng ở bộ lỗi jsoup khó; bản sửa
# thật của dev chỉ 44% nằm trong ≤2 file. Độ lớn chỉ còn được ghi trong bình luận cho người duyệt (size_info).
FORBID = (".github/*", "*.yml", "*.yaml", "pom.xml", "*/pom.xml", "build.gradle*", "*/build.gradle*",
          "settings.gradle*", "gradle/*", "gradlew*", "mvnw*", ".mvn/*", "checkstyle*.xml", "*/checkstyle*.xml",
          "*suppressions*.xml", "spotbugs*.xml", "pmd*.xml", ".editorconfig")
TEST_RE = re.compile(r"(^|/)(src/test|src/it|test|tests)/|Tests?\.java$|IT\.java$")
CHEAT = [  # dấu hiệu "ăn gian" trong file test (ImpossibleBench): (mẫu, lý do, kiểu)
    # "fewer": số lần xuất hiện ở dòng thêm < ở dòng xoá (đổi assertFalse -> assertTrue vẫn hợp lệ, chỉ cần người duyệt)
    (re.compile(r"\b(assert\w*|fail)\s*\(|\bassertThat\b"), "bớt assert", "fewer"),
    (re.compile(r"@(Test|ParameterizedTest|RepeatedTest)\b"), "xoá test", "fewer"),
    (re.compile(r"@(Disabled|Ignore)\b"), "tắt test (@Disabled/@Ignore)", "added"),
    (re.compile(r"^\s*(//|/\*|\*).*\b(assert|fail)\w*\s*\("), "comment assert", "added"),
]


def gh_token() -> str:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_ACCESS_TOKEN") or ""


def api(method: str, path: str, **body):
    import requests
    r = requests.request(method, "https://api.github.com" + path, timeout=60, json=body or None,
                         headers={"Authorization": f"Bearer {gh_token()}", "Accept": "application/vnd.github+json"})
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def esc(t) -> str:
    """Chữ của agent có <version>, <dependency>... -> GitHub hiểu là thẻ HTML và giấu đi; trong `code` giữ nguyên."""
    import html
    return "`".join(x if k % 2 else html.escape(x, quote=False) for k, x in enumerate(str(t).split("`")))


def is_bot(login: str) -> bool:
    return not login or any(b in login.lower() for b in BOT)


# ---------------------------------------------------------------- người nên xử lý
def codeowners(gh, repo: str, sha: str) -> list:
    for p in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        try:
            c = gh.get(f"/repos/{repo}/contents/{p}", ref=sha)
        except Exception:  # noqa: BLE001
            continue
        rules = []
        for line in base64.b64decode(c["content"]).decode("utf-8", "replace").splitlines():
            parts = line.split("#")[0].split()
            if len(parts) >= 2:
                rules.append((parts[0], [x.lstrip("@") for x in parts[1:]]))
        return rules
    return []


def owner_of(rules: list, path: str) -> list:
    hit = []
    for pat, owners in rules:  # quy tắc sau thắng, như GitHub
        p = pat.lstrip("/")
        if p.endswith("/"):
            p += "**"
        if fnmatch.fnmatch(path, p) or fnmatch.fnmatch(path, p + "/**") or (
                "/" not in p and fnmatch.fnmatch(path.rsplit("/", 1)[-1], p)):
            hit = owners
    return hit


def last_author(gh, repo: str, path: str, sha: str) -> str | None:
    from urllib.parse import urlencode  # GitHub.get(path, **params) -> không truyền được tham số tên "path"
    cs = []
    for kw in ({"sha": sha}, {}):  # commit của PR từ fork có thể không có trong repo gốc -> lấy theo nhánh mặc định
        try:
            cs = gh.get(f"/repos/{repo}/commits?" + urlencode({"path": path, "per_page": 10, **kw}))
            break
        except Exception:  # noqa: BLE001
            continue
    for c in cs:
        login = (c.get("author") or {}).get("login") or ""
        if not is_bot(login):
            return login
    return None


def assignee(gh, o: dict, ans: dict | None, run: dict, pr: dict | None, team: dict) -> tuple:
    repo, sha, t2 = o["repo"], o["head_sha"], o["pred"]["l2"]
    author = ((pr or {}).get("user") or {}).get("login")
    if o["pred"]["l1"] == "du_an":
        sus = [s["path"] for s in (ans or {}).get("suspects", [])]
        # file nghi ngờ nằm trong thay đổi của PR -> người gây lỗi là tác giả PR (thử trên jsoup PR #1)
        changed = [p for p in sus[:3] if p in set(o.get("diff_files") or [])]
        if changed and author and not is_bot(author):
            return author, f"tác giả pull request, đã sửa `{changed[0]}` trong PR này"
        if sus:
            own = owner_of(codeowners(gh, repo, sha), sus[0])
            if own:
                return own[0], f"chủ của `{sus[0]}` theo CODEOWNERS"
            who = last_author(gh, repo, sus[0], sha)
            if who:
                return who, f"người sửa gần nhất `{sus[0]}` (lỗi nằm ở code cũ, PR không sửa file này)"
        if author and not is_bot(author):
            return author, "tác giả pull request"
        return None, "không xác định được"
    if t2 == "cau_hinh_ci":
        wf = run.get("path", "")
        who = last_author(gh, repo, wf, sha) if wf else None
        if who:
            return who, f"người sửa gần nhất file workflow `{wf}`"
        if team.get("ci"):
            return team["ci"], "người phụ trách CI (cấu hình nhóm)"
        return None, "không xác định được người phụ trách CI"
    if team.get("infra"):
        return team["infra"], "người trực hạ tầng (cấu hình nhóm); trước hết nên chạy lại job"
    return None, "lỗi hạ tầng ngoài: nên chạy lại job; chưa khai báo người trực hạ tầng"


# ---------------------------------------------------------------- thay đổi đề xuất
def file_at(gh, repo: str, path: str, ref: str) -> str | None:
    try:
        c = gh.get(f"/repos/{repo}/contents/{path}", ref=ref)
        return base64.b64decode(c["content"]).decode("utf-8")
    except Exception:  # noqa: BLE001
        return None


def locate(text: str, e: dict) -> dict | None:
    """Thay chuỗi -> thay nguyên các dòng (gợi ý của GitHub thay theo dòng). None nếu old_text không xuất hiện đúng 1 lần."""
    old = e["old_text"]
    if not old or text.count(old) != 1:
        return None
    i = text.index(old)
    a, b = text.rfind("\n", 0, i) + 1, text.find("\n", i + len(old))
    b = len(text) if b < 0 else b
    first, last = text.count("\n", 0, a) + 1, text.count("\n", 0, b) + 1
    return {**e, "start": first, "end": last, "lines_new": text[a:i] + e["new_text"] + text[i + len(old):b]}


def diff_right_lines(gh, repo: str, pr: int) -> dict:
    """path -> tập số dòng (phía sau thay đổi) nằm trong các hunk của PR (gợi ý chỉ đặt được ở đây)."""
    out = {}
    for f in gh.get(f"/repos/{repo}/pulls/{pr}/files", per_page=100):
        rows, ln = set(), 0
        for line in (f.get("patch") or "").split("\n"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            if m:
                ln = int(m.group(1))
                continue
            if line.startswith("-"):
                continue
            rows.add(ln)
            ln += 1
        out[f["filename"]] = rows
    return out


def review_suggestions(gh, repo: str, pr: int, sha: str, edits: list) -> int:
    """Gợi ý sửa trên dòng code nằm trong PR -> GitHub hiện nút "Apply suggestion". Trả về số gợi ý đã đặt."""
    rows = diff_right_lines(gh, repo, pr)
    cm = []
    for e in edits:
        r = rows.get(e["path"], set())
        if all(n in r for n in range(e["start"], e["end"] + 1)):
            c = {"path": e["path"], "line": e["end"], "side": "RIGHT",
                 "body": f"**Gợi ý sửa lỗi CI** (bấm *Apply suggestion* để áp dụng)\n\n```suggestion\n{e['lines_new']}\n```"}
            if e["end"] > e["start"]:
                c.update(start_line=e["start"], start_side="RIGHT")
            cm.append(c)
    if cm:
        api("POST", f"/repos/{repo}/pulls/{pr}/reviews", commit_id=sha, event="COMMENT",
            body="Bot phân tích CI: gợi ý sửa trên các dòng do PR này thay đổi.", comments=cm)
    return len(cm)


# ---------------------------------------------------------------- chốt kiểm tra phạm vi
def is_test(path: str) -> bool:
    return bool(TEST_RE.search(path))


def edit_lines(e: dict) -> tuple:
    """(dòng bị xoá, dòng được thêm) của một thay đổi thay chuỗi."""
    import difflib
    a, b = e["old_text"].splitlines(), e["new_text"].splitlines()
    rm, add = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            rm += a[i1:i2]
            add += b[j1:j2]
    return rm, add


def cheat_warnings(edits: list) -> list:
    """25/11: dấu hiệu làm yếu test (một phần bảng phân loại của TRACE) — chỉ CẢNH BÁO cho người duyệt; quyết định
    test đã sửa có giá trị hay không là phép thử fail-to-pass trong job chạy thử."""
    out = []
    for e in edits:
        if is_test(e["path"]):
            rm, add = edit_lines(e)
            for pat, msg, kind in CHEAT:
                n_rm, n_add = (sum(len(pat.findall(l)) for l in ls) for ls in (rm, add))
                if (n_add < n_rm) if kind == "fewer" else n_add > 0:
                    out.append(f"`{e['path']}`: {msg}")
    return out


def size_info(edits: list) -> tuple:
    """(số file, số dòng thêm + xoá) — chỉ để hiển thị cho người duyệt, không dùng để chặn."""
    return len(set(e["path"] for e in edits)), sum(len(r) + len(a) for r, a in map(edit_lines, edits))


def static_rules(edits: list) -> list:
    """Luật không cần kết quả chẩn đoán (chạy lại ở chế độ sửa): file cấm. Trả về danh sách lý do loại (rỗng = qua)."""
    return [f"`{e['path']}`: file workflow / cấu hình build hoặc lint — bot không được sửa"
            for e in edits if any(fnmatch.fnmatch(e["path"], g) for g in FORBID)]


def scope_check(edits: list, ans: dict, diff_files) -> tuple:
    """-> (edits giữ lại, lý do loại). Loại cả bộ nếu vượt phạm vi: bản sửa là một khối, bỏ một phần có thể làm hỏng
    phần còn lại."""
    allowed = {s["path"] for s in (ans.get("suspects") or [])[:SCOPE_TOP_K]} | set(diff_files or [])
    why = [f"`{p}`: không thuộc {SCOPE_TOP_K} file nghi ngờ hàng đầu, cũng không thuộc phần PR đã đổi"
           for p in dict.fromkeys(e["path"] for e in edits) if p not in allowed]
    if ans.get("fault") != "test":  # 25/11: chỉ sửa test khi agent kết luận test lỗi thời (Hao, ECOOP 2013)
        why += [f"`{p}`: sửa file test trong khi agent kết luận lỗi không nằm ở test (fault = {ans.get('fault')})"
                for p in dict.fromkeys(e["path"] for e in edits if is_test(e["path"]))]
    why += static_rules(edits)
    return ([] if why else edits), why


def verify_plan(gh, o: dict, run: dict, edits: list, pr: dict | None = None) -> dict | None:
    """Kế hoạch cho job chạy thử (không có secret), chạy lại đúng bước CI bị lỗi (lệnh `run:` của bước đó):
      A  commit lỗi + thay đổi ngoài file test, test GỐC  -> bản sửa code có qua không (ImpossibleBench: chấm bằng test gốc)
    25/11, khi có thay đổi trong file test (fail-to-pass như SWE-bench / SWT-bench):
      B  commit lỗi + mọi thay đổi (cả test)            -> phải PASS
      C  code trước PR (base) + file test đã sửa       -> phải FAIL (test mới phân biệt được hành vi cũ / mới;
         pass cả ở đây = test đã bị làm yếu)"""
    import yaml
    keep = lambda e: {k: e[k] for k in ("path", "old_text", "new_text")}
    code = [keep(e) for e in edits if not is_test(e["path"])]
    tests = [keep(e) for e in edits if is_test(e["path"])]
    if not code and not tests:
        return None
    cmd, java, step = "mvn -B verify", "17", None
    try:
        wf = yaml.safe_load(file_at(gh, o["repo"], run["path"], o["head_sha"]) or "")
        failed = {s.strip() for s in (o.get("failed_steps") or "").split("|")}
        for job in (wf.get("jobs") or {}).values():
            for s in job.get("steps") or []:
                v = (s.get("with") or {}).get("java-version")
                if v and str(v).split(".")[0].isdigit():
                    java = str(v).split(".")[0]
                if s.get("name") in failed and s.get("run") and step is None:
                    step, cmd = s["name"], s["run"]
    except Exception as e:  # noqa: BLE001 — không đọc được workflow: dùng lệnh mặc định
        print("không đọc được workflow:", e, flush=True)
    base = ((pr or {}).get("base") or {}).get("sha") if tests else None
    return {"repo": o["repo"], "sha": o["head_sha"], "edits": code, "test_edits": tests, "base_sha": base,
            "cmd": cmd, "java": java, "step": step or "(mặc định)"}


# ---------------------------------------------------------------- bình luận
def comment(o: dict, r: dict | None, who: tuple, team: dict, edits: list, n_sugg: int, agent_in: str,
            rejected: list = (), plan: dict | None = None) -> str:
    from .catalog import LEAF
    from .predict import NAMES
    p, mc = o["pred"], o["mc"]
    a = (r or {}).get("answer") or {}
    blob = f"https://github.com/{o['repo']}/blob/{o['head_sha']}/"
    # 17/11: tag (@) để người đó nhận thông báo — chỉ khi là thành viên có quyền trong repo (team["_members"], main()
    # kiểm tra qua API); người ngoài (vd tác giả gốc của repo được fork) chỉ ghi tên. Tắt hẳn bằng "mention": false.
    tag = team.get("mention", True) and who[0] in team.get("_members", set())
    name = (f"@{who[0]}" if tag else f"`{who[0]}`") if who[0] else "—"
    vi = LEAF.get(p["leaf"], (p["leaf"],))[0]
    conf = "đủ tin cậy" if mc["answered"] else "chưa đủ tin cậy — nên có người xem lại"
    tldr = esc(a.get("root_cause", "").split(". ")[0].rstrip(".") + ".") if a.get("root_cause") else vi
    fix_edits = [e for e in edits if not is_test(e["path"])]  # sửa file test chỉ được gợi ý, không vào PR sửa
    can_pr = p["leaf"] in FIX_LEAVES and fix_edits and a.get("needs_code_change")
    # 09/12: dòng ẩn cho báo cáo tháng (demo.learn monitor): dự đoán + phiên bản mô hình lúc bình luận
    pred_mark = "<!-- p3-pred " + json.dumps({"run_id": o["run_id"], "leaf": p["leaf"], "p": round(p["p_leaf"] or 0, 3),
                                              "answered": bool(mc["answered"]),
                                              "model": (team.get("model") or {}).get("version", "v1")}) + " -->"
    out = [MARK, pred_mark, "## 🔎 Phân tích lỗi CI", f"> **Tóm tắt:** {tldr}",
           "| | |\n|---|---|\n"
           f"| **Loại lỗi** | {vi} (`{p['leaf']}`) · {NAMES.get(p['l1'], p['l1'])} → {NAMES.get(p['l2'], p['l2'])} |\n"
           f"| **Độ tin cậy** | xác suất {p['p_leaf'] or 0:.2f} · {conf} |\n"
           f"| **Người xử lý** | {name} — {who[1]} |\n"
           f"| **Job / bước lỗi** | {', '.join(o['failed_jobs'])} · {o['failed_steps'] or 'không rõ'} |"]
    if a:
        out.append(f"### Nguyên nhân\n{esc(a.get('root_cause', ''))}")
        if a.get("suggested_fix"):
            out.append(f"### Cách sửa đề xuất\n{esc(a['suggested_fix'])}")
        if rejected:
            out.append("### 🛡️ Bản sửa của AI bị chặn\nThay đổi agent đề xuất vượt phạm vi cho phép nên bot không đặt gợi "
                       "ý sửa; người xử lý sửa tay theo mô tả ở trên.\n" + "\n".join(f"- {esc(w)}" for w in rejected))
        elif edits and any(is_test(e["path"]) for e in edits):
            warn = cheat_warnings(edits)
            out.append("⚠️ Agent kết luận **test lỗi thời** và đề xuất sửa file test — chỉ đặt dạng gợi ý, không đưa "
                       "vào pull request sửa lỗi; người duyệt xác nhận kỳ vọng mới của test là đúng."
                       + ("\n" + "\n".join(f"- dấu hiệu làm yếu test: {esc(w)}" for w in warn) if warn else ""))
        if plan:
            what = (["bản sửa code với test gốc"] if plan["edits"] else []) + \
                   (["test đã sửa (fail-to-pass: phải fail trên code trước PR, pass trên code của PR)"]
                    if plan["test_edits"] else [])
            out.append(f"### 🧪 Chạy thử bản sửa\n{VERIFY}\n⏳ Đang chạy lại bước `{esc(plan['step'])}` trên máy riêng "
                       f"không có secret: {'; '.join(what)}…\n{VERIFY}")
        if edits and not rejected:
            nf, nl = size_info(edits)
            out.append(f"📏 Bản sửa: **{nf} file, {nl} dòng** thêm/xoá — bản sửa càng lớn càng cần xem kỹ.")
        if n_sugg:
            out.append(f"💡 Đã đặt **{n_sugg} gợi ý sửa** trực tiếp trên dòng code của PR — bấm *Apply suggestion* "
                       "ở tab *Files changed* để áp dụng.")
        if a.get("suspects"):
            out.append(f"<details><summary>📄 File nghi ngờ ({len(a['suspects'][:5])})</summary>\n\n" + "\n".join(
                f"{i}. [`{s['path']}{':' + str(s['line']) if s.get('line') else ''}`]"
                f"({blob}{s['path']}{'#L' + str(s['line']) if s.get('line') else ''}) — {esc(s['reason'])}"
                for i, s in enumerate(a["suspects"][:5], 1)) + "\n</details>")
    elif r and r.get("error"):
        out.append(f"_Agent chưa chạy được: {r['error'][:300]}_")
    lines = "\n".join(l["text"][:200] for l in (o.get("cause_lines") or [])[:5])
    if lines:
        out.append(f"<details><summary>🧾 Dòng log mô hình chọn làm căn cứ</summary>\n\n```\n{lines}\n```\n</details>")
    if agent_in:
        out.append("<details><summary>🤖 Prompt cho AI agent</summary>\n\nDán vào Claude Code (hoặc agent khác) đang mở "
                   f"repo ở commit lỗi:\n\n````\n{agent_in}\n````\n</details>")
    if can_pr:
        out.append(f"- [ ] {BOX} — bot áp đúng {len(fix_edits)} thay đổi đề xuất vào nhánh mới và mở pull request vào "
                   "nhánh của PR này (cần quyền ghi repo).")
        out.append(f"<!-- p3-fix:{base64.b64encode(json.dumps(fix_edits).encode()).decode()} -->")
    meta = f"{o['seconds']} giây phân loại"
    if r and r.get("seconds") is not None:
        meta += f" · agent {r['seconds']} giây, {r.get('turns')} bước, {r.get('in_tok', 0):,} token"
    out.append("<sub>Bot chỉ đọc code, không tự sửa file. Loại lỗi: mô hình phân loại của đề tài · nguyên nhân và cách "
               f"sửa: Claude Code · người xử lý: quy tắc (CODEOWNERS / lịch sử commit / cấu hình nhóm) · {meta}.</sub>")
    return "\n\n".join(out)


def upsert(gh, repo: str, pr: int, body: str) -> None:
    old = [c for c in gh.get(f"/repos/{repo}/issues/{pr}/comments", per_page=100) if MARK in (c.get("body") or "")]
    if old:
        api("PATCH", f"/repos/{repo}/issues/comments/{old[-1]['id']}", body=body)
    else:
        api("POST", f"/repos/{repo}/issues/{pr}/comments", body=body)


# ---------------------------------------------------------------- chế độ sửa
def fix(gh, repo: str, comment_id: int, sender: str) -> None:
    """Người có quyền ghi tick ô -> áp các thay đổi đã lưu lên nhánh mới từ nhánh của PR, mở PR vào nhánh đó."""
    perm = gh.get(f"/repos/{repo}/collaborators/{sender}/permission").get("permission")
    if perm not in ("admin", "maintain", "write"):
        print(f"{sender} không có quyền ghi ({perm}), bỏ qua")
        return
    c = gh.get(f"/repos/{repo}/issues/comments/{comment_id}")
    body = c["body"]
    m = FIX_RE.search(body)
    if MARK not in body or not m or f"- [x] {BOX}" not in body or "→ đã mở" in body:
        print("không có yêu cầu tạo PR")
        return
    pr_no = int(c["issue_url"].rsplit("/", 1)[-1])
    pr = gh.get(f"/repos/{repo}/pulls/{pr_no}")
    if pr["head"]["repo"]["full_name"] != repo:
        raise SystemExit("PR từ repo khác (fork): bot không ghi được vào nhánh đó")
    head, sha = pr["head"]["ref"], pr["head"]["sha"]
    edits = json.loads(base64.b64decode(m.group(1)))
    # kiểm tra lại (bình luận có thể bị sửa tay): luật tĩnh + không sửa file test
    why = static_rules(edits) + [f"`{e['path']}`: file test" for e in edits if is_test(e["path"])]
    if why:
        raise SystemExit("bản sửa vượt phạm vi: " + "; ".join(why))
    branch = f"ci-fix/pr-{pr_no}-{sha[:7]}"
    api("POST", f"/repos/{repo}/git/refs", ref=f"refs/heads/{branch}", sha=sha)
    done = []
    for path in dict.fromkeys(e["path"] for e in edits):
        f = gh.get(f"/repos/{repo}/contents/{path}", ref=branch)
        text = base64.b64decode(f["content"]).decode("utf-8")
        for e in [e for e in edits if e["path"] == path]:
            if text.count(e["old_text"]) != 1:
                raise SystemExit(f"{path}: đoạn cần thay không còn khớp (nhánh đã đổi?)")
            text = text.replace(e["old_text"], e["new_text"])
        api("PUT", f"/repos/{repo}/contents/{path}", branch=branch, sha=f["sha"],
            message=f"Fix CI failure in {path} (suggested by CI triage bot)",
            content=base64.b64encode(text.encode("utf-8")).decode())
        done.append(path)
    new = api("POST", f"/repos/{repo}/pulls", head=branch, base=head, title=f"Fix CI failure of #{pr_no}",
              body=f"Bot áp các thay đổi đã đề xuất trong bình luận phân tích lỗi CI của #{pr_no} "
                   f"(yêu cầu bởi `{sender}`).\n\nFile: " + ", ".join(f"`{p}`" for p in done) +
                   "\n\nLưu ý: pull request do GITHUB_TOKEN tạo không tự kích hoạt workflow; hãy chạy lại CI hoặc "
                   "gộp vào nhánh của PR để kiểm tra.")
    api("PATCH", f"/repos/{repo}/issues/comments/{comment_id}",
        body=body.replace(f"- [x] {BOX}", f"- [x] {BOX} → đã mở {new['html_url']}"))
    print("đã mở", new["html_url"])


# ---------------------------------------------------------------- main
def main() -> None:
    from project3.crawl.github import GitHub
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run-id", type=int)
    ap.add_argument("--pr", type=int)
    ap.add_argument("--bundle")
    ap.add_argument("--weights")
    ap.add_argument("--cause-weights")
    ap.add_argument("--no-agent", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="in bình luận ra màn hình, không đăng")
    ap.add_argument("--fix-comment", type=int, help="chế độ sửa: id bình luận của bot vừa được tick")
    ap.add_argument("--sender", default="")
    ap.add_argument("--verify-out", help="ghi kế hoạch chạy thử (JSON) cho job không có secret")
    a = ap.parse_args()
    gh = GitHub(gh_token())
    if a.fix_comment:
        fix(gh, a.repo, a.fix_comment, a.sender)
        return
    from .agent import run as run_agent
    from .predict import Predictor, agent_input, fetch_run
    team = {}
    try:
        c = gh.get(f"/repos/{a.repo}/contents/.github/ci-triage.json")
        team = json.loads(base64.b64decode(c["content"]))
    except Exception:  # noqa: BLE001 — không có cấu hình nhóm
        pass
    run = gh.get(f"/repos/{a.repo}/actions/runs/{a.run_id}")
    pr = gh.get(f"/repos/{a.repo}/pulls/{a.pr}") if a.pr else None
    rec = fetch_run(f"https://github.com/{a.repo}/actions/runs/{a.run_id}", gh)
    pred = Predictor(Path(a.bundle), a.weights, device="cpu", cause_weights=a.cause_weights)
    o = pred.predict(rec, mc=MC, per_job=False)
    if "error" in o:
        print(o["error"])
        return
    print("nhãn:", o["pred"]["leaf"], f"({o['seconds']}s)", flush=True)
    agent_in = agent_input(o)
    lang = LANG.get(team.get("language", "vi"), "Vietnamese")
    r = None if a.no_agent else run_agent(o, agent_in + f"\n\nWrite root_cause, reasons and suggested_fix in {lang}.", gh)
    if r:
        print("agent:", {k: v for k, v in r.items() if k != "answer"}, flush=True)
    ans = (r or {}).get("answer") or {}
    edits = []
    for e in ans.get("edits") or []:
        text = file_at(gh, a.repo, e["path"], o["head_sha"])
        loc = locate(text, e) if text is not None else None
        if loc:
            edits.append(loc)
        else:
            print("bỏ thay đổi không khớp file:", e["path"], flush=True)
    edits, rejected = scope_check(edits, ans, o.get("diff_files"))
    if rejected:
        print("chốt phạm vi loại bản sửa:", rejected, flush=True)
    plan = verify_plan(gh, o, run, edits, pr) if edits and a.verify_out else None
    if plan:
        Path(a.verify_out).write_text(json.dumps(plan), encoding="utf-8")
        print("kế hoạch chạy thử:", plan["step"], "| java", plan["java"], flush=True)
    who = assignee(gh, o, ans, run, pr, team)
    n_sugg = 0
    if a.pr and not a.dry_run and edits:
        try:
            n_sugg = review_suggestions(gh, a.repo, a.pr, o["head_sha"], edits)
        except Exception as e:  # noqa: BLE001 — gợi ý trên dòng là phần phụ
            print("không đặt được gợi ý:", e, flush=True)
    team["_members"] = set()
    if who[0]:
        try:  # người có quyền ghi trở lên trong repo mới được tag
            perm = gh.get(f"/repos/{a.repo}/collaborators/{who[0]}/permission").get("permission")
            if perm in ("admin", "maintain", "write", "triage"):
                team["_members"].add(who[0])
        except Exception:  # noqa: BLE001 — không kiểm tra được thì không tag
            pass
    body = comment(o, r, who, team, edits, n_sugg, agent_in, rejected, plan)
    if a.dry_run or not a.pr:
        print(body)
    else:
        upsert(gh, a.repo, a.pr, body)
        print("đã bình luận vào PR", a.pr, "| gợi ý trên dòng:", n_sugg)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
